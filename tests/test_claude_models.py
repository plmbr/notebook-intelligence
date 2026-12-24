"""Tests for Claude model fetching and caching in notebook_intelligence.claude."""

import json
from unittest.mock import ANY, Mock, patch, MagicMock

import pytest


@pytest.fixture(autouse=True)
def clear_cache():
    """Clear the model cache (and its endpoint marker) around each test."""
    import notebook_intelligence.claude as claude_module
    claude_module.reset_claude_model_backoff()
    claude_module._claude_models_cache.clear()
    claude_module._claude_models_cache_endpoint = None
    yield
    claude_module.reset_claude_model_backoff()
    claude_module._claude_models_cache.clear()
    claude_module._claude_models_cache_endpoint = None


class TestGetClaudeModels:
    def test_returns_empty_list_initially(self):
        from notebook_intelligence.claude import get_claude_models
        assert get_claude_models() == []

    def test_returns_cached_models_after_fetch(self):
        from notebook_intelligence.claude import get_claude_models, _claude_models_cache
        _claude_models_cache.extend([
            {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6", "context_window": 200000},
        ])
        result = get_claude_models()
        assert len(result) == 1
        assert result[0]["id"] == "claude-sonnet-4-6"

    def test_returns_same_list_object(self):
        """get_claude_models returns a reference to the cache, not a copy."""
        from notebook_intelligence.claude import get_claude_models, _claude_models_cache
        assert get_claude_models() is _claude_models_cache


class TestModelInfoFromId:
    def test_returns_cached_model_when_found(self):
        from notebook_intelligence.claude import model_info_from_id, _claude_models_cache
        _claude_models_cache.extend([
            {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6", "context_window": 200000},
        ])
        result = model_info_from_id("claude-sonnet-4-6")
        assert result["name"] == "Claude Sonnet 4.6"

    def test_returns_default_for_unknown_model(self):
        from notebook_intelligence.claude import model_info_from_id
        result = model_info_from_id("claude-unknown-99")
        assert result["id"] == "claude-unknown-99"
        assert result["name"] == "claude-unknown-99"
        assert result["context_window"] == 200000


class TestGetContextWindow:
    @patch("litellm.get_model_info")
    def test_returns_litellm_value(self, mock_get_model_info):
        from notebook_intelligence.claude import _get_context_window
        mock_get_model_info.return_value = {"max_input_tokens": 150000}
        assert _get_context_window("claude-sonnet-4-6") == 150000

    @patch("litellm.get_model_info")
    def test_falls_back_on_missing_key(self, mock_get_model_info):
        from notebook_intelligence.claude import _get_context_window
        mock_get_model_info.return_value = {}
        assert _get_context_window("claude-sonnet-4-6") == 200000

    @patch("litellm.get_model_info", side_effect=Exception("unknown model"))
    def test_falls_back_on_exception(self, mock_get_model_info):
        from notebook_intelligence.claude import _get_context_window
        assert _get_context_window("unknown-model") == 200000


@pytest.fixture
def managed_file(monkeypatch, tmp_path):
    for alias in ("SONNET", "OPUS", "HAIKU", "FABLE"):
        monkeypatch.delenv(f"ANTHROPIC_DEFAULT_{alias}_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    path = tmp_path / "managed-settings.json"
    monkeypatch.setattr("notebook_intelligence.claude._MANAGED_SETTINGS_PATHS", (str(path),))
    return path


def test_managed_models_override_cached_api_and_saved_choices(managed_file, mock_nbi_config):
    from notebook_intelligence import claude

    claude._claude_models_cache.append({"id": "old"})
    managed_file.write_text(json.dumps({
        "availableModels": ["custom", "sonnet"],
        "env": {"ANTHROPIC_DEFAULT_SONNET_MODEL": "enterprise-sonnet"},
    }))
    mock_nbi_config.set("claude_settings", {
        "chat_model": "old", "inline_chat_model": "sonnet", "inline_completion_model": "old",
    })
    with patch.object(claude, "_create_anthropic_client") as client:
        assert [m["id"] for m in claude.fetch_claude_models()] == ["custom", "sonnet"]
        assert claude.get_claude_models() == claude.fetch_claude_models()
        client.assert_not_called()
        assert claude.ClaudeChatModel("sonnet").id == "enterprise-sonnet"
        assert claude.ClaudeCodeInlineCompletionModel("").id == claude.CLAUDE_DEFAULT_INLINE_COMPLETION_MODEL
    settings = mock_nbi_config.claude_settings
    assert settings["chat_model"] == settings["inline_completion_model"] == ""
    assert settings["inline_chat_model"] == "sonnet"
    assert mock_nbi_config.get("claude_settings")["chat_model"] == "old"


def test_managed_aliases_keep_picker_ids_and_use_api_defaults(managed_file):
    from notebook_intelligence import claude

    aliases = ["sonnet", "haiku", "opus"]
    managed_file.write_text(json.dumps({"availableModels": aliases}))
    assert [m["id"] for m in claude.get_claude_models()] == aliases
    with patch.object(claude, "_create_anthropic_client"):
        assert claude.ClaudeChatModel("sonnet").id == claude.CLAUDE_DEFAULT_CHAT_MODEL
        assert claude.ClaudeCodeInlineCompletionModel("haiku").id == claude.CLAUDE_DEFAULT_INLINE_COMPLETION_MODEL
        assert claude.ClaudeChatModel("opus").id == "claude-opus-5-5"


def test_managed_api_pins_preserve_cross_tier_selections(managed_file, mock_nbi_config):
    from notebook_intelligence import claude

    managed_file.write_text(json.dumps({
        "availableModels": ["sonnet", "haiku"],
        "env": {"ANTHROPIC_DEFAULT_HAIKU_MODEL": "enterprise-haiku"},
    }))
    mock_nbi_config.set_feature_policies({}, {
        "claude_chat_model": "sonnet",
        "claude_inline_chat_model": "enterprise-haiku",
        "claude_inline_completion_model": claude.CLAUDE_DEFAULT_CHAT_MODEL,
    })
    settings = mock_nbi_config.claude_settings
    assert settings["chat_model"] == "sonnet"
    assert settings["inline_chat_model"] == "haiku"
    assert settings["inline_completion_model"] == claude.CLAUDE_DEFAULT_CHAT_MODEL
    with patch.object(claude, "_create_anthropic_client"):
        assert claude.ClaudeChatModel(settings["inline_chat_model"]).id == "enterprise-haiku"
        assert claude.ClaudeChatModel("enterprise-haiku").id == "enterprise-haiku"
        sonnet = claude.CLAUDE_DEFAULT_CHAT_MODEL
        assert claude.ClaudeCodeInlineCompletionModel(sonnet).id == sonnet


@pytest.mark.parametrize("contents", ['{"availableModels": []}', '{"permissions":'])
def test_default_still_works_without_named_choices(managed_file, contents):
    from notebook_intelligence import claude

    managed_file.write_text(contents)
    with patch.object(claude, "_create_anthropic_client") as client:
        assert claude.fetch_claude_models() == []
        client.assert_not_called()
        assert claude.ClaudeChatModel("").id == claude.CLAUDE_DEFAULT_CHAT_MODEL
        assert claude.ClaudeCodeInlineCompletionModel("").id == claude.CLAUDE_DEFAULT_INLINE_COMPLETION_MODEL
        assert claude.ClaudeChatModel("old").id == claude.CLAUDE_DEFAULT_CHAT_MODEL
    if contents.endswith(":"):
        assert claude.claude_bypass_disabled_by_managed_settings()


def test_default_is_remapped_only_when_enforced(managed_file):
    from notebook_intelligence import claude

    settings = {"availableModels": ["custom", "opus"]}
    managed_file.write_text(json.dumps(settings))
    with patch.object(claude, "_create_anthropic_client"):
        assert claude.ClaudeChatModel("").id == claude.CLAUDE_DEFAULT_CHAT_MODEL
        settings["enforceAvailableModels"] = True
        managed_file.write_text(json.dumps(settings))
        assert claude.ClaudeChatModel("").id == "custom"


def test_extended_context_and_alias_precedence(managed_file, monkeypatch):
    from notebook_intelligence import claude

    monkeypatch.setenv("ANTHROPIC_DEFAULT_SONNET_MODEL", "server-sonnet")
    monkeypatch.setenv("ANTHROPIC_DEFAULT_OPUS_MODEL", "server-opus")
    managed_file.write_text(json.dumps({
        "availableModels": ["sonnet[1m]", "opus[1m]"],
        "env": {"ANTHROPIC_DEFAULT_OPUS_MODEL": "file-opus[1m]"},
    }))
    models = claude.get_claude_models()
    assert [m["id"] for m in models] == ["sonnet[1m]", "opus[1m]"]
    assert all(m["context_window"] == 1_000_000 for m in models)
    with patch.object(claude, "_create_anthropic_client"):
        model = claude.ClaudeChatModel("sonnet[1m]")
        assert model.id == "server-sonnet"
        assert model.context_window == 1_000_000
        assert claude.ClaudeChatModel("opus[1m]").id == "file-opus"
        managed_file.unlink()
        assert claude.ClaudeChatModel("sonnet[1m]").id == "server-sonnet"


@pytest.mark.parametrize("entries, selected, allowed", [
    (["sonnet"], "claude-sonnet-5", True),
    (["opus"], "claude-opus-4-1", True),
    (["opus[1m]"], "claude-opus-4-1[1m]", True),
    (["claude-opus-4-1"], "claude-opus-4-1-20250805", True),
    (["claude-opus-4-1"], "claude-opus-4-10", False),
    (["opus", "claude-opus-4-1"], "claude-opus-4-6", False),
    (["opus"], "claude-haiku-4-5", False),
])
def test_managed_matching_for_picker_and_api(managed_file, mock_nbi_config, entries, selected, allowed):
    from notebook_intelligence import claude

    managed_file.write_text(json.dumps({"availableModels": entries}))
    mock_nbi_config.set("claude_settings", {"chat_model": selected})
    assert mock_nbi_config.claude_settings["chat_model"] == (selected if allowed else "")
    with patch.object(claude, "_create_anthropic_client"):
        expected = selected.removesuffix("[1m]") if allowed else claude.CLAUDE_DEFAULT_CHAT_MODEL
        assert claude.ClaudeChatModel(selected).id == expected


@pytest.mark.parametrize("entry,selected", [
    ("opus", "opus[1m]"),
    ("opus[1m]", "opus"),
    ("claude-opus-4-1", "claude-opus-4-1[1m]"),
    ("claude-opus-4-1[1m]", "claude-opus-4-1"),
    ("claude-opus-4[1m]", "claude-opus-4-1"),
    ("claude-opus-4", "claude-opus-4-1[1m]"),
])
def test_matching_preserves_selected_context_variant(managed_file, mock_nbi_config, entry, selected):
    from notebook_intelligence import claude

    managed_file.write_text(json.dumps({"availableModels": [entry]}))
    mock_nbi_config.set("claude_settings", {"chat_model": selected})
    assert mock_nbi_config.claude_settings["chat_model"] == selected
    with patch.object(claude, "_create_anthropic_client"):
        model = claude.ClaudeChatModel(selected)
        assert "[1m]" not in model.id
        assert model.context_window == (1_000_000 if selected.endswith("[1m]") else 200_000)


def _catalog(*ids):
    return Mock(data=[Mock(id=i, display_name=i, max_input_tokens=200000) for i in ids])


@pytest.fixture
def catalog_clock(monkeypatch):
    clock = Mock()
    clock.monotonic.return_value = 100
    monkeypatch.setattr("notebook_intelligence.claude.time", clock)
    return clock.monotonic


def _http_error(status):
    error = Exception("catalog unavailable")
    error.status_code = status
    return error


@pytest.mark.parametrize("status", [401, 403, 404])
def test_unavailable_catalog_does_not_delay_each_completion(managed_file, catalog_clock, status):
    from notebook_intelligence import claude

    url = "https://gateway.example.com"
    with patch.object(claude, "_create_anthropic_client") as client:
        api = client.return_value
        api.api_key = "test"
        catalog = api.with_options.return_value.models.list
        catalog.side_effect = [_http_error(status), _catalog("claude-haiku-4-6")]
        token = Mock(is_cancel_requested=False)
        for _ in range(2):
            model = claude.ClaudeCodeInlineCompletionModel("haiku", base_url=url)
            for _ in range(10):
                model.inline_completions("", "", "python", "test.ipynb", None, token)
            catalog_clock.return_value += 3600
        catalog.assert_called_once()
        assert api.messages.create.call_count == 20
        assert api.messages.create.call_args.kwargs["model"] == claude.CLAUDE_DEFAULT_INLINE_COMPLETION_MODEL
        claude.fetch_claude_models(base_url=url)
        api.models.list.assert_not_called()
        # A different credential must be able to discover models immediately.
        other = claude.ClaudeChatModel("haiku", api_key="other", base_url=url)
        assert other._request_model_id() == "claude-haiku-4-6"
        assert catalog.call_count == 2


@pytest.mark.parametrize("error", [ConnectionError(), _http_error(429), _http_error(503)])
def test_background_failure_backs_off_direct_lookups(managed_file, catalog_clock, error):
    from notebook_intelligence import claude

    url = "https://gateway.example.com"
    with patch.object(claude, "_create_anthropic_client") as client:
        api = client.return_value
        api.models.list.side_effect = error
        claude.fetch_claude_models(base_url=url)
        catalog = api.with_options.return_value.models.list
        catalog.return_value = _catalog("claude-sonnet-4-6")
        model = claude.ClaudeChatModel("sonnet", base_url=url)
        catalog_clock.return_value += 59
        assert model._request_model_id() == claude.CLAUDE_DEFAULT_CHAT_MODEL
        catalog.assert_not_called()
        catalog_clock.return_value += 1
        assert model._request_model_id() == "claude-sonnet-4-6"
        catalog.assert_called_once()


@pytest.mark.parametrize("managed", [True, False])
def test_gateway_alias_retries_then_prefers_minor_version_over_date(managed_file, managed, catalog_clock):
    from notebook_intelligence import claude

    if managed:
        managed_file.write_text('{"availableModels": ["opus"]}')
    with patch.object(claude, "_create_anthropic_client") as client:
        api = client.return_value
        catalog = api.with_options.return_value.models.list
        newest = "claude-opus-4-5-20251101"
        catalog.side_effect = [TimeoutError(), _catalog("claude-opus-4-20250514", newest)]
        model = claude.ClaudeChatModel("opus", base_url="https://gateway.example.com")
        catalog.assert_not_called()
        fallback = claude._CLAUDE_API_DEFAULTS["opus"]
        for elapsed, expected in [(0, fallback), (59, fallback), (1, newest), (60, newest)]:
            catalog_clock.return_value += elapsed
            model.completions([], response=Mock())
            assert api.messages.stream.call_args.kwargs["model"] == expected
        assert catalog.call_count == 2


def test_unmanaged_alias_reuses_server_environment_catalog(monkeypatch):
    from notebook_intelligence import claude

    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.example.com")
    monkeypatch.delenv("ANTHROPIC_DEFAULT_SONNET_MODEL", raising=False)
    with patch.object(claude, "_create_anthropic_client") as client:
        client.return_value.models.list.return_value = _catalog("claude-sonnet-4-6")
        claude.fetch_claude_models()
        model = claude.ClaudeChatModel("sonnet")
        assert model._request_model_id() == "claude-sonnet-4-6"
        client.return_value.with_options.assert_not_called()


def test_retry_after_busy_catalog_ignores_other_endpoint(managed_file):
    from notebook_intelligence import claude

    managed_file.write_text('{"availableModels": ["sonnet"]}')
    with patch.object(claude, "_create_anthropic_client") as client:
        catalog = client.return_value.with_options.return_value.models.list
        catalog.return_value = _catalog("claude-sonnet-4-5")
        claude._claude_models_cache_endpoint = (None, "https://old.example.com")
        claude._claude_models_cache.append({"id": "claude-sonnet-4-1"})
        model = claude.ClaudeCodeInlineCompletionModel("sonnet", base_url="https://gateway.example.com")
        with claude._claude_models_fetch_lock:
            assert model._request_model_id() == claude.CLAUDE_DEFAULT_CHAT_MODEL
        catalog.assert_not_called()
        assert model._request_model_id() == "claude-sonnet-4-5"
        catalog.assert_called_once()


@pytest.mark.parametrize("selection", ["", "claude-sonnet-4"])
def test_listed_prefix_stays_within_allowed_version(managed_file, selection, catalog_clock):
    from notebook_intelligence import claude

    managed_file.write_text('{"availableModels": ["claude-sonnet-4"], "enforceAvailableModels": true}')
    with patch.object(claude, "_create_anthropic_client") as client:
        api = client.return_value
        catalog = api.with_options.return_value.models.list
        catalog.side_effect = [TimeoutError(), _catalog(
            "claude-sonnet-5", "claude-sonnet-40", "claude-sonnet-4-5", "claude-sonnet-4-10",
        )]
        model = claude.ClaudeChatModel(selection)
        catalog.assert_not_called()
        for expected in ["claude-sonnet-4-6", "claude-sonnet-4-10"]:
            catalog_clock.return_value += 60
            model.completions([], response=Mock())
            assert api.messages.stream.call_args.kwargs["model"] == expected


@pytest.mark.parametrize("settings", [
    {"availableModels": ["sonnet"]},
    {"availableModels": ["claude-sonnet-5"], "availableModelsMatch": "exact"},
])
def test_full_id_pin_skips_gateway_discovery(managed_file, settings):
    from notebook_intelligence import claude

    managed_file.write_text(json.dumps(settings))
    with patch.object(claude, "_create_anthropic_client") as client:
        model = claude.ClaudeChatModel("claude-sonnet-5", base_url="https://gateway.example.com")
        model.completions([], response=Mock())
        assert client.return_value.messages.stream.call_args.kwargs["model"] == "claude-sonnet-5"
        client.return_value.with_options.assert_not_called()


def test_exact_matching_does_not_accept_version_extensions(managed_file):
    from notebook_intelligence import claude

    managed_file.write_text(json.dumps({
        "availableModels": ["claude-opus-4-1"],
        "availableModelsMatch": "exact",
    }))
    assert claude.managed_claude_models().match("claude-opus-4-1-20250805") == ""


def test_managed_custom_endpoint_uses_only_same_family(managed_file, monkeypatch):
    from notebook_intelligence import claude

    managed_file.write_text('{"availableModels": ["sonnet"]}')
    url = "https://gateway.example.com"
    with patch.object(claude, "_create_anthropic_client") as client:
        api = client.return_value
        catalog = api.with_options.return_value.models.list
        catalog.return_value.data = [
            Mock(id="claude-opus-4-1", display_name="Opus", max_input_tokens=200000),
            Mock(id="claude-sonnet-4-6", display_name="Sonnet", max_input_tokens=200000),
        ]
        model = claude.ClaudeChatModel("sonnet", base_url=url)
        catalog.assert_not_called()
        model.completions([], response=Mock())
        assert api.messages.stream.call_args.kwargs["model"] == "claude-sonnet-4-6"
        assert claude.ClaudeCodeInlineCompletionModel("", base_url=url).id == claude.CLAUDE_DEFAULT_INLINE_COMPLETION_MODEL
        model.completions([], response=Mock())
        catalog.assert_called_once()
        monkeypatch.setenv("ANTHROPIC_DEFAULT_SONNET_MODEL", "pinned")
        assert claude.ClaudeChatModel("sonnet", base_url=url).id == "pinned"
    assert [m["id"] for m in claude.get_claude_models()] == ["sonnet"]


def test_permissions_only_uses_api(managed_file):
    from notebook_intelligence import claude

    managed_file.write_text('{"permissions": {"defaultMode": "plan"}}')
    with patch.object(claude, "_create_anthropic_client") as client:
        client.return_value.models.list.return_value.data = []
        claude.fetch_claude_models()
        client.return_value.models.list.assert_called_once()
    assert claude.claude_managed_default_permission_mode() == "plan"


class TestFetchClaudeModels:
    def _make_mock_model(self, model_id, display_name):
        m = Mock()
        m.id = model_id
        m.display_name = display_name
        return m

    @patch("notebook_intelligence.claude._get_context_window", return_value=200000)
    @patch("anthropic.Anthropic")
    def test_fetches_and_caches_models(self, mock_anthropic_cls, mock_ctx_window):
        from notebook_intelligence.claude import fetch_claude_models, get_claude_models

        mock_page = Mock()
        mock_page.data = [
            self._make_mock_model("claude-sonnet-4-6", "Claude Sonnet 4.6"),
            self._make_mock_model("claude-haiku-4-5", "Claude Haiku 4.5"),
        ]
        mock_anthropic_cls.return_value.models.list.return_value = mock_page

        result = fetch_claude_models(api_key="test-key")

        assert len(result) == 2
        assert result[0]["id"] == "claude-sonnet-4-6"
        assert result[1]["id"] == "claude-haiku-4-5"
        # Cache is also updated
        assert len(get_claude_models()) == 2

    @patch("notebook_intelligence.claude._get_context_window", return_value=150000)
    @patch("anthropic.Anthropic")
    def test_uses_litellm_context_window(self, mock_anthropic_cls, mock_ctx_window):
        from notebook_intelligence.claude import fetch_claude_models

        mock_page = Mock()
        mock_page.data = [self._make_mock_model("claude-sonnet-4-6", "Claude Sonnet 4.6")]
        mock_anthropic_cls.return_value.models.list.return_value = mock_page

        result = fetch_claude_models(api_key="test-key")

        assert result[0]["context_window"] == 150000
        mock_ctx_window.assert_called_once_with("claude-sonnet-4-6")

    @patch("notebook_intelligence.claude._get_context_window", return_value=200000)
    @patch("anthropic.Anthropic")
    def test_cache_is_mutated_in_place(self, mock_anthropic_cls, mock_ctx_window):
        """Verify the cache list is mutated, not replaced, so importers keep a valid reference."""
        from notebook_intelligence.claude import fetch_claude_models, _claude_models_cache

        original_list = _claude_models_cache

        mock_page = Mock()
        mock_page.data = [self._make_mock_model("claude-sonnet-4-6", "Claude Sonnet 4.6")]
        mock_anthropic_cls.return_value.models.list.return_value = mock_page

        fetch_claude_models(api_key="test-key")

        assert _claude_models_cache is original_list
        assert len(original_list) == 1

    @patch("notebook_intelligence.claude._get_context_window", return_value=200000)
    @patch("anthropic.Anthropic")
    def test_clears_old_cache_on_refresh(self, mock_anthropic_cls, mock_ctx_window):
        from notebook_intelligence.claude import fetch_claude_models, get_claude_models, _claude_models_cache

        _claude_models_cache.extend([
            {"id": "old-model", "name": "Old Model", "context_window": 200000},
        ])

        mock_page = Mock()
        mock_page.data = [self._make_mock_model("new-model", "New Model")]
        mock_anthropic_cls.return_value.models.list.return_value = mock_page

        fetch_claude_models(api_key="test-key")

        models = get_claude_models()
        assert len(models) == 1
        assert models[0]["id"] == "new-model"

    @patch("anthropic.Anthropic")
    def test_returns_existing_cache_on_api_failure(self, mock_anthropic_cls):
        from notebook_intelligence.claude import fetch_claude_models, get_claude_models, _claude_models_cache

        _claude_models_cache.extend([
            {"id": "cached-model", "name": "Cached", "context_window": 200000},
        ])
        mock_anthropic_cls.return_value.models.list.side_effect = Exception("API error")

        result = fetch_claude_models(api_key="test-key")

        assert len(result) == 1
        assert result[0]["id"] == "cached-model"

    @patch("notebook_intelligence.claude._get_context_window", return_value=200000)
    @patch("anthropic.Anthropic")
    def test_empty_api_key_passed_as_none(self, mock_anthropic_cls, mock_ctx_window):
        from notebook_intelligence.claude import fetch_claude_models

        mock_page = Mock()
        mock_page.data = []
        mock_anthropic_cls.return_value.models.list.return_value = mock_page

        fetch_claude_models(api_key="  ", base_url="")

        mock_anthropic_cls.assert_called_once_with(
            api_key=None, base_url=None, default_headers=ANY
        )


class TestModelDefaults:
    """Pin the fallback model choices. Chat falls back to the current
    Sonnet tier; autocomplete falls back to the fastest/cheapest tier —
    a suggestion has to beat the user's next keystroke, and it fires on
    every pause in typing."""

    def test_default_chat_model_is_current_sonnet(self):
        from notebook_intelligence.claude import CLAUDE_DEFAULT_CHAT_MODEL
        assert CLAUDE_DEFAULT_CHAT_MODEL == "claude-sonnet-5"

    def test_default_inline_completion_model_is_haiku(self):
        from notebook_intelligence.claude import CLAUDE_DEFAULT_INLINE_COMPLETION_MODEL
        assert CLAUDE_DEFAULT_INLINE_COMPLETION_MODEL == "claude-haiku-4-5"

    def test_inline_completion_max_tokens_is_bounded(self):
        # Autocomplete output is a few dozen lines at most; the old
        # 10K-token ceiling let a rambling response generate for many
        # seconds before extraction threw most of it away.
        from notebook_intelligence.claude import CLAUDE_INLINE_COMPLETION_MAX_TOKENS
        assert 0 < CLAUDE_INLINE_COMPLETION_MAX_TOKENS <= 4096

    @patch("anthropic.Anthropic")
    def test_inline_completion_request_uses_bounded_max_tokens(self, mock_anthropic_cls):
        from notebook_intelligence.claude import (
            CLAUDE_INLINE_COMPLETION_MAX_TOKENS,
            ClaudeCodeInlineCompletionModel,
        )

        mock_message = Mock()
        mock_message.content = []
        mock_anthropic_cls.return_value.messages.create.return_value = mock_message

        model = ClaudeCodeInlineCompletionModel("", api_key="test-key")
        assert model.id == "claude-haiku-4-5"

        cancel_token = Mock()
        cancel_token.is_cancel_requested = False
        model.inline_completions("prefix", "suffix", "python", "nb.ipynb", None, cancel_token)

        kwargs = mock_anthropic_cls.return_value.messages.create.call_args.kwargs
        assert kwargs["max_tokens"] == CLAUDE_INLINE_COMPLETION_MAX_TOKENS
        assert kwargs["model"] == "claude-haiku-4-5"
        assert "code completion assistant" in kwargs["system"]

    @patch("anthropic.Anthropic")
    def test_chatbook_inline_completion_uses_natural_language_prompt(self, mock_anthropic_cls):
        from notebook_intelligence.claude import ClaudeCodeInlineCompletionModel

        mock_message = Mock()
        mock_message.content = []
        mock_anthropic_cls.return_value.messages.create.return_value = mock_message

        model = ClaudeCodeInlineCompletionModel("", api_key="test-key")
        cancel_token = Mock()
        cancel_token.is_cancel_requested = False
        model.inline_completions(
            "plot sales", "", "chatbook", "nb.ipynb", None, cancel_token
        )

        kwargs = mock_anthropic_cls.return_value.messages.create.call_args.kwargs
        assert "natural-language" in kwargs["system"]
        assert "Do not suggest Python" in kwargs["system"]
        assert "Do not write code" in kwargs["messages"][0]["content"]


class TestInlineCompletionCredentialGuard:
    """Issue #425: Claude Code mode signs in through the Claude CLI, so a user
    can have no Anthropic API key at all and still get a Claude
    inline-completion model. Inline completions call the Anthropic API
    directly, and the SDK raises TypeError only when it builds the request, so
    every completion attempt crashed, once per pause in typing.
    """

    @pytest.fixture(autouse=True)
    def no_ambient_credentials(self, monkeypatch):
        # By prefix, not by a list: the SDK keeps growing credential sources,
        # and a fixed list silently stops isolating the day it gains one more.
        import os

        for var in [name for name in os.environ if name.startswith("ANTHROPIC_")]:
            monkeypatch.delenv(var, raising=False)
        # An SDK profile on disk (~/.config/anthropic/configs/default.json)
        # authenticates with no environment variable at all, so clearing the
        # environment does not isolate these tests on a machine that has one.
        # Pointing ANTHROPIC_CONFIG_DIR at an empty directory is not a way out
        # either: the SDK then raises while constructing the client.
        monkeypatch.setattr(
            "anthropic._client.default_credentials",
            lambda *args, **kwargs: None,
            raising=False,
        )
        import notebook_intelligence.claude as claude_module
        monkeypatch.setattr(
            claude_module, "_inline_completion_credential_warned", False
        )
        monkeypatch.setattr(
            claude_module, "_inline_model_construction_warned", False
        )

    def _model(self, api_key=None):
        from notebook_intelligence.claude import ClaudeCodeInlineCompletionModel
        # An explicit id keeps the constructor off resolve_default_model, which
        # would spawn a background model fetch.
        return ClaudeCodeInlineCompletionModel("claude-haiku-4-5", api_key=api_key)

    def _token(self):
        token = Mock()
        token.is_cancel_requested = False
        return token

    @pytest.mark.parametrize("api_key", [None, "", "   "])
    def test_no_credential_yields_no_completion_instead_of_raising(self, api_key):
        model = self._model(api_key)
        assert model.can_authenticate is False
        # The reported crash: this call raised TypeError from the SDK.
        assert model.inline_completions(
            "import os\n", "", "python", "f.py", None, self._token()
        ) == ''

    def test_settings_api_key_counts_as_configured(self):
        assert self._model("sk-ant-settings").can_authenticate is True

    def test_api_key_env_var_counts_as_configured(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-env")
        assert self._model().can_authenticate is True

    def test_auth_token_env_var_counts_as_configured(self, monkeypatch):
        # ANTHROPIC_AUTH_TOKEN alone is valid SDK auth. Treating only api_key
        # as a credential would disable completions for a working setup.
        monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-env")
        assert self._model().can_authenticate is True

    def test_warning_is_logged_once_per_process_across_both_paths(self, caplog):
        """The model-selection path and the request path share one warning.

        Selection re-runs on every /capabilities GET, so a per-model flag
        would coalesce nothing.
        """
        import logging

        from notebook_intelligence.claude import (
            warn_no_inline_completion_credential_once,
        )

        model = self._model()
        with caplog.at_level(logging.WARNING, logger="notebook_intelligence.claude"):
            for _ in range(3):
                model.inline_completions("a", "b", "python", "f.py", None, self._token())
            warn_no_inline_completion_credential_once()
            warn_no_inline_completion_credential_once()
        warnings = [
            record for record in caplog.records
            if "inline completions are disabled" in record.getMessage()
        ]
        assert len(warnings) == 1

    @patch("anthropic.Anthropic")
    def test_configured_model_still_issues_the_request(self, mock_anthropic_cls):
        """A configured credential reaches the request, via the fast path.

        A bare Mock makes this vacuous twice over: it auto-creates a truthy
        api_key, and its auto-created _validate_headers returns a Mock instead
        of raising, so the test would pass however the guard decided. Pinning
        the credential and making the validator refuse leaves the static
        credential as the only thing that can allow this request, which is
        what pins that branch.
        """
        from notebook_intelligence.claude import ClaudeCodeInlineCompletionModel

        mock_message = Mock()
        mock_message.content = []
        client = mock_anthropic_cls.return_value
        client.messages.create.return_value = mock_message
        client.api_key = "test-key"
        client.auth_token = None
        client.credentials = None
        client._validate_headers = Mock(
            side_effect=TypeError("Could not resolve authentication method")
        )
        model = ClaudeCodeInlineCompletionModel("claude-haiku-4-5", api_key="test-key")

        model.inline_completions("prefix", "suffix", "python", "nb.ipynb", None, self._token())

        assert client.messages.create.call_count == 1

    @patch("anthropic.Anthropic")
    def test_unauthenticated_client_issues_no_request(self, mock_anthropic_cls):
        """The negative counterpart: the guard must block, not just allow.

        Without this, a gate that wrongly permits an unauthenticated client
        would still pass the positive test above.
        """
        from notebook_intelligence.claude import ClaudeCodeInlineCompletionModel

        client = mock_anthropic_cls.return_value
        client.api_key = None
        client.auth_token = None
        client.credentials = None
        client.default_headers = {}
        client.auth_headers = {}
        client._validate_headers = Mock(
            side_effect=TypeError("Could not resolve authentication method")
        )
        model = ClaudeCodeInlineCompletionModel("claude-haiku-4-5", api_key=None)

        result = model.inline_completions(
            "prefix", "suffix", "python", "nb.ipynb", None, self._token()
        )

        assert result == ''
        assert client.messages.create.call_count == 0

    def test_credentials_provider_counts_as_authenticated(self, monkeypatch):
        """A credentials provider authenticates with both attributes unset.

        The workload-identity variables make the SDK resolve a provider and a
        token cache while api_key and auth_token stay None. Judging the client
        by those two attributes reported "no credential" and switched
        auto-complete off for a deployment where it works.

        This asserts the outcome rather than the route: the provider attribute
        and the validator's token-cache early return both allow it, so the
        test stays green if either one alone does the work.
        """
        # The class fixture stubs out default_credentials to keep an ambient
        # profile from reaching the other tests, but that is the very call
        # that turns these variables into a provider. Restore the real one
        # here, or this test asserts against a client the SDK was never
        # allowed to resolve a credential for.
        from anthropic.lib.credentials import default_credentials

        monkeypatch.setattr(
            "anthropic._client.default_credentials", default_credentials
        )
        monkeypatch.setenv("ANTHROPIC_IDENTITY_TOKEN", "idtok-placeholder")
        monkeypatch.setenv("ANTHROPIC_FEDERATION_RULE_ID", "rule-placeholder")
        monkeypatch.setenv("ANTHROPIC_ORGANIZATION_ID", "org-placeholder")

        model = self._model()

        assert model._client.api_key is None
        assert getattr(model._client, "auth_token", None) is None
        assert model.can_authenticate is True

    @pytest.mark.parametrize(
        "header",
        ["X-Api-Key: hdr-placeholder", "Authorization: Bearer placeholder"],
    )
    def test_custom_header_credential_counts_as_authenticated(self, monkeypatch, header):
        # ANTHROPIC_CUSTOM_HEADERS puts the credential on default_headers,
        # leaving api_key and auth_token None while requests authenticate.
        monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", header)

        model = self._model()

        assert model._client.api_key is None
        assert model.can_authenticate is True

    @pytest.mark.parametrize(
        "env",
        [
            {"ANTHROPIC_AUTH_TOKEN": ""},
            {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": ""},
        ],
    )
    def test_blank_env_credential_does_not_count(self, monkeypatch, env):
        """``VAR=`` is how .env and compose files usually spell "unset".

        The SDK turns a blank ANTHROPIC_AUTH_TOKEN into a bare
        ``Authorization: Bearer`` header that its own validator accepts, so
        requests would reach the API and fail with a 401 apiece: the same
        flood this guard exists to stop.
        """
        for name, value in env.items():
            monkeypatch.setenv(name, value)

        model = self._model()

        assert model.can_authenticate is False
        assert model.inline_completions(
            "a", "b", "python", "f.py", None, self._token()
        ) == ''

    @pytest.mark.parametrize("value", ["   ", "\t"])
    def test_whitespace_env_credential_does_not_count(self, monkeypatch, value):
        """The settings path strips whitespace; the environment does not.

        A whitespace-only key reaches the SDK verbatim, so it sends a blank
        header and takes a 401 for every completion request, which is the
        same flood in a different exception.
        """
        monkeypatch.setenv("ANTHROPIC_API_KEY", value)

        assert self._model().can_authenticate is False

    def test_blank_custom_header_credential_does_not_count(self, monkeypatch):
        # The SDK's auth_headers covers only its own two attributes, so a
        # blank credential arriving through custom headers has to be caught on
        # the merged headers instead.
        monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "Authorization: Bearer ")

        assert self._model().can_authenticate is False

    def test_validator_of_another_shape_allows_the_request(self, monkeypatch):
        """A one-argument validator must not read as "no credential".

        Catching that signature TypeError as though it were the
        authentication one would switch auto-complete off for a deployment
        whose credential works.
        """
        from notebook_intelligence.claude import _client_can_authenticate

        monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "X-Api-Key: hdr-placeholder")
        model = self._model()

        def one_arg(headers):
            raise TypeError("takes 1 positional argument but 2 were given")

        monkeypatch.setattr(
            model._client, "_validate_headers", one_arg, raising=False
        )

        assert _client_can_authenticate(model._client) is True

    def test_unexpected_validator_error_allows_the_request(self):
        """An unrecognized failure from the SDK allows the request.

        Only the authentication TypeError means "no credential". Anything else
        is this check failing to understand the SDK, where switching off a
        working deployment is the worse outcome.
        """
        from notebook_intelligence.claude import _client_can_authenticate

        class OddFailure:
            api_key = None
            auth_token = None
            default_headers: dict = {}

            def _validate_headers(self, headers, custom_headers):
                raise ValueError("something the SDK never documented")

        assert _client_can_authenticate(OddFailure()) is True

    def test_non_mapping_headers_allow_the_request(self):
        from notebook_intelligence.claude import _client_can_authenticate

        class OddHeaders:
            api_key = None
            auth_token = None
            default_headers = [("X-Api-Key", "hdr-placeholder")]

            def _validate_headers(self, headers, custom_headers):
                raise TypeError("Could not resolve authentication method")

        assert _client_can_authenticate(OddHeaders()) is True

    def test_absent_validator_allows_the_request(self):
        # If the SDK stops exposing the validator, allow the request. The old
        # failure is a recoverable error; silently disabling a working setup
        # is not.
        from notebook_intelligence.claude import _client_can_authenticate

        class NoValidator:
            api_key = None
            auth_token = None
            default_headers: dict = {}

        assert _client_can_authenticate(NoValidator()) is True

    def test_validator_rejection_is_honored(self):
        from notebook_intelligence.claude import _client_can_authenticate

        class Rejects:
            api_key = None
            auth_token = None
            default_headers: dict = {}

            def _validate_headers(self, headers, custom_headers):
                raise TypeError("Could not resolve authentication method")

        assert _client_can_authenticate(Rejects()) is False


class TestFetchClaudeModelsContextWindow:
    def _make_mock_model(self, model_id, display_name, max_input_tokens=None):
        m = Mock()
        m.id = model_id
        m.display_name = display_name
        m.max_input_tokens = max_input_tokens
        return m

    @patch("notebook_intelligence.claude._get_context_window", return_value=150000)
    @patch("anthropic.Anthropic")
    def test_prefers_models_api_context_window(self, mock_anthropic_cls, mock_ctx_window):
        """When the Models API reports max_input_tokens, litellm's static
        database (which lags new releases) must not be consulted."""
        from notebook_intelligence.claude import fetch_claude_models

        mock_page = Mock()
        mock_page.data = [
            self._make_mock_model("claude-sonnet-5", "Claude Sonnet 5", max_input_tokens=1000000)
        ]
        mock_anthropic_cls.return_value.models.list.return_value = mock_page

        result = fetch_claude_models(api_key="test-key")

        assert result[0]["context_window"] == 1000000
        mock_ctx_window.assert_not_called()

    @patch("notebook_intelligence.claude._get_context_window", return_value=150000)
    @patch("anthropic.Anthropic")
    def test_falls_back_to_litellm_when_api_omits_window(self, mock_anthropic_cls, mock_ctx_window):
        from notebook_intelligence.claude import fetch_claude_models

        mock_page = Mock()
        mock_page.data = [
            self._make_mock_model("claude-sonnet-4-6", "Claude Sonnet 4.6", max_input_tokens=None)
        ]
        mock_anthropic_cls.return_value.models.list.return_value = mock_page

        result = fetch_claude_models(api_key="test-key")

        assert result[0]["context_window"] == 150000
        mock_ctx_window.assert_called_once_with("claude-sonnet-4-6")


class TestBoundedIntEnv:
    """NBI_CLAUDE_INLINE_COMPLETION_MAX_TOKENS is parsed at import time —
    malformed values must degrade to the default (never raise and block
    startup), and out-of-range values are clamped so an operator typo
    can't restore unbounded autocomplete output or break API requests."""

    def _parse(self, monkeypatch, raw):
        from notebook_intelligence.claude import _bounded_int_env
        if raw is None:
            monkeypatch.delenv('NBI_TEST_INT', raising=False)
        else:
            monkeypatch.setenv('NBI_TEST_INT', raw)
        return _bounded_int_env('NBI_TEST_INT', 1024, 1, 4096)

    def test_unset_returns_default(self, monkeypatch):
        assert self._parse(monkeypatch, None) == 1024

    def test_valid_value_parsed(self, monkeypatch):
        assert self._parse(monkeypatch, '2048') == 2048

    def test_empty_string_returns_default(self, monkeypatch):
        assert self._parse(monkeypatch, '  ') == 1024

    def test_malformed_value_returns_default(self, monkeypatch):
        assert self._parse(monkeypatch, '1k') == 1024

    def test_too_high_is_clamped_to_maximum(self, monkeypatch):
        # 10000 would restore the old unbounded behavior the cap prevents.
        assert self._parse(monkeypatch, '10000') == 4096

    def test_zero_is_clamped_to_minimum(self, monkeypatch):
        # max_tokens=0 would fail the Anthropic request outright.
        assert self._parse(monkeypatch, '0') == 1

    def test_negative_is_clamped_to_minimum(self, monkeypatch):
        assert self._parse(monkeypatch, '-5') == 1


class TestResolveDefaultModel:
    """Defaults are validated against the fetched model list so a custom
    base_url that serves a different catalog never gets a model id it
    doesn't recognize. The cache is only authoritative for the endpoint
    it was fetched from; an empty or foreign-endpoint cache trusts the
    constant — first-party endpoints always serve the current aliases."""

    def _fill_cache(self, models, api_key=None, base_url=None):
        import notebook_intelligence.claude as claude_module
        claude_module._claude_models_cache.extend(models)
        claude_module._claude_models_cache_endpoint = (
            claude_module._endpoint_identity(api_key, base_url)
        )

    def test_empty_cache_trusts_the_constant(self):
        from notebook_intelligence.claude import resolve_default_model
        assert resolve_default_model("claude-sonnet-5", "claude-sonnet") == "claude-sonnet-5"

    def test_preferred_id_used_when_endpoint_lists_it(self):
        from notebook_intelligence.claude import resolve_default_model
        self._fill_cache([
            {"id": "claude-sonnet-5", "name": "Claude Sonnet 5", "context_window": 1000000},
            {"id": "claude-haiku-4-5", "name": "Claude Haiku 4.5", "context_window": 200000},
        ])
        assert resolve_default_model("claude-sonnet-5", "claude-sonnet") == "claude-sonnet-5"

    def test_falls_back_to_newest_same_tier_model(self):
        from notebook_intelligence.claude import resolve_default_model
        self._fill_cache([
            {"id": "claude-sonnet-4-5", "name": "Claude Sonnet 4.5", "context_window": 200000},
            {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6", "context_window": 200000},
            {"id": "claude-haiku-4-5", "name": "Claude Haiku 4.5", "context_window": 200000},
        ])
        assert resolve_default_model("claude-sonnet-5", "claude-sonnet") == "claude-sonnet-4-6"

    def test_falls_back_to_first_listed_model_without_tier_match(self):
        from notebook_intelligence.claude import resolve_default_model
        self._fill_cache([
            {"id": "custom-proxy-model", "name": "Proxy", "context_window": 128000},
        ])
        assert resolve_default_model("claude-haiku-4-5", "claude-haiku") == "custom-proxy-model"

    def test_cache_from_another_endpoint_is_not_authoritative(self):
        # Endpoint A's catalog must not pick the default for endpoint B:
        # the id might not be served there at all. The constant is the
        # safer bet until B's own fetch lands.
        from notebook_intelligence.claude import resolve_default_model
        self._fill_cache(
            [{"id": "endpoint-a-only-model", "name": "A", "context_window": 128000}],
            base_url="https://endpoint-a.example.com",
        )
        # The stale-cache path spawns a background catalog refresh;
        # patch it so the test doesn't leak a real network thread that
        # holds the single-flight lock into later tests.
        with patch("notebook_intelligence.claude.threading.Thread"):
            resolved = resolve_default_model(
                "claude-sonnet-5", "claude-sonnet",
                base_url="https://endpoint-b.example.com",
            )
        assert resolved == "claude-sonnet-5"

    def test_credential_normalization_applies_to_identity(self):
        # '' and None are the same identity (settings-panel empty fields
        # save as ''), so a cache fetched with no explicit credentials is
        # authoritative for a constructor called with empty strings.
        from notebook_intelligence.claude import resolve_default_model
        self._fill_cache(
            [{"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6", "context_window": 200000}],
            api_key=None, base_url=None,
        )
        resolved = resolve_default_model(
            "claude-sonnet-5", "claude-sonnet", api_key="", base_url="  ",
        )
        assert resolved == "claude-sonnet-4-6"

    def test_chat_model_constructor_resolves_against_cache(self):
        from unittest.mock import patch as _patch
        from notebook_intelligence.claude import ClaudeChatModel
        self._fill_cache(
            [{"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6", "context_window": 200000}],
            api_key="test-key",
        )
        with _patch("anthropic.Anthropic"):
            model = ClaudeChatModel("", api_key="test-key")
        assert model.id == "claude-sonnet-4-6"

    @patch("notebook_intelligence.claude._get_context_window", return_value=200000)
    @patch("anthropic.Anthropic")
    def test_fetch_stamps_the_endpoint_identity(self, mock_anthropic_cls, mock_ctx_window):
        import notebook_intelligence.claude as claude_module
        from notebook_intelligence.claude import fetch_claude_models

        mock_model = Mock()
        mock_model.id = "claude-sonnet-4-6"
        mock_model.display_name = "Claude Sonnet 4.6"
        mock_model.max_input_tokens = None
        mock_page = Mock()
        mock_page.data = [mock_model]
        mock_anthropic_cls.return_value.models.list.return_value = mock_page

        fetch_claude_models(api_key="key-a", base_url="https://a.example.com")

        assert claude_module._claude_models_cache_endpoint == (
            "key-a", "https://a.example.com"
        )


class TestResolveDefaultModelRefreshAndOrdering:
    def _fill_cache(self, models, api_key=None, base_url=None):
        import notebook_intelligence.claude as claude_module
        claude_module._claude_models_cache.extend(models)
        claude_module._claude_models_cache_endpoint = (
            claude_module._endpoint_identity(api_key, base_url)
        )

    def test_foreign_endpoint_triggers_background_refresh(self):
        from notebook_intelligence.claude import resolve_default_model
        self._fill_cache(
            [{"id": "endpoint-a-model", "name": "A", "context_window": 128000}],
            base_url="https://endpoint-a.example.com",
        )
        with patch("notebook_intelligence.claude.threading.Thread") as mock_thread:
            resolved = resolve_default_model(
                "claude-sonnet-5", "claude-sonnet",
                base_url="https://endpoint-b.example.com",
            )
        assert resolved == "claude-sonnet-5"
        mock_thread.assert_called_once()
        kwargs = mock_thread.call_args.kwargs
        assert kwargs["kwargs"] == {
            "api_key": None, "base_url": "https://endpoint-b.example.com"
        }
        mock_thread.return_value.start.assert_called_once()

    def test_matching_endpoint_triggers_no_refresh(self):
        from notebook_intelligence.claude import resolve_default_model
        self._fill_cache(
            [{"id": "claude-sonnet-5", "name": "S", "context_window": 1000000}]
        )
        with patch("notebook_intelligence.claude.threading.Thread") as mock_thread:
            resolve_default_model("claude-sonnet-5", "claude-sonnet")
        mock_thread.assert_not_called()

    def test_empty_cache_with_matching_identity_triggers_no_refresh(self):
        import notebook_intelligence.claude as claude_module
        from notebook_intelligence.claude import resolve_default_model
        claude_module._claude_models_cache_endpoint = (
            claude_module._endpoint_identity(None, None)
        )
        with patch("notebook_intelligence.claude.threading.Thread") as mock_thread:
            resolved = resolve_default_model("claude-sonnet-5", "claude-sonnet")
        assert resolved == "claude-sonnet-5"
        mock_thread.assert_not_called()

    def test_never_stamped_cache_triggers_no_refresh(self):
        # Nothing fetched yet at all (marker is None): the startup fetch
        # that update_models_from_config fires owns that case. Spawning
        # here too would make every model constructor a network call in
        # fresh processes (and in tests).
        from notebook_intelligence.claude import resolve_default_model
        with patch("notebook_intelligence.claude.threading.Thread") as mock_thread:
            resolved = resolve_default_model(
                "claude-haiku-4-5", "claude-haiku", api_key="test-key"
            )
        assert resolved == "claude-haiku-4-5"
        mock_thread.assert_not_called()

    def test_tier_fallback_orders_versions_numerically(self):
        # Lexicographic order would pick 4-6 over 4-10; numeric version
        # comparison must pick 4-10 (and a bare 5 over both).
        from notebook_intelligence.claude import resolve_default_model
        self._fill_cache([
            {"id": "claude-sonnet-4-10", "name": "S", "context_window": 200000},
            {"id": "claude-sonnet-4-6", "name": "S", "context_window": 200000},
        ])
        assert resolve_default_model("claude-sonnet-9", "claude-sonnet") == "claude-sonnet-4-10"

    def test_bare_major_version_beats_dated_snapshot(self):
        from notebook_intelligence.claude import _model_version_key
        ordered = sorted(
            ["claude-sonnet-4-5-20250929", "claude-sonnet-5", "claude-sonnet-4-10"],
            key=_model_version_key,
        )
        assert ordered == [
            "claude-sonnet-4-5-20250929", "claude-sonnet-4-10", "claude-sonnet-5"
        ]
