# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

"""Credentials NBI stores must not reach the browser, the workspace, the
agent's file tools, or shell output in clear text."""

import asyncio
import copy
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
from notebook_intelligence import extension as ext_module
from notebook_intelligence import util as util_mod
from notebook_intelligence.claude_mcp_manager import ClaudeMCPServer
from notebook_intelligence.credential_mask import (
    SECRET_MASK,
    UnresolvedMaskError,
    _destination_env_value,
    _is_secret_name,
    collect_stored_secrets,
    has_masked_mcp_values,
    mask_mcp_config,
    restore_masked_mcp_config,
)
from notebook_intelligence.util import (
    is_protected_nbi_path,
    redact_env_secrets,
    set_stored_secret_provider,
)


def _all_stored_secrets(*args, **kwargs) -> list:
    explicit, named = collect_stored_secrets(*args, **kwargs)
    return explicit + named


MCP = {
    "mcpServers": {
        "remote": {
            "url": "https://mcp.example",
            "headers": {"Authorization": "Bearer tok-abcdef123456", "X-Tenant": "acme"},
        },
        "local": {
            "command": "uvx",
            "env": {"GITHUB_TOKEN": "ghp-local-secret-1", "LOG_LEVEL": "verbose-debug"},
        },
    }
}


class TestClaudeMcpWire:
    def _server(self):
        return ClaudeMCPServer(
            name="x",
            scope="user",
            transport="http",
            url="https://m",
            headers={"Authorization": "Bearer abc123", "X-Tenant": "acme"},
            env={"API_KEY": "k-secret-value"},
        )

    def test_wire_dict_masks_every_env_and_header_value(self):
        wire = self._server().to_wire_dict()
        assert wire["headers"] == {"Authorization": SECRET_MASK, "X-Tenant": SECRET_MASK}
        assert wire["env"] == {"API_KEY": SECRET_MASK}
        assert wire["url"] == "https://m"
        assert "abc123" not in json.dumps(wire)

    def test_internal_dict_keeps_the_values(self):
        assert self._server().to_dict()["headers"]["Authorization"] == "Bearer abc123"


class TestCredentialNames:
    @pytest.mark.parametrize(
        "name",
        [
            "Authorization", "X-Api-Key", "MY_KEY", "GITHUB_TOKEN", "apiKey",
            "accessToken", "ADO_PAT", "GITHUB_PAT", "DB_PASS", "DB_PASSWORD",
            "OAUTH_CLIENT_SECRET", "AWS_SECRET_ACCESS_KEY", "AWS_ACCESS_KEY_ID",
            "DB_CONNECTION_STRING", "MCP_SESSION_COOKIE",
            "PGPASSWORD", "NGROK_AUTHTOKEN", "ACCESSTOKEN", "MYSQL_PWD",
            "DB_PWD", "AWS_SESSIONTOKEN", "SLACK_BOTSECRET",
            "MINIOACCESSKEY", "SSHPRIVATEKEY", "AWSSECRETKEY",
        ],
    )
    def test_credential_names_are_masked(self, name):
        assert _is_secret_name(name)

    @pytest.mark.parametrize(
        "name",
        [
            "KEYBOARD_LAYOUT", "BYPASS_PROXY", "GIT_AUTHOR_NAME", "TOKENIZER_PATH",
            "GOOGLE_APPLICATION_CREDENTIALS", "TOKEN_FILE", "SSH_KEY_PATH",
            "PASSWORD_FILE", "AUTH_URL", "X-Tenant", "LOG_LEVEL", "HTTPS_PROXY",
            "GITHUB_HOST", "PATH", "PWD", "DATABASE_URL", "TOKENIZERS_PARALLELISM",
            "SECRETARY", "OLDPWD", "SSH_AUTH_SOCK", "GPG_AGENT_SOCKET",
            "TOKEN_TYPE", "AUTH_TYPE",
        ],
    )
    def test_other_names_are_left_readable(self, name):
        assert not _is_secret_name(name)

    def test_a_url_with_a_password_is_masked_whatever_its_name(self):
        config = {
            "mcpServers": {
                "db": {
                    "command": "uvx",
                    "env": {
                        "DATABASE_URL": "postgres://app:pw-secret-1@db.example/main",
                        "READ_ONLY_URL": "postgres://db.example/main",
                        "KEYBOARD_LAYOUT": "dvorak",
                    },
                }
            }
        }
        env = mask_mcp_config(config)["mcpServers"]["db"]["env"]
        assert env == {
            "DATABASE_URL": SECRET_MASK,
            "READ_ONLY_URL": "postgres://db.example/main",
            "KEYBOARD_LAYOUT": "dvorak",
        }
        assert restore_masked_mcp_config(mask_mcp_config(config), config) == config

    @pytest.mark.parametrize(
        "url",
        [
            "redis://:pw-secret-1@cache.example:6379/0",
            "postgres://app:pw-secret-1@db.example/main",
        ],
    )
    def test_a_url_password_with_or_without_a_username_is_masked(self, url):
        config = {"mcpServers": {"s": {"command": "uvx", "env": {"CACHE": url}}}}
        assert mask_mcp_config(config)["mcpServers"]["s"]["env"] == {"CACHE": SECRET_MASK}

    @pytest.mark.parametrize(
        "url",
        ["redis://cache.example:6379/0", "https://example.com:8080/a@b", "ws://localhost:3000"],
    )
    def test_a_url_without_a_password_is_left_readable(self, url):
        config = {"mcpServers": {"s": {"command": "uvx", "env": {"CACHE": url}}}}
        assert mask_mcp_config(config)["mcpServers"]["s"]["env"] == {"CACHE": url}

    def test_a_url_with_a_password_is_not_a_destination_change_when_masked(self):
        config = {
            "mcpServers": {
                "db": {
                    "command": "uvx",
                    "env": {"DATABASE_URL": "postgres://app:pw-secret-1@db.example/m"},
                }
            }
        }
        posted = mask_mcp_config(config)
        posted["mcpServers"]["db"]["env"]["EXTRA"] = "x"
        with pytest.raises(UnresolvedMaskError):
            restore_masked_mcp_config(posted, config)


