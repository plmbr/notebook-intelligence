# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

"""A model's API key survives what the settings panel posts back.

The capabilities response masks every stored key, and the panel posts the mask
whenever it saves a form it has not edited. These tests drive
``ConfigHandler.post`` with real provider objects, because the key the mask
stands for lives in them as well as in config.json: the server keeps a model's
values after another model is selected.
"""

import json
import os
from unittest.mock import MagicMock, patch

import pytest

from notebook_intelligence import extension as ext_module
from notebook_intelligence.api import LLMProviderProperty
from notebook_intelligence.credential_mask import (
    SECRET_MASK,
    mask_model_properties,
)
from notebook_intelligence.llm_providers.litellm_compatible_llm_provider import (
    LiteLLMCompatibleLLMProvider,
)
from notebook_intelligence.llm_providers.openai_compatible_llm_provider import (
    OpenAICompatibleLLMProvider,
)

OPENAI = "openai-compatible"
OPENAI_CHAT = "openai-compatible-chat-model"
OPENAI_INLINE = "openai-compatible-inline-completion-model"
LITELLM = "litellm-compatible"
LITELLM_CHAT = "litellm-compatible-chat-model"


@pytest.fixture
def config(mock_nbi_config, tmp_path):
    mock_nbi_config.env_config_file = str(tmp_path / "env" / "config.json")
    mock_nbi_config.env_mcp_file = str(tmp_path / "env" / "mcp.json")
    mock_nbi_config.deprecated_env_config_file = str(tmp_path / "deprecated-env.json")
    mock_nbi_config.deprecated_user_config_file = str(tmp_path / "deprecated-user.json")
    mock_nbi_config._string_overrides = {}
    mock_nbi_config._feature_policies = {}
    mock_nbi_config.user_config = {}
    return mock_nbi_config


class Manager:
    """Real providers plus the part of ``update_models_from_config`` that loads
    a selected model's stored values into its live property objects."""

    def __init__(self, config):
        self.nbi_config = config
        self.providers = {
            OPENAI: OpenAICompatibleLLMProvider(),
            LITELLM: LiteLLMCompatibleLLMProvider(),
        }
        self.default_chat_participant = None
        self.restart_acp_client = MagicMock()
        self.update_models_from_config()

    def get_llm_provider(self, provider_id):
        return self.providers.get(provider_id)

    def get_model_properties(self, model_type, provider_id, model_id):
        return ext_module.AIServiceManager.get_model_properties(
            self, model_type, provider_id, model_id
        )

    def update_models_from_config(self):
        for model_type, cfg in (
            ("chat", self.nbi_config.chat_model),
            ("inline-completion", self.nbi_config.inline_completion_model),
        ):
            for prop in self.get_model_properties(
                model_type, cfg.get("provider"), cfg.get("model")
            ):
                for stored in cfg.get("properties", []):
                    if stored["id"] == prop.id:
                        prop.value = stored["value"]

    def panel_properties(self, model_type, provider_id, model_id):
        """What the settings panel holds for a model after a capabilities GET:
        the live values, masked, with the labels stripped as it saves them."""
        model = {
            "provider": provider_id,
            "id": model_id,
            "properties": [
                p.to_dict()
                for p in self.get_model_properties(model_type, provider_id, model_id)
            ],
        }
        masked = mask_model_properties([model])[0]["properties"]
        return [{"id": p["id"], "value": p["value"]} for p in masked]


def _entry(provider, model, **values):
    return {
        "provider": provider,
        "model": model,
        "properties": [{"id": k, "value": v} for k, v in values.items()],
    }


def _store(config, **user_config):
    config.user_config = json.loads(json.dumps(user_config))
    os.makedirs(os.path.dirname(config.user_config_file), exist_ok=True)
    with open(config.user_config_file, "w") as f:
        json.dump(user_config, f)


def _post(config, manager, body, string_overrides=None):
    handler = MagicMock(spec=ext_module.ConfigHandler)
    handler.request = MagicMock()
    handler.request.body = json.dumps(body).encode()
    handler.feature_policies = {}
    handler.string_overrides = string_overrides or {}
    config._string_overrides = string_overrides or {}
    with patch.object(ext_module, "ai_service_manager", manager), patch.object(
        ext_module.perf, "configure"
    ):
        ext_module.ConfigHandler.post(handler)
    manager.update_models_from_config()


def _on_disk(config):
    with open(config.user_config_file) as f:
        return json.load(f)