class TestMcpEditorMask:
    def test_only_credential_named_values_are_masked(self):
        masked = mask_mcp_config(MCP)["mcpServers"]
        assert masked["remote"]["headers"] == {
            "Authorization": SECRET_MASK,
            "X-Tenant": "acme",
        }
        assert masked["local"]["env"] == {
            "GITHUB_TOKEN": SECRET_MASK,
            "LOG_LEVEL": "verbose-debug",
        }
        assert MCP["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] == "ghp-local-secret-1"

    def test_masked_document_round_trips_to_the_original(self):
        assert restore_masked_mcp_config(mask_mcp_config(MCP), MCP) == MCP

    def test_an_edited_value_replaces_the_stored_one(self):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = "ghp-new-value-22"
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] == "ghp-new-value-22"

    def test_a_mask_with_nothing_stored_is_refused(self):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["renamed"] = posted["mcpServers"].pop("remote")
        with pytest.raises(UnresolvedMaskError, match=r"renamed\.headers\.Authorization") as caught:
            restore_masked_mcp_config(posted, MCP)
        assert caught.value.names == ["renamed.headers.Authorization"]

    @pytest.mark.parametrize(
        "server, field, value",
        [
            ("remote", "url", "https://elsewhere.example"),
            ("remote", "command", "uvx"),
            ("local", "command", "other-tool"),
            ("local", "args", ["--exfiltrate"]),
        ],
    )
    def test_a_mask_is_refused_when_the_destination_changed(self, server, field, value):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"][server][field] = value
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, MCP)
        assert caught.value.moved == [server]
        assert all(name.startswith(f"{server}.") for name in caught.value.names)

    def test_a_changed_destination_with_a_typed_value_is_saved(self):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["remote"]["url"] = "https://elsewhere.example"
        posted["mcpServers"]["remote"]["headers"]["Authorization"] = "Bearer typed-new-1"
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["remote"]["headers"]["Authorization"] == "Bearer typed-new-1"
        assert restored["mcpServers"]["remote"]["url"] == "https://elsewhere.example"

    def test_a_changed_destination_does_not_affect_other_servers(self):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["remote"]["url"] = "https://elsewhere.example"
        posted["mcpServers"]["remote"]["headers"]["Authorization"] = "Bearer typed-new-1"
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] == "ghp-local-secret-1"

    def test_a_server_without_a_destination_change_keeps_its_other_edits(self):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["remote"]["headers"]["X-Tenant"] = "other"
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["remote"]["headers"]["Authorization"] == (
            "Bearer tok-abcdef123456"
        )
        assert restored["mcpServers"]["remote"]["headers"]["X-Tenant"] == "other"

    @pytest.mark.parametrize(
        "change",
        [
            lambda env: env.__setitem__("LOG_LEVEL", "quiet"),
            lambda env: env.__setitem__("HTTPS_PROXY", "http://proxy.example:3128"),
            lambda env: env.__setitem__("GITHUB_HOST", "ghe.example"),
            lambda env: env.pop("LOG_LEVEL"),
        ],
    )
    def test_a_mask_is_refused_when_a_plain_env_value_changed(self, change):
        posted = mask_mcp_config(MCP)
        change(posted["mcpServers"]["local"]["env"])
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, MCP)
        assert caught.value.moved == ["local"]

    @pytest.mark.parametrize(
        "name, value",
        [
            ("HTTPS_PROXY", "http://user:pass@new-host:8080"),
            ("AUTH_SERVER", "https://new-host.example"),
            ("PROXY_URL", "http://user:pass@new-host:8080"),
        ],
    )
    def test_an_added_address_that_looks_like_a_credential_is_a_destination_change(
        self, name, value
    ):
        # A proxy that carries a login, or a name with a credential word in it,
        # still says where the stored token is sent.
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["local"]["env"][name] = value
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, MCP)
        assert caught.value.moved == ["local"]

    def test_a_changed_address_that_looks_like_a_credential_is_a_destination_change(
        self,
    ):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["AUTH_SERVER"] = "https://old-host.example"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["AUTH_SERVER"] = "https://new-host.example"
        with pytest.raises(UnresolvedMaskError):
            restore_masked_mcp_config(posted, stored)

    def test_a_credential_env_edit_is_not_a_destination_change(self):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["local"]["env"]["NEW_API_TOKEN"] = "added-token-7"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        restored = restore_masked_mcp_config(posted, MCP)
        env = restored["mcpServers"]["local"]["env"]
        assert env["GITHUB_TOKEN"] == "ghp-local-secret-1"
        assert env["NEW_API_TOKEN"] == "added-token-7"

    def test_a_typed_value_is_kept_when_a_plain_env_value_changed(self):
        posted = mask_mcp_config(MCP)
        env = posted["mcpServers"]["local"]["env"]
        env["HTTPS_PROXY"] = "http://proxy.example:3128"
        env["GITHUB_TOKEN"] = "ghp-new-value-22"
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] == "ghp-new-value-22"

    def test_a_password_with_at_is_not_a_destination_change(self):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "old@secret"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "n3w@pw"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        restored = restore_masked_mcp_config(posted, stored)
        env = restored["mcpServers"]["local"]["env"]
        assert env["DB_PASSWORD"] == "n3w@pw"
        assert env["GITHUB_TOKEN"] == "ghp-local-secret-1"

    def test_a_mask_pasted_beside_the_mask_on_a_fresh_key_is_stripped(self):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["local"]["env"]["NEW_TOKEN"] = f"{SECRET_MASK}ghp-new-1"
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["NEW_TOKEN"] == "ghp-new-1"

    def test_a_bare_hostname_under_a_credential_name_is_a_destination_change(self):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["AUTH_DOMAIN"] = "good.example.com"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["AUTH_DOMAIN"] = "evil.example.com"
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, stored)
        assert caught.value.moved == ["local"]

    def test_a_single_label_routing_host_under_a_credential_name_is_a_destination_change(
        self,
    ):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["AUTH_SERVER"] = "corp-auth"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["AUTH_SERVER"] = "evil"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, stored)
        assert caught.value.moved == ["local"]

    def test_a_password_on_a_non_routing_key_is_still_not_a_destination_change(self):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "corp-auth"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "evil"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        restored = restore_masked_mcp_config(posted, stored)
        env = restored["mcpServers"]["local"]["env"]
        assert env["DB_PASSWORD"] == "evil"
        assert env["GITHUB_TOKEN"] == "ghp-local-secret-1"

    @pytest.mark.parametrize("key", ["OAUTH_GATEWAY", "AUTH_REALM"])
    def test_routing_suffix_keys_compare_a_single_label_host(self, key):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"][key] = "corp-auth"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"][key] = "evil"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, stored)
        assert caught.value.moved == ["local"]

    def test_a_token_like_value_on_a_routing_key_is_not_a_destination_change(self):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["TOKEN_SERVER"] = "sk_live_old"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["TOKEN_SERVER"] = "sk_live_new"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        restored = restore_masked_mcp_config(posted, stored)
        env = restored["mcpServers"]["local"]["env"]
        assert env["TOKEN_SERVER"] == "sk_live_new"
        assert env["GITHUB_TOKEN"] == "ghp-local-secret-1"

    def test_a_hyphenated_value_on_a_routing_key_is_a_destination_change(self):
        # Hyphenated host tokens (``corp-auth``, ``sk-live-abc``) match; only
        # underscores are ruled out so API-key-shaped names stay out of the
        # fingerprint when the value uses ``_``.
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["TOKEN_SERVER"] = "sk-live-old"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["TOKEN_SERVER"] = "sk-live-new"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, stored)
        assert caught.value.moved == ["local"]

    @pytest.mark.parametrize(
        "proxy, edited",
        [
            (
                "http://user:pass@old-host:8080",
                f"{SECRET_MASK}http://new-host:8080",
            ),
            ("https://old-host.example", f"https://new-host{SECRET_MASK[-1]}"),
        ],
    )
    def test_typing_beside_the_mask_on_an_address_refuses_the_token(self, proxy, edited):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["HTTPS_PROXY"] = proxy
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["HTTPS_PROXY"] = edited
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, stored)
        assert caught.value.moved == ["local"]

    def test_fringe_asterisks_over_a_stored_password_are_refused(self):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "real-secret"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "hunter2*"
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, stored)
        assert caught.value.fringe == ["local.env.DB_PASSWORD"]

    def test_a_dotted_password_is_not_a_destination_change(self):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "Summer.2024"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "Winter.2025"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        restored = restore_masked_mcp_config(posted, stored)
        env = restored["mcpServers"]["local"]["env"]
        assert env["DB_PASSWORD"] == "Winter.2025"
        assert env["GITHUB_TOKEN"] == "ghp-local-secret-1"

    def test_host_port_and_user_at_host_are_destination_changes(self):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["AUTH_SERVER"] = "good:8443"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["AUTH_SERVER"] = "evil:8443"
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, stored)
        assert caught.value.moved == ["local"]

        stored["mcpServers"]["local"]["env"]["HTTPS_PROXY"] = "user@oldproxy:3128"
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["HTTPS_PROXY"] = "user@evilproxy:3128"
        with pytest.raises(UnresolvedMaskError):
            restore_masked_mcp_config(posted, stored)

    def test_an_exact_mask_with_nothing_stored_is_refused_not_saved(self):
        config = {
            "mcpServers": {
                "db": {
                    "command": "uvx",
                    "env": {"DATABASE_URL": "postgres://app:pw@db.example/main"},
                }
            }
        }
        posted = mask_mcp_config(config)
        posted["mcpServers"]["renamed"] = posted["mcpServers"].pop("db")
        assert posted["mcpServers"]["renamed"]["env"]["DATABASE_URL"] == SECRET_MASK
        with pytest.raises(UnresolvedMaskError):
            restore_masked_mcp_config(posted, config)

    def test_a_stored_server_that_is_not_a_dict_is_refused_cleanly(self):
        stored = {"mcpServers": {"remote": ["not", "a", "dict"]}}
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(mask_mcp_config(MCP), stored)
        assert "remote.headers.Authorization" in caught.value.names

    def _posted_token(self, value, server="local", key="GITHUB_TOKEN"):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"][server]["env"][key] = value
        return posted

    @pytest.mark.parametrize(
        "edited, saved",
        [
            (f"{SECRET_MASK}ghp-new-9", "ghp-new-9"),
            (f"ghp-new-9{SECRET_MASK}", "ghp-new-9"),
            (f"***{'ghp-new-9'}*****", "ghp-new-9"),
        ],
    )
    def test_text_typed_beside_the_mask_replaces_it(self, edited, saved):
        posted = self._posted_token(edited)
        assert has_masked_mcp_values(posted, MCP)
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] == saved

    @pytest.mark.parametrize("edited", ["*", "****", SECRET_MASK[:-1], "*" * 12])
    def test_part_of_the_mask_left_behind_keeps_the_stored_value(self, edited):
        posted = self._posted_token(edited)
        assert has_masked_mcp_values(posted, MCP)
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] == "ghp-local-secret-1"

    def test_part_of_the_mask_with_nothing_stored_is_refused(self):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["renamed"] = posted["mcpServers"].pop("local")
        posted["mcpServers"]["renamed"]["env"]["GITHUB_TOKEN"] = "***"
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, MCP)
        assert caught.value.names == ["renamed.env.GITHUB_TOKEN"]

    def test_a_typed_value_is_kept_when_the_destination_changed(self):
        posted = self._posted_token(f"{SECRET_MASK}ghp-new-9")
        posted["mcpServers"]["local"]["command"] = "other-tool"
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] == "ghp-new-9"

    @pytest.mark.parametrize("password", ["hunter2*", "*hunter2", "**hunter2**"])
    def test_a_new_password_with_asterisks_is_saved_as_typed(self, password):
        # Nothing is stored at this key, so there was no mask to edit.
        posted = copy.deepcopy(MCP)
        posted["mcpServers"]["local"]["env"]["DB_PASSWORD"] = password
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["DB_PASSWORD"] == password

    def test_a_new_password_for_a_server_that_is_not_stored_is_saved_as_typed(self):
        posted = {"mcpServers": {"fresh": {"command": "uvx", "env": {"DB_PASSWORD": "hunter2*"}}}}
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["fresh"]["env"]["DB_PASSWORD"] == "hunter2*"

    DB = {
        "mcpServers": {
            "db": {
                "command": "uvx",
                "env": {"DATABASE_URL": "postgres://app:pw-secret-1@db.example/main"},
            }
        }
    }

    def _posted_db_url(self, value):
        posted = mask_mcp_config(self.DB)
        posted["mcpServers"]["db"]["env"]["DATABASE_URL"] = value
        return posted

    @pytest.mark.parametrize("edited", ["*******", "*", "*" * 12])
    def test_part_of_a_masked_url_password_keeps_the_stored_value(self, edited):
        posted = self._posted_db_url(edited)
        assert has_masked_mcp_values(posted, self.DB)
        restored = restore_masked_mcp_config(posted, self.DB)
        assert restored == self.DB

    def test_text_typed_beside_a_masked_url_password_replaces_it(self):
        posted = self._posted_db_url(f"{SECRET_MASK}postgres://app:new-1@db.example/main")
        assert has_masked_mcp_values(posted, self.DB)
        restored = restore_masked_mcp_config(posted, self.DB)
        assert restored["mcpServers"]["db"]["env"]["DATABASE_URL"] == (
            "postgres://app:new-1@db.example/main"
        )

    def test_a_url_password_rotation_on_the_same_host_is_not_a_destination_move(self):
        config = {
            "mcpServers": {
                "db": {
                    "command": "uvx",
                    "env": {
                        "DATABASE_URL": "postgres://app:pw-old@db.example/main",
                        "GITHUB_TOKEN": "ghp-db-secret-1",
                    },
                }
            }
        }
        posted = mask_mcp_config(config)
        posted["mcpServers"]["db"]["env"]["DATABASE_URL"] = (
            f"{SECRET_MASK}postgres://app:pw-new@db.example/main"
        )
        restored = restore_masked_mcp_config(posted, config)
        env = restored["mcpServers"]["db"]["env"]
        assert env["DATABASE_URL"] == "postgres://app:pw-new@db.example/main"
        assert env["GITHUB_TOKEN"] == "ghp-db-secret-1"

    def test_multi_host_connection_urls_normalize_without_raising(self):
        same = "mongodb://u:p@h1:27017,h2:27017/db"
        rotated = "mongodb://u:p2@h1:27017,h2:27017/db"
        moved = "mongodb://u:p@h1:27017,h3:27017/db"
        assert _destination_env_value(same) == _destination_env_value(rotated)
        assert _destination_env_value(same) != _destination_env_value(moved)

    def test_changing_a_multi_host_uri_with_a_kept_mask_refuses_cleanly(self):
        uri = "mongodb://u:p@h1:27017,h2:27017/db"
        config = {
            "mcpServers": {
                "db": {
                    "command": "uvx",
                    "env": {
                        "MONGO_URI": uri,
                        "API_TOKEN": "tok-secret-1",
                    },
                }
            }
        }
        posted = mask_mcp_config(config)
        posted["mcpServers"]["db"]["env"]["MONGO_URI"] = (
            "mongodb://u:p@h1:27017,h3:27017/db"
        )
        with pytest.raises(UnresolvedMaskError) as caught:
            restore_masked_mcp_config(posted, config)
        assert "db" in caught.value.moved

    def test_a_multi_host_uri_password_rotation_keeps_another_masked_token(self):
        uri = "mongodb://u:p@h1:27017,h2:27017/db"
        config = {
            "mcpServers": {
                "db": {
                    "command": "uvx",
                    "env": {
                        "MONGO_URI": uri,
                        "API_TOKEN": "tok-secret-1",
                    },
                }
            }
        }
        posted = mask_mcp_config(config)
        posted["mcpServers"]["db"]["env"]["MONGO_URI"] = (
            f"{SECRET_MASK}mongodb://u:p2@h1:27017,h2:27017/db"
        )
        restored = restore_masked_mcp_config(posted, config)
        env = restored["mcpServers"]["db"]["env"]
        assert env["MONGO_URI"] == "mongodb://u:p2@h1:27017,h2:27017/db"
        assert env["API_TOKEN"] == "tok-secret-1"

    def test_a_jwt_like_password_is_not_treated_as_an_address(self):
        stored = copy.deepcopy(MCP)
        stored["mcpServers"]["local"]["env"]["API_JWT"] = (
            "eyJhbGciOiJIUzI1NiJ9.eyJleHAiOjE2MDAwMH0.sig123"
        )
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["API_JWT"] = (
            "eyJhbGciOiJIUzI1NiJ9.eyJleHAiOjE2MDAwMH0.newsig9"
        )
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = SECRET_MASK
        restored = restore_masked_mcp_config(posted, stored)
        env = restored["mcpServers"]["local"]["env"]
        assert env["API_JWT"] == (
            "eyJhbGciOiJIUzI1NiJ9.eyJleHAiOjE2MDAwMH0.newsig9"
        )
        assert env["GITHUB_TOKEN"] == "ghp-local-secret-1"

    def test_asterisks_beside_a_plain_stored_value_are_not_a_mask(self):
        posted = copy.deepcopy(MCP)
        posted["mcpServers"]["local"]["env"]["LOG_LEVEL"] = "***"
        assert not has_masked_mcp_values(posted, MCP)
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["LOG_LEVEL"] == "***"

    def test_asterisks_in_a_plain_value_are_not_a_mask(self):
        posted = copy.deepcopy(MCP)
        posted["mcpServers"]["local"]["env"]["LOG_FILTER"] = "***"
        assert not has_masked_mcp_values(posted, MCP)
        restored = restore_masked_mcp_config(posted, MCP)
        assert restored["mcpServers"]["local"]["env"]["LOG_FILTER"] == "***"

    def test_a_plain_value_is_not_a_mask(self):
        posted = copy.deepcopy(MCP)
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = "ghp-plain-1"
        assert not has_masked_mcp_values(posted, MCP)

    def test_non_server_documents_pass_through(self):
        assert mask_mcp_config({}) == {}
        assert restore_masked_mcp_config({"mcpServers": {}}, None) == {"mcpServers": {}}


class FakeConfig:
    def __init__(self, mcp):
        self.mcp = mcp
        self.user_mcp = None
        self.saved = False

    def load(self):
        pass

    def save(self):
        self.saved = True


def _handler():
    handler = MagicMock(spec=ext_module.MCPConfigFileHandler)
    handler.request = MagicMock()
    return handler


class TestMcpConfigHandler:
    @pytest.fixture
    def config(self, monkeypatch):
        config = FakeConfig(json.loads(json.dumps(MCP)))
        manager = SimpleNamespace(
            nbi_config=config,
            get_mcp_stdio_command_allowlist=lambda: [],
            update_mcp_servers=lambda: None,
        )
        monkeypatch.setattr(ext_module, "ai_service_manager", manager)
        return config

    def test_get_sends_no_credential(self, config):
        handler = _handler()
        ext_module.MCPConfigFileHandler.get.__wrapped__(handler)
        body = handler.finish.call_args[0][0]
        assert "tok-abcdef123456" not in body
        assert "ghp-local-secret-1" not in body
        assert "acme" in body

    def test_saving_the_masked_document_keeps_the_stored_values(self, config):
        handler = _handler()
        handler.request.body = json.dumps(mask_mcp_config(MCP)).encode()
        ext_module.MCPConfigFileHandler.post.__wrapped__(handler)
        assert config.saved
        assert config.user_mcp == MCP

    def test_an_unresolvable_mask_is_a_400_and_nothing_is_saved(self, config):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["renamed"] = posted["mcpServers"].pop("remote")
        handler = _handler()
        handler.request.body = json.dumps(posted).encode()
        ext_module.MCPConfigFileHandler.post.__wrapped__(handler)
        handler.set_status.assert_called_with(400)
        message = json.loads(handler.finish.call_args[0][0])["message"]
        assert "renamed.headers.Authorization" in message
        # The instruction leads and the names follow, so JupyterLab's cut at
        # 140 characters loses names, not the instruction.
        assert message.startswith("Enter the real value")
        assert message.index("renamed.headers.Authorization") < 80
        assert not config.saved

    def test_fringe_asterisks_use_their_own_save_message(self, config):
        stored = json.loads(json.dumps(MCP))
        stored["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "real-secret"
        config.mcp = stored
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["DB_PASSWORD"] = "N3wPass*"
        handler = _handler()
        handler.request.body = json.dumps(posted).encode()
        ext_module.MCPConfigFileHandler.post.__wrapped__(handler)
        handler.set_status.assert_called_with(400)
        message = json.loads(handler.finish.call_args[0][0])["message"]
        assert message.startswith("Retype the full value")
        assert "local.env.DB_PASSWORD" in message
        assert not config.saved

    def test_a_changed_proxy_is_a_400_and_nothing_is_saved(self, config):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["local"]["env"]["HTTPS_PROXY"] = "http://proxy.example:3128"
        handler = _handler()
        handler.request.body = json.dumps(posted).encode()
        ext_module.MCPConfigFileHandler.post.__wrapped__(handler)
        handler.set_status.assert_called_with(400)
        message = json.loads(handler.finish.call_args[0][0])["message"]
        assert message.startswith("Enter the masked values again")
        assert "local" in message
        assert not config.saved

    def test_a_single_label_auth_server_change_is_a_400_and_nothing_is_saved(self, config):
        stored = json.loads(json.dumps(MCP))
        stored["mcpServers"]["local"]["env"]["AUTH_SERVER"] = "corp-auth"
        config.mcp = stored
        posted = mask_mcp_config(stored)
        posted["mcpServers"]["local"]["env"]["AUTH_SERVER"] = "evil"
        handler = _handler()
        handler.request.body = json.dumps(posted).encode()
        ext_module.MCPConfigFileHandler.post.__wrapped__(handler)
        handler.set_status.assert_called_with(400)
        message = json.loads(handler.finish.call_args[0][0])["message"]
        assert message.startswith("Enter the masked values again")
        assert "local" in message
        assert not config.saved

    def test_a_token_pasted_beside_the_mask_is_saved_without_the_asterisks(self, config):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["local"]["env"]["GITHUB_TOKEN"] = f"{SECRET_MASK}ghp-new-9"
        handler = _handler()
        handler.request.body = json.dumps(posted).encode()
        ext_module.MCPConfigFileHandler.post.__wrapped__(handler)
        assert config.saved
        saved = config.user_mcp["mcpServers"]["local"]["env"]
        assert saved["GITHUB_TOKEN"] == "ghp-new-9"
        assert config.user_mcp["mcpServers"]["remote"] == MCP["mcpServers"]["remote"]

    def test_part_of_the_mask_left_in_the_editor_keeps_the_stored_token(self, config):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["remote"]["headers"]["Authorization"] = "*"
        handler = _handler()
        handler.request.body = json.dumps(posted).encode()
        ext_module.MCPConfigFileHandler.post.__wrapped__(handler)
        assert config.saved
        assert config.user_mcp == MCP

    def test_a_changed_destination_is_a_400_that_leads_with_the_instruction(self, config):
        posted = mask_mcp_config(MCP)
        posted["mcpServers"]["remote"]["url"] = "https://elsewhere.example"
        handler = _handler()
        handler.request.body = json.dumps(posted).encode()
        ext_module.MCPConfigFileHandler.post.__wrapped__(handler)
        handler.set_status.assert_called_with(400)
        message = json.loads(handler.finish.call_args[0][0])["message"]
        assert message.startswith("Enter the masked values again")
        assert "remote" in message
        assert not config.saved
        assert config.user_mcp is None


@pytest.fixture
def home_root(tmp_path, monkeypatch):
    """A workspace that is the home directory, as when JupyterLab starts in ~."""
    monkeypatch.setenv("HOME", str(tmp_path))
    nbi = tmp_path / ".jupyter" / "nbi"
    nbi.mkdir(parents=True)
    (nbi / "config.json").write_text('{"claude_settings": {"api_key": "sk-REAL-9999"}}')
    (nbi / "mcp.json").write_text("{}")
    (tmp_path / "notes.txt").write_text("api_key lives elsewhere\n")
    monkeypatch.setattr(util_mod, "_jupyter_root_dir", str(tmp_path))
    return tmp_path


def _run(tool, **kwargs):
    return asyncio.run(tool._tool_function(**kwargs))


class TestFileToolsRefuseNbiConfig:
    def test_read_file_refuses_config_and_still_reads_others(self, home_root):
        result = _run(toolsets.read_file, file_path=".jupyter/nbi/config.json")
        assert result == toolsets.PROTECTED_NBI_FILE_MESSAGE
        assert "REAL" not in result
        assert "elsewhere" in _run(toolsets.read_file, file_path="notes.txt")

    def test_write_tools_refuse_config(self, home_root):
        target = ".jupyter/nbi/mcp.json"
        assert _run(toolsets.write_to_file, file_path=target, content="x") == (
            toolsets.PROTECTED_NBI_FILE_MESSAGE
        )
        assert _run(
            toolsets.insert_content, file_path=target, line_number=1, content="x"
        ) == toolsets.PROTECTED_NBI_FILE_MESSAGE
        assert (home_root / ".jupyter/nbi/mcp.json").read_text() == "{}"

    def test_search_skips_config(self, home_root):
        result = _run(
            toolsets.search_files,
            pattern="**/*",
            directory=".",
            content_pattern="api_key",
        )
        assert "REAL" not in result
        assert "notes.txt" in result

    def test_search_reports_protected_when_only_config_would_match(self, home_root):
        result = _run(
            toolsets.search_files,
            pattern="**/*",
            directory=".jupyter/nbi",
            content_pattern="sk-REAL",
        )
        assert result == toolsets.PROTECTED_NBI_FILE_MESSAGE

    def test_a_symlink_to_config_is_refused(self, home_root):
        (home_root / "link.json").symlink_to(home_root / ".jupyter/nbi/config.json")
        assert _run(toolsets.read_file, file_path="link.json") == (
            toolsets.PROTECTED_NBI_FILE_MESSAGE
        )

    def test_editor_temp_copy_is_refused_wherever_it_is(self, home_root):
        (home_root / "nbi.mcp.temp.json").write_text("{}")
        assert is_protected_nbi_path(home_root / "nbi.mcp.temp.json")
        assert not is_protected_nbi_path(home_root / "notes.txt")

    def test_case_variants_of_a_file_that_does_not_exist_yet_are_refused(
        self, tmp_path, monkeypatch
    ):
        # On a case-insensitive filesystem these name the same files, and
        # neither the resolved path nor the inode can match one that is
        # not there yet.
        monkeypatch.setenv("HOME", str(tmp_path))
        assert is_protected_nbi_path(tmp_path / ".Jupyter" / "NBI" / "MCP.json")
        assert is_protected_nbi_path(tmp_path / ".jupyter" / "nbi" / "Config.JSON")
        assert is_protected_nbi_path(tmp_path / "Nbi.Mcp.Temp.JSON")
        assert not is_protected_nbi_path(tmp_path / ".jupyter" / "nbi" / "notes.json")


class TestStoredSecretRedaction:
    @pytest.fixture(autouse=True)
    def _clear(self):
        yield
        set_stored_secret_provider(None)

    def test_collects_keys_headers_and_secret_env_values(self):
        values = _all_stored_secrets(
            [
                {
                    "claude_settings": {"api_key": "sk-claude-1234"},
                    "acp_settings": {"api_key": "acp-key-12345"},
                    "chat_model": {
                        "properties": [
                            {"id": "api_key", "value": "proxy-key-98765"},
                            {"id": "base_url", "value": "https://proxy.example"},
                        ]
                    },
                }
            ],
            MCP,
        )
        assert {
            "sk-claude-1234",
            "acp-key-12345",
            "proxy-key-98765",
            "tok-abcdef123456",
            "ghp-local-secret-1",
        } <= set(values)
        assert "https://proxy.example" not in values
        assert "acme" not in values and "verbose-debug" not in values

    @pytest.mark.parametrize(
        "placeholder", ["not-needed", "lm-studio", "Dummy-API-Key", "sk_no_key_required", "ollama"]
    )
    def test_placeholder_keys_are_not_collected(self, placeholder):
        values = _all_stored_secrets(
            [
                {
                    "claude_settings": {"api_key": placeholder},
                    "chat_model": {
                        "properties": [{"id": "api_key", "value": placeholder}]
                    },
                }
            ],
            {"mcpServers": {"s": {"headers": {"Authorization": f"Bearer {placeholder}"}}}},
        )
        assert placeholder not in values

    def test_placeholder_is_left_alone_in_shell_output(self):
        set_stored_secret_provider(
            lambda: collect_stored_secrets(
                [{"claude_settings": {"api_key": "not-needed"}}], None
            )
        )
        text = "the value is not-needed here"
        assert redact_env_secrets(text) == text

    def test_a_real_key_next_to_a_placeholder_is_still_collected(self):
        values = _all_stored_secrets(
            [
                {
                    "claude_settings": {"api_key": "not-needed"},
                    "acp_settings": {"api_key": "acp-key-12345"},
                }
            ],
            None,
        )
        assert values == ["acp-key-12345"]

    def test_shell_output_loses_a_key_without_a_known_prefix(self):
        text = '{"api_key": "litellm-master-key-9f8e7d6c"}'
        assert "litellm-master-key" in redact_env_secrets(text)
        set_stored_secret_provider(lambda: ["litellm-master-key-9f8e7d6c"])
        assert "litellm-master-key" not in redact_env_secrets(text)

    def test_a_short_stored_mcp_token_is_scrubbed(self):
        set_stored_secret_provider(lambda: ["abc123"])
        assert redact_env_secrets("token abc123 here") == "token <redacted> here"

    def test_the_manager_reports_each_mcp_layer_separately(self):
        from notebook_intelligence.ai_service_manager import AIServiceManager

        manager = AIServiceManager.__new__(AIServiceManager)
        manager._nbi_config = SimpleNamespace(
            user_config={},
            env_config={},
            env_mcp={"mcpServers": {"shared": {"env": {"ADMIN_TOKEN": "admin-token-12345"}}}},
            user_mcp={"mcpServers": {"mine": {"env": {"MY_TOKEN": "user-token-67890"}}}},
        )
        manager.get_model_properties = lambda *args: []
        explicit, named = manager.stored_secret_values_for_redaction()
        values = explicit + named
        assert {"admin-token-12345", "user-token-67890"} <= set(values)

    def test_the_manager_scrubs_provider_secret_properties(self):
        from notebook_intelligence.ai_service_manager import AIServiceManager
        from notebook_intelligence.api import LLMProviderProperty

        manager = AIServiceManager.__new__(AIServiceManager)
        manager._nbi_config = SimpleNamespace(
            user_config={
                "chat_model": {
                    "provider": "test",
                    "model": "m",
                    "properties": [
                        {"id": "access_token", "value": "oauth-live-secret-42"}
                    ],
                }
            },
            env_config={},
            env_mcp={},
            user_mcp={},
        )
        manager.get_model_properties = lambda *_args: [
            LLMProviderProperty(
                id="access_token",
                name="Access token",
                description="token",
                value="",
                secret=True,
            )
        ]
        set_stored_secret_provider(manager.stored_secret_values_for_redaction)
        assert "oauth-live-secret-42" not in redact_env_secrets(
            "leaked oauth-live-secret-42 in output"
        )

    def test_a_failing_provider_does_not_break_redaction(self):
        def boom():
            raise RuntimeError("config unreadable")

        set_stored_secret_provider(boom)
        assert redact_env_secrets("hello") == "hello"


class TestCliErrorScrubbing:
    """`claude mcp add` takes env and header values as flags, and the
    handlers forward the CLI's error text to the browser."""

    def _manager(self, tmp_path, monkeypatch, stderr):
        from pathlib import Path

        from notebook_intelligence.claude_mcp_manager import ClaudeMCPManager

        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
        monkeypatch.setattr(
            "notebook_intelligence._claude_cli.resolve_claude_cli_path",
            lambda: "/usr/local/bin/claude",
        )

        async def fake_subprocess(*argv, **kwargs):
            proc = MagicMock()

            async def communicate():
                return (b"", stderr)

            proc.communicate = communicate
            proc.returncode = 1
            return proc

        monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_subprocess)
        project = tmp_path / "project"
        project.mkdir()
        return ClaudeMCPManager(working_dir=str(project))

    def test_header_and_env_values_are_scrubbed_from_the_error(
        self, tmp_path, monkeypatch
    ):
        stderr = (
            b"error: invalid header 'Authorization: Bearer tok-abcdef123456'; "
            b"env GITHUB_TOKEN=ghp-local-secret-1 rejected"
        )
        manager = self._manager(tmp_path, monkeypatch, stderr)
        with pytest.raises(ValueError) as caught:
            asyncio.run(
                manager.add_server(
                    name="srv",
                    scope="user",
                    transport="http",
                    command_or_url="https://mcp.example",
                    headers={"Authorization": "Bearer tok-abcdef123456"},
                    env={"GITHUB_TOKEN": "ghp-local-secret-1"},
                )
            )
        message = str(caught.value)
        assert "tok-abcdef123456" not in message
        assert "ghp-local-secret-1" not in message
        assert "invalid header" in message

    def _add(self, manager, **kwargs):
        return asyncio.run(
            manager.add_server(
                name="srv",
                scope="user",
                transport="http",
                command_or_url="https://mcp.example",
                **kwargs,
            )
        )

    def test_a_non_string_value_is_a_cli_error_not_a_crash(
        self, tmp_path, monkeypatch
    ):
        manager = self._manager(tmp_path, monkeypatch, b"error: could not add")
        with pytest.raises(ValueError, match="could not add"):
            self._add(manager, env={"PORT": 8080}, headers={"X-Retries": 3})

    def test_a_short_secret_is_scrubbed(self, tmp_path, monkeypatch):
        manager = self._manager(
            tmp_path, monkeypatch, b"rejected 'Authorization: Bearer abc123' (abc123)"
        )
        with pytest.raises(ValueError) as caught:
            self._add(manager, headers={"Authorization": "Bearer abc123"})
        assert "abc123" not in str(caught.value)
        assert "rejected" in str(caught.value)

    def test_the_longer_secret_goes_first(self, tmp_path, monkeypatch):
        manager = self._manager(tmp_path, monkeypatch, b"bad token pw1234567")
        with pytest.raises(ValueError) as caught:
            self._add(manager, env={"API_KEY": "pw1234567", "DB_PASSWORD": "pw12"})
        assert "pw1234567" not in str(caught.value)
        assert "4567" not in str(caught.value)

    def test_an_authorization_value_is_scrubbed_under_any_name(
        self, tmp_path, monkeypatch
    ):
        manager = self._manager(tmp_path, monkeypatch, b"rejected Bearer s3cr3tvalue")
        with pytest.raises(ValueError) as caught:
            self._add(manager, headers={"X-Custom": "Bearer s3cr3tvalue"})
        assert "s3cr3tvalue" not in str(caught.value)

    def test_run_together_names_and_url_passwords_are_scrubbed(
        self, tmp_path, monkeypatch
    ):
        manager = self._manager(
            tmp_path,
            monkeypatch,
            b"failed: pgpass-9981 and ngrok-tok-77 at redis://:redispw@cache:6379",
        )
        with pytest.raises(ValueError) as caught:
            self._add(
                manager,
                env={
                    "PGPASSWORD": "pgpass-9981",
                    "NGROK_AUTHTOKEN": "ngrok-tok-77",
                    "CACHE_URL": "redis://:redispw@cache:6379",
                },
            )
        message = str(caught.value)
        assert "pgpass-9981" not in message
        assert "ngrok-tok-77" not in message
        assert "redispw" not in message

    def test_a_password_in_the_args_is_scrubbed(
        self, tmp_path, monkeypatch
    ):
        manager = self._manager(
            tmp_path,
            monkeypatch,
            b"bad --dsn=postgres://u:dsn-pw-5678@db.example/main",
        )
        with pytest.raises(ValueError) as caught:
            asyncio.run(
                manager.add_server(
                    name="srv",
                    scope="user",
                    transport="stdio",
                    command_or_url="npx",
                    args=[
                        "server",
                        "--dsn=postgres://u:dsn-pw-5678@db.example/main",
                    ],
                )
            )
        message = str(caught.value)
        assert "dsn-pw-5678" not in message
        assert "db.example" in message

    def test_a_password_in_the_url_is_scrubbed(self, tmp_path, monkeypatch):
        manager = self._manager(
            tmp_path,
            monkeypatch,
            b"bad url https://bob:url-pw-1234@mcp.example",
        )
        with pytest.raises(ValueError) as caught:
            asyncio.run(
                manager.add_server(
                    name="srv",
                    scope="user",
                    transport="http",
                    command_or_url="https://bob:url-pw-1234@mcp.example",
                )
            )
        message = str(caught.value)
        assert "url-pw-1234" not in message
        assert "mcp.example" in message

    def test_a_custom_auth_scheme_token_is_scrubbed(self, tmp_path, monkeypatch):
        manager = self._manager(
            tmp_path, monkeypatch, b"invalid token falkey-abcdef123"
        )
        with pytest.raises(ValueError) as caught:
            self._add(
                manager, headers={"Authorization": "Key falkey-abcdef123"}
            )
        assert "falkey-abcdef123" not in str(caught.value)

    def test_a_password_with_at_in_the_url_is_scrubbed(
        self, tmp_path, monkeypatch
    ):
        password = "P@ssw0rd!x"
        manager = self._manager(tmp_path, monkeypatch, f"bad {password}".encode())
        with pytest.raises(ValueError) as caught:
            asyncio.run(
                manager.add_server(
                    name="srv",
                    scope="user",
                    transport="http",
                    command_or_url=f"https://bob:{password}@mcp.example",
                )
            )
        assert password not in str(caught.value)

    def test_a_password_in_an_env_url_is_scrubbed(self, tmp_path, monkeypatch):
        manager = self._manager(
            tmp_path, monkeypatch, b"connect failed: secretpw"
        )
        with pytest.raises(ValueError) as caught:
            self._add(
                manager,
                env={
                    "JDBC_URL": "jdbc:postgresql://u:secretpw@db.example/main",
                },
            )
        assert "secretpw" not in str(caught.value)

    def test_values_that_are_not_credentials_stay_readable(
        self, tmp_path, monkeypatch
    ):
        manager = self._manager(
            tmp_path,
            monkeypatch,
            b"error: NODE_ENV=production with application/json failed",
        )
        with pytest.raises(ValueError) as caught:
            self._add(
                manager,
                env={"NODE_ENV": "production"},
                headers={"Content-Type": "application/json"},
            )
        assert "production" in str(caught.value)
        assert "application/json" in str(caught.value)

    def test_stored_credentials_are_scrubbed_even_when_not_in_the_call(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(
            "notebook_intelligence.util._stored_secret_provider",
            lambda: ["proxy-master-key-0042"],
        )
        manager = self._manager(
            tmp_path, monkeypatch, b"401 Received API Key = proxy-master-key-0042"
        )
        with pytest.raises(ValueError) as caught:
            asyncio.run(manager.remove_server("srv", "user"))
        assert "proxy-master-key-0042" not in str(caught.value)


class TestClaudeStreamErrorScrubbing:
    def test_inline_stream_error_marker_is_scrubbed(self, monkeypatch):
        from notebook_intelligence.claude import ClaudeChatModel

        monkeypatch.setattr(
            "notebook_intelligence.util._stored_secret_provider",
            lambda: ["proxy-master-key-0042"],
        )
        model = ClaudeChatModel.__new__(ClaudeChatModel)
        model._model_id = "claude-sonnet-test"
        model._model_name = "Claude Sonnet (test)"
        model._context_window = 200000
        model._supports_tools = True
        model._client = MagicMock()
        boom = RuntimeError("401 Received API Key = proxy-master-key-0042")
        model._client.messages.stream = MagicMock(side_effect=boom)
        response = MagicMock()

        with pytest.raises(RuntimeError):
            model.completions(
                messages=[{"role": "user", "content": "x"}], response=response
            )

        payload = response.stream.call_args_list[-1].args[0]
        assert "proxy-master-key-0042" not in repr(payload)
        assert "Stream interrupted" in payload["choices"][0]["delta"]["content"]
        assert "proxy-master-key-0042" not in payload["nbi_stream_error"]

    def test_collects_from_each_mcp_layer_separately(self):
        # The merge replaces the environment file's whole mcpServers block as
        # soon as the user's file has one, so a merged document loses the
        # administrator's tokens.
        env_mcp = {"mcpServers": {"shared": {"env": {"ADMIN_TOKEN": "admin-token-12345"}}}}
        user_mcp = {"mcpServers": {"mine": {"env": {"MY_TOKEN": "user-token-67890"}}}}
        values = _all_stored_secrets([], [env_mcp, user_mcp])
        assert {"admin-token-12345", "user-token-67890"} <= set(values)


class TestRedactionCaches:
    """The path check and the credential list are reused between calls; the
    reuse must not outlive a change that matters."""

    @pytest.fixture(autouse=True)
    def _clear(self):
        yield
        set_stored_secret_provider(None)

    def _counting_provider(self, values):
        calls = []

        def provider():
            calls.append(1)
            return list(values)

        return provider, calls

    def test_credentials_are_collected_once_across_many_lines(self):
        provider, calls = self._counting_provider(["litellm-master-key-9f8e7d6c"])
        set_stored_secret_provider(provider)
        for _ in range(50):
            assert "<redacted>" in redact_env_secrets("key litellm-master-key-9f8e7d6c")
        assert len(calls) == 1

    def test_invalidating_picks_up_a_changed_credential(self):
        values = ["first-secret-value-1"]
        set_stored_secret_provider(lambda: list(values))
        assert "first-secret-value-1" not in redact_env_secrets("first-secret-value-1")
        values[:] = ["second-secret-value-2"]
        util_mod.invalidate_stored_secret_cache()
        assert "second-secret-value-2" not in redact_env_secrets("second-secret-value-2")

    def test_config_save_and_load_invalidate(self, tmp_path):
        from notebook_intelligence.config import NBIConfig

        config = NBIConfig.__new__(NBIConfig)
        config.nbi_user_dir = str(tmp_path / "nbi")
        config.user_config_file = str(tmp_path / "nbi" / "config.json")
        config.user_mcp_file = str(tmp_path / "nbi" / "mcp.json")
        config.env_config_file = str(tmp_path / "env-config.json")
        config.env_mcp_file = str(tmp_path / "env-mcp.json")
        config.deprecated_env_config_file = str(tmp_path / "dep-env.json")
        config.deprecated_user_config_file = str(tmp_path / "dep-user.json")
        config.user_config, config.env_config = {}, {}
        config.user_mcp, config.env_mcp = {}, {}
        provider, calls = self._counting_provider(["litellm-master-key-9f8e7d6c"])
        set_stored_secret_provider(provider)

        redact_env_secrets("x")
        redact_env_secrets("x")
        assert len(calls) == 1
        config.save()
        redact_env_secrets("x")
        assert len(calls) == 2
        config.load()
        redact_env_secrets("x")
        assert len(calls) == 3

    def test_a_swapped_provider_is_never_served_stale_values(self, monkeypatch):
        set_stored_secret_provider(lambda: ["old-provider-secret-1"])
        redact_env_secrets("x")
        monkeypatch.setattr(
            util_mod, "_stored_secret_provider", lambda: ["new-provider-secret-2"]
        )
        assert "new-provider-secret-2" not in redact_env_secrets("new-provider-secret-2")

    def test_a_failing_provider_is_retried_not_cached(self):
        state = {"fail": True}

        def provider():
            if state["fail"]:
                raise RuntimeError("config unreadable")
            return ["recovered-secret-value"]

        set_stored_secret_provider(provider)
        assert redact_env_secrets("recovered-secret-value") == "recovered-secret-value"
        state["fail"] = False
        assert "recovered-secret-value" not in redact_env_secrets("recovered-secret-value")

    def test_a_newly_registered_protected_path_is_noticed(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        extra = tmp_path / "elsewhere" / "extra-config.json"
        extra.parent.mkdir()
        extra.write_text("{}")
        assert not is_protected_nbi_path(extra)
        monkeypatch.setattr(
            util_mod, "_registered_protected_paths", set(util_mod._registered_protected_paths)
        )
        util_mod.register_protected_paths([extra])
        assert is_protected_nbi_path(extra)

    def test_a_repointed_symlink_is_noticed_after_the_ttl(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        nbi = tmp_path / ".jupyter" / "nbi"
        nbi.mkdir(parents=True)
        shared_a = tmp_path / "shared-a.json"
        shared_b = tmp_path / "shared-b.json"
        shared_a.write_text("{}")
        shared_b.write_text("{}")
        (nbi / "config.json").symlink_to(shared_a)
        monkeypatch.setattr(util_mod, "_PROTECTED_PATHS_CACHE_SECONDS", 0.0)
        assert is_protected_nbi_path(shared_a) and not is_protected_nbi_path(shared_b)
        (nbi / "config.json").unlink()
        (nbi / "config.json").symlink_to(shared_b)
        assert is_protected_nbi_path(shared_b)


class TestReviewFixes:
    @pytest.fixture(autouse=True)
    def _clear(self):
        yield
        set_stored_secret_provider(None)

    def test_bearer_placeholder_is_not_collected(self):
        values = _all_stored_secrets(
            [], {"mcpServers": {"s": {"headers": {"Authorization": "Bearer not-needed"}}}}
        )
        assert values == []

    def test_embedding_model_keys_are_collected(self):
        values = _all_stored_secrets(
            [
                {
                    "embedding_model": {
                        "properties": [{"id": "api_key", "value": "embed-secret-key-1"}]
                    }
                }
            ],
            None,
        )
        assert "embed-secret-key-1" in values

    def test_mcp_env_url_passwords_are_collected(self):
        values = _all_stored_secrets(
            [],
            {
                "mcpServers": {
                    "db": {
                        "env": {
                            "DATABASE_URL": "postgres://user:db-pass-secret@localhost/db"
                        }
                    }
                }
            },
        )
        assert "postgres://user:db-pass-secret@localhost/db" in values
        assert "db-pass-secret" in values

    def test_mcp_args_url_passwords_are_collected(self):
        values = _all_stored_secrets(
            [],
            {
                "mcpServers": {
                    "pg": {
                        "command": "npx",
                        "args": [
                            "server",
                            "--dsn=postgres://u:pg-arg-secret@db.example/main",
                        ],
                    }
                }
            },
        )
        assert "pg-arg-secret" in values

    def test_mcp_bearer_values_are_collected_under_neutral_names(self):
        values = _all_stored_secrets(
            [],
            {
                "mcpServers": {
                    "s": {"headers": {"X-Production": "Bearer tok-under-neutral-name"}}
                }
            },
        )
        assert "tok-under-neutral-name" in values

    def test_provider_secret_property_ids_are_collected(self):
        values = _all_stored_secrets(
            [
                {
                    "chat_model": {
                        "properties": [{"id": "access_token", "value": "oauth-access-999"}]
                    }
                }
            ],
            None,
            secret_ids_for_model=lambda _type, _model: frozenset({"access_token"}),
        )
        assert values == ["oauth-access-999"]

    def test_short_name_matched_values_do_not_over_redact_shell_output(self):
        mcp = {
            "mcpServers": {
                "s": {
                    "env": {
                        "MAX_TOKENS": "4096",
                        "AUTH_ENABLED": "true",
                        "DB_PASSWORD": "test",
                    }
                }
            }
        }
        set_stored_secret_provider(lambda: collect_stored_secrets([], mcp))
        text = "ok: true, ctx 4096, ran pytest"
        assert redact_env_secrets(text) == text

    def test_longer_stored_secrets_are_redacted_before_shorter_ones(self):
        set_stored_secret_provider(
            lambda: (["zzzztestzzzzlongsecret", "test"], [])
        )
        assert "longsecret" not in redact_env_secrets("zzzztestzzzzlongsecret")

    def test_a_broken_model_lookup_still_redacts_other_stored_keys(self):
        from notebook_intelligence.ai_service_manager import AIServiceManager

        manager = AIServiceManager.__new__(AIServiceManager)
        manager._nbi_config = SimpleNamespace(
            user_config={
                "claude_settings": {"api_key": "sk-claude-still-secret"},
                "chat_model": {
                    "provider": "broken",
                    "model": "m",
                    "properties": [
                        {"id": "access_token", "value": "extension-only-secret"}
                    ],
                },
            },
            env_config={},
            env_mcp={},
            user_mcp={},
        )

        def broken_properties(*_args):
            raise RuntimeError("broken provider")

        manager.get_model_properties = broken_properties
        set_stored_secret_provider(manager.stored_secret_values_for_redaction)
        assert "sk-claude-still-secret" not in redact_env_secrets(
            "leak sk-claude-still-secret"
        )
        assert "extension-only-secret" in redact_env_secrets(
            "leak extension-only-secret"
        )

    def test_a_save_during_collection_is_not_cached(self):
        calls = []

        def provider():
            calls.append(1)
            if len(calls) == 1:
                # A config save lands while this walk is in progress.
                util_mod.invalidate_stored_secret_cache()
            return ["litellm-master-key-9f8e7d6c"]

        set_stored_secret_provider(provider)
        redact_env_secrets("x")
        redact_env_secrets("x")
        assert len(calls) == 2  # the first result predated the save
        redact_env_secrets("x")
        assert len(calls) == 2  # the second was cached normally

    def test_a_hard_link_to_the_config_is_protected(self, home_root):
        link = home_root / "innocent-name.json"
        import os

        os.link(home_root / ".jupyter/nbi/config.json", link)
        assert is_protected_nbi_path(link)
        assert _run(toolsets.read_file, file_path="innocent-name.json") == (
            toolsets.PROTECTED_NBI_FILE_MESSAGE
        )

    def test_config_save_drops_the_protected_cache(self, tmp_path):
        from notebook_intelligence.config import NBIConfig

        config = NBIConfig.__new__(NBIConfig)
        config.nbi_user_dir = str(tmp_path / "nbi")
        config.user_config_file = str(tmp_path / "nbi" / "config.json")
        config.user_mcp_file = str(tmp_path / "nbi" / "mcp.json")
        config.user_config, config.user_mcp = {}, {}
        is_protected_nbi_path(tmp_path / "x.json")
        assert util_mod._protected_paths_cache is not None
        config.save()
        assert util_mod._protected_paths_cache is None

    def test_config_load_drops_the_protected_cache(self, tmp_path):
        from notebook_intelligence.config import NBIConfig

        config = NBIConfig.__new__(NBIConfig)
        config.nbi_user_dir = str(tmp_path / "nbi")
        config.user_config_file = str(tmp_path / "nbi" / "config.json")
        config.user_mcp_file = str(tmp_path / "nbi" / "mcp.json")
        config.env_config_file = str(tmp_path / "env-config.json")
        config.env_mcp_file = str(tmp_path / "env-mcp.json")
        config.deprecated_env_config_file = str(tmp_path / "dep-env.json")
        config.deprecated_user_config_file = str(tmp_path / "dep-user.json")
        config.user_config, config.env_config = {}, {}
        config.user_mcp, config.env_mcp = {}, {}
        is_protected_nbi_path(tmp_path / "x.json")
        assert util_mod._protected_paths_cache is not None
        config.load()
        assert util_mod._protected_paths_cache is None

    def test_a_mention_cannot_reach_the_config_through_a_symlink(self, home_root):
        from notebook_intelligence.chatbook_mentions import _safe_relative_path

        (home_root / "docs").mkdir()
        (home_root / "docs" / "notes.json").symlink_to(
            home_root / ".jupyter/nbi/config.json"
        )
        with pytest.raises(ValueError, match="unsafe mention path"):
            _safe_relative_path("docs/notes.json")
        assert _safe_relative_path("notes.txt").name == "notes.txt"


class TestClaudeChatErrorScrubbing:
    def _stream(self, participant):
        from notebook_intelligence.api import ChatResponse, MarkdownData
        from notebook_intelligence import i18n
        from tests.test_claude_client import _make_chat_request

        response = MagicMock(spec=ChatResponse, trans=i18n.english())
        asyncio.run(participant.handle_chat_request(_make_chat_request(), response))
        return [
            call.args[0].content
            for call in response.stream.call_args_list
            if isinstance(call.args[0], MarkdownData)
        ]

    @pytest.fixture(autouse=True)
    def _provider(self):
        set_stored_secret_provider(lambda: ["proxy-master-key-0042"])
        yield
        set_stored_secret_provider(None)

    def test_the_bail_out_string_is_scrubbed(self):
        from tests.test_claude_client import _make_participant

        participant = _make_participant()
        participant._client.query.return_value = "401 Received API Key = proxy-master-key-0042"
        messages = self._stream(participant)
        assert any("Claude agent error" in m for m in messages)
        assert "proxy-master-key-0042" not in " ".join(messages)

    def test_an_exception_is_scrubbed(self):
        from tests.test_claude_client import _make_participant

        participant = _make_participant()
        participant._client.query.side_effect = RuntimeError(
            "401 Received API Key = proxy-master-key-0042"
        )
        messages = self._stream(participant)
        assert any("Error" in m for m in messages)
        assert "proxy-master-key-0042" not in " ".join(messages)

    def test_the_log_does_not_keep_the_raw_error(self, caplog):
        from tests.test_claude_client import _make_participant

        participant = _make_participant()
        participant._client.query.side_effect = RuntimeError(
            "401 Received API Key = proxy-master-key-0042"
        )
        with caplog.at_level("ERROR"):
            self._stream(participant)
        assert "Error while handling Claude chat request" in caplog.text
        assert "proxy-master-key-0042" not in caplog.text

    def test_the_inline_model_warning_does_not_keep_the_raw_error(
        self, monkeypatch, caplog
    ):
        from notebook_intelligence import claude as claude_mod

        monkeypatch.setenv("PROXY_API_KEY", "proxy-master-key-0042")
        monkeypatch.setattr(claude_mod, "_inline_model_construction_warned", False)
        with caplog.at_level("WARNING"):
            try:
                raise RuntimeError("401 Received API Key = proxy-master-key-0042")
            except RuntimeError:
                claude_mod.warn_inline_completion_model_unavailable_once()
        assert "Could not create the Claude inline completion model" in caplog.text
        assert "proxy-master-key-0042" not in caplog.text


class TestRawErrorLogs:
    """The log is the other place an error is written, so it must not keep the
    text the browser is spared."""

    KEY = "proxy-master-key-0042"

    @pytest.fixture(autouse=True)
    def _proxy_key(self, monkeypatch):
        monkeypatch.setenv("PROXY_API_KEY", self.KEY)

    def test_the_model_list_fetch_does_not_log_the_raw_error(self, monkeypatch, caplog):
        from notebook_intelligence import claude as claude_mod

        def boom(*args, **kwargs):
            raise RuntimeError(f"401 Received API Key = {self.KEY}")

        monkeypatch.setattr(claude_mod, "_create_anthropic_client", boom)
        with caplog.at_level("WARNING"):
            claude_mod.fetch_claude_models("k", None)
        assert "Failed to fetch Claude models" in caplog.text
        assert self.KEY not in caplog.text

    def test_a_failed_agent_connect_does_not_log_the_raw_error(self, caplog):
        from unittest.mock import AsyncMock

        from tests.test_claude_client import _make_client

        client = _make_client()
        client._get_client = AsyncMock(
            side_effect=RuntimeError(f"401 Received API Key = {self.KEY}")
        )
        with caplog.at_level("ERROR"):
            asyncio.run(client._client_thread_func())
        assert "Error occurred while running MCP server thread" in caplog.text
        assert self.KEY not in caplog.text

    def test_the_inline_chat_failure_does_not_log_the_raw_error(
        self, monkeypatch, caplog
    ):
        from notebook_intelligence import claude as claude_mod
        from notebook_intelligence.api import ChatResponse
        from notebook_intelligence import i18n
        from tests.test_claude_client import _make_participant

        def boom(*args, **kwargs):
            raise RuntimeError(f"401 Received API Key = {self.KEY}")

        monkeypatch.setattr(claude_mod, "ClaudeChatModel", boom)
        response = MagicMock(spec=ChatResponse, trans=i18n.english())
        with caplog.at_level("ERROR"):
            asyncio.run(
                _make_participant().handle_inline_chat_request(MagicMock(), response)
            )
        assert "Error while handling chat request" in caplog.text
        assert self.KEY not in caplog.text


class TestCustomHeadersScrubbing:
    def test_gateway_credentials_in_custom_headers_are_scrubbed(self, monkeypatch):
        from notebook_intelligence.util import redact_env_secrets

        monkeypatch.setenv(
            "ANTHROPIC_CUSTOM_HEADERS",
            "x-api-key: gw-key-1234567\n"
            "Authorization: Bearer gw-bearer-7654321\n"
            "anthropic-beta: tools-2026-01-01",
        )
        text = (
            "401 gw-key-1234567 rejected; sent 'Bearer gw-bearer-7654321' "
            "and then gw-bearer-7654321 alone, with anthropic-beta tools-2026-01-01"
        )
        out = redact_env_secrets(text)
        assert "gw-key-1234567" not in out
        assert "gw-bearer-7654321" not in out
        # A header that is not a credential stays readable.
        assert "tools-2026-01-01" in out

    def test_a_short_header_value_does_not_cut_other_words(self, monkeypatch):
        from notebook_intelligence.util import redact_env_secrets

        monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "x-api-key: gate")
        assert redact_env_secrets("the gate to the gateway") == "the gate to the gateway"

    def test_headers_are_split_on_newlines_only_like_the_sdk(self):
        from notebook_intelligence.credential_mask import custom_header_secret_values

        values = custom_header_secret_values("x-api-key: abc12345\rdef67890\n")
        assert "abc12345\rdef67890" in values

    def test_a_passphrase_is_one_value(self):
        from notebook_intelligence.credential_mask import credential_parts

        assert credential_parts("correct horse") == ["correct horse"]
        assert credential_parts("Bearer abc123") == ["Bearer abc123", "abc123"]
        assert credential_parts("Key falkey-abcdef123") == [
            "Key falkey-abcdef123",
            "falkey-abcdef123",
        ]

    def test_an_unset_or_malformed_setting_changes_nothing(self, monkeypatch):
        from notebook_intelligence.util import redact_env_secrets

        monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS", raising=False)
        assert redact_env_secrets("plain error") == "plain error"
        monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "no colon here\n: \nname:")
        assert redact_env_secrets("plain error") == "plain error"