def _disk_value(config, key, prop_id="api_key"):
    for prop in _on_disk(config).get(key, {}).get("properties", []):
        if prop["id"] == prop_id:
            return prop["value"]
    return None


@pytest.fixture
def stored_key(config):
    _store(
        config,
        chat_model=_entry(OPENAI, OPENAI_CHAT, api_key="sk-real", model_id="m"),
        inline_completion_model=_entry(
            OPENAI, OPENAI_INLINE, api_key="sk-inline", model_id="i"
        ),
    )
    return Manager(config)


class TestOpeningSettings:
    def test_the_empty_first_save_does_not_cost_the_key(self, config, stored_key):
        """The panel's first save fires before its properties are filled and
        posts none; the save after it posts the mask."""
        panel = stored_key.panel_properties("chat", OPENAI, OPENAI_CHAT)
        assert {p["id"]: p["value"] for p in panel}["api_key"] == SECRET_MASK

        _post(config, stored_key, {"chat_model": _entry(OPENAI, OPENAI_CHAT)})
        _post(
            config,
            stored_key,
            {"chat_model": {"provider": OPENAI, "model": OPENAI_CHAT, "properties": panel}},
        )

        assert _disk_value(config, "chat_model") == "sk-real"

    def test_the_inline_completion_model_keeps_its_key_too(self, config, stored_key):
        panel = stored_key.panel_properties("inline-completion", OPENAI, OPENAI_INLINE)

        _post(
            config,
            stored_key,
            {"inline_completion_model": _entry(OPENAI, OPENAI_INLINE)},
        )
        _post(
            config,
            stored_key,
            {
                "inline_completion_model": {
                    "provider": OPENAI,
                    "model": OPENAI_INLINE,
                    "properties": panel,
                }
            },
        )

        assert _disk_value(config, "inline_completion_model") == "sk-inline"


class TestBaseUrlWithoutAKey:
    def _live_key(self, manager, model_type, model_id):
        return {
            p.id: p.value
            for p in manager.get_model_properties(model_type, OPENAI, model_id)
        }["api_key"]

    def test_a_new_address_without_a_key_clears_the_live_key(self, config, stored_key):
        """The live provider is only updated for the ids a post names, so a
        post that moves the address and leaves the key out would send the old
        key to the new host."""
        assert self._live_key(stored_key, "chat", OPENAI_CHAT) == "sk-real"

        _post(
            config,
            stored_key,
            {"chat_model": _entry(OPENAI, OPENAI_CHAT, base_url="https://new.example")},
        )

        assert self._live_key(stored_key, "chat", OPENAI_CHAT) == ""
        assert _disk_value(config, "chat_model") == ""

    def test_the_same_address_without_a_key_keeps_the_live_key(self, config, stored_key):
        _post(
            config,
            stored_key,
            {"chat_model": _entry(OPENAI, OPENAI_CHAT, base_url="")},
        )

        assert self._live_key(stored_key, "chat", OPENAI_CHAT) == "sk-real"

    def test_a_non_string_address_without_a_key_clears_the_live_key(
        self, config, stored_key
    ):
        _store(
            config,
            chat_model=_entry(
                OPENAI,
                OPENAI_CHAT,
                api_key="sk-real",
                model_id="m",
                base_url="https://old.example",
            ),
            inline_completion_model=_entry(
                OPENAI, OPENAI_INLINE, api_key="sk-inline", model_id="i"
            ),
        )
        stored_key.update_models_from_config()
        assert self._live_key(stored_key, "chat", OPENAI_CHAT) == "sk-real"

        _post(
            config,
            stored_key,
            {"chat_model": _entry(OPENAI, OPENAI_CHAT, base_url=None)},
        )

        assert self._live_key(stored_key, "chat", OPENAI_CHAT) == ""
        assert _disk_value(config, "chat_model") == ""


class TestSwitchingProvider:
    def test_switching_away_and_back_keeps_the_key(self, config, stored_key):
        _post(
            config,
            stored_key,
            {"chat_model": _entry(LITELLM, LITELLM_CHAT, model_id="x")},
        )
        # The key is not in config.json now, but the model still holds it, so
        # the panel is shown the mask for it.
        panel = stored_key.panel_properties("chat", OPENAI, OPENAI_CHAT)
        assert {p["id"]: p["value"] for p in panel}["api_key"] == SECRET_MASK

        _post(
            config,
            stored_key,
            {"chat_model": {"provider": OPENAI, "model": OPENAI_CHAT, "properties": panel}},
        )

        assert _disk_value(config, "chat_model") == "sk-real"

    def test_a_mask_for_a_model_that_never_held_a_key_is_dropped(self, config, stored_key):
        _post(
            config,
            stored_key,
            {
                "chat_model": _entry(
                    LITELLM, LITELLM_CHAT, api_key=SECRET_MASK, model_id="x"
                )
            },
        )

        assert _disk_value(config, "chat_model") == ""


class TestPostedKeys:
    def test_a_new_key_replaces_the_stored_one(self, config, stored_key):
        _post(config, stored_key, {"chat_model": _entry(OPENAI, OPENAI_CHAT, api_key="sk-new")})
        assert _disk_value(config, "chat_model") == "sk-new"

    def test_an_empty_key_clears_it(self, config, stored_key):
        _post(config, stored_key, {"chat_model": _entry(OPENAI, OPENAI_CHAT, api_key="")})
        assert _disk_value(config, "chat_model") == ""

    def test_typing_after_the_mask_keeps_the_typed_text(self, config, stored_key):
        _post(
            config,
            stored_key,
            {"chat_model": _entry(OPENAI, OPENAI_CHAT, api_key=SECRET_MASK + "sk-new")},
        )
        assert _disk_value(config, "chat_model") == "sk-new"

    def test_part_of_the_mask_deleted_keeps_the_key(self, config, stored_key):
        _post(
            config,
            stored_key,
            {"chat_model": _entry(OPENAI, OPENAI_CHAT, api_key=SECRET_MASK[:-1])},
        )
        assert _disk_value(config, "chat_model") == "sk-real"

    def test_a_plain_property_is_never_rewritten(self, config, stored_key):
        _post(
            config,
            stored_key,
            {"chat_model": _entry(OPENAI, OPENAI_CHAT, api_key=SECRET_MASK, model_id="***")},
        )
        assert _disk_value(config, "chat_model", "model_id") == "***"


class TestPinnedModel:
    def test_a_pinned_model_keeps_the_key_the_response_masked(self, config):
        """The pin makes the response name the pinned model, with the stored
        entry's properties; the POST must restore against the same entry."""
        pins = {"chat_model_provider": OPENAI, "chat_model_id": OPENAI_CHAT}
        config._string_overrides = pins
        _store(config, chat_model=_entry(LITELLM, LITELLM_CHAT, api_key="sk-real"))
        config._string_overrides = pins
        manager = Manager(config)
        with patch.object(ext_module, "ai_service_manager", manager):
            shown = ext_module._mask_stored_model_config("chat", config.chat_model)
        assert shown["provider"] == OPENAI
        assert shown["properties"] == [{"id": "api_key", "value": SECRET_MASK}]

        _post(
            config,
            manager,
            {"chat_model": _entry(OPENAI, OPENAI_CHAT, api_key=SECRET_MASK)},
            string_overrides=pins,
        )

        assert _disk_value(config, "chat_model") == "sk-real"


class TestExtensionSecrets:
    """A provider flags a property ``secret``; its stored entry carries only
    ids and values."""

    def _manager_with_token_model(self):
        model = MagicMock()
        model.id = "m"
        model.properties = [
            LLMProviderProperty("access_token", "Token", "Token", "", False, secret=True),
            LLMProviderProperty("base_url", "URL", "URL", "", True),
        ]
        provider = MagicMock()
        provider.chat_models = [model]
        manager = MagicMock()
        manager.get_llm_provider.side_effect = lambda pid: provider if pid == "ext" else None
        manager.get_model_properties.side_effect = (
            lambda t, p, m: list(model.properties) if (p, m) == ("ext", "m") else []
        )
        return manager

    def test_a_flagged_property_is_masked_in_the_stored_entry(self):
        manager = self._manager_with_token_model()
        entry = _entry("ext", "m", access_token="tok-LEAK", base_url="https://x")

        with patch.object(ext_module, "ai_service_manager", manager):
            shown = ext_module._mask_stored_model_config("chat", entry)

        assert shown["properties"] == [
            {"id": "access_token", "value": SECRET_MASK},
            {"id": "base_url", "value": "https://x"},
        ]
        assert "tok-LEAK" not in json.dumps(shown)

    def test_an_unknown_model_still_masks_api_key(self):
        manager = self._manager_with_token_model()
        entry = _entry("gone", "m", api_key="sk-LEAK")

        with patch.object(ext_module, "ai_service_manager", manager):
            shown = ext_module._mask_stored_model_config("chat", entry)

        assert shown["properties"] == [{"id": "api_key", "value": SECRET_MASK}]
