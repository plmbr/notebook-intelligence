import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from notebook_intelligence import claude_mem as cm_mod
from notebook_intelligence.claude_mem import (
    HOSTED_MCP_URL,
    HOSTED_OAUTH_REGISTER_URL,
    LOCAL_MCP_ARGS,
    LOCAL_MCP_COMMAND,
    MAX_RESPONSE_BYTES,
    USER_AGENT,
    ClaudeMemClient,
    ClaudeMemConfig,
    create_claude_mem_toolset,
    derive_project_name,
    get_claude_mem_mcp_servers,
    redact_secrets,
    sanitize_metadata,
    strip_private_tags,
    validate_worker_url,
)
from notebook_intelligence.config import NBIConfig


class _MockWorkerState:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.routes: dict[tuple[str, str], Any] = {}


def _start_mock_worker() -> tuple[ThreadingHTTPServer, _MockWorkerState, str]:
    state = _MockWorkerState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return

        def _handle(self, method: str) -> None:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            raw_body = self.rfile.read(length) if length > 0 else b""
            body_json = None
            if raw_body:
                try:
                    body_json = json.loads(raw_body.decode("utf-8"))
                except Exception:
                    body_json = raw_body.decode("utf-8", errors="replace")

            headers_lower = {k.lower(): v for k, v in self.headers.items()}
            state.requests.append(
                {
                    "method": method,
                    "path": parsed.path,
                    "query": parse_qs(parsed.query),
                    "headers": headers_lower,
                    "body": body_json,
                }
            )

            handler = state.routes.get((method, parsed.path))
            if handler is None:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                payload = b'{"error": "not found"}'
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if callable(handler):
                handler(self, parsed)
                return

            status, extra_headers, payload_bytes = handler
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for h_key, h_val in extra_headers.items():
                self.send_header(h_key, h_val)
            if "Content-Length" not in extra_headers and "content-length" not in extra_headers:
                self.send_header("Content-Length", str(len(payload_bytes)))
            self.end_headers()
            self.wfile.write(payload_bytes)

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, state, f"http://{host}:{port}"


def test_disabled_by_default_makes_zero_http_calls() -> None:
    server, state, url = _start_mock_worker()
    try:
        cfg = ClaudeMemConfig(worker_url=url, project="nbi-proj")
        assert cfg.enabled is False
        assert cfg.allow_save is False
        assert cfg.allow_remote is False
        client = ClaudeMemClient(cfg, environ={})

        assert client.health()["disabled"] is True
        assert client.search("notebook")["disabled"] is True
        assert client.semantic_context("long query with twenty plus chars")["disabled"] is True
        assert client.timeline(query="q")["disabled"] is True
        assert client.get_observations([1])["disabled"] is True
        assert client.recall("long query with twenty plus chars")["disabled"] is True
        assert client.save("note")["disabled"] is True
        assert state.requests == []
    finally:
        server.shutdown()
        server.server_close()


def test_health_omits_auth_headers_and_sends_clean_user_agent() -> None:
    server, state, url = _start_mock_worker()
    try:
        state.routes[("GET", "/api/health")] = (200, {}, b'{"status": "ok"}')
        cfg = ClaudeMemConfig(
            enabled=True,
            worker_url=url,
            project="nbi-proj",
            token="secret-token",
        )
        client = ClaudeMemClient(cfg, environ={})
        res = client.health()

        assert res["ok"] is True
        req = state.requests[0]
        assert req["headers"]["user-agent"] == USER_AGENT
        assert "x-claude-mem-token" not in req["headers"]
        assert "authorization" not in req["headers"]
        assert "origin" not in req["headers"]
        assert "referer" not in req["headers"]
        assert not any(k.startswith("sec-fetch-") for k in req["headers"])
    finally:
        server.shutdown()
        server.server_close()


def test_search_auth_obs_type_and_project_isolation() -> None:
    server, state, url = _start_mock_worker()
    try:
        payload = {
            "observations": [
                {"id": 1, "project": "nbi-proj", "title": "Keep"},
                {"id": 2, "project": "other-proj", "title": "Drop"},
                {"id": 3, "project": None, "title": "Drop null"},
                {"id": 4, "title": "Drop missing"},
            ],
            "sessions": [{"id": 10, "project": "nbi-proj"}],
            "prompts": [{"id": 20, "project": "other"}],
        }
        state.routes[("GET", "/api/search")] = (200, {}, json.dumps(payload).encode("utf-8"))
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=url, project="nbi-proj", token="tok-123"),
            environ={},
        )
        res = client.search("kernel tuning", obs_type="decision", result_type="observations")

        assert res["ok"] is True
        assert [item["id"] for item in res["observations"]] == [1]
        assert [item["id"] for item in res["sessions"]] == [10]
        assert res["prompts"] == []
        assert res["totalResults"] == 2

        req = state.requests[0]
        assert req["headers"]["x-claude-mem-token"] == "tok-123"
        assert req["headers"]["authorization"] == "Bearer tok-123"
        assert req["query"]["format"] == ["json"]
        assert req["query"]["obs_type"] == ["decision"]
        assert req["query"]["type"] == ["observations"]
    finally:
        server.shutdown()
        server.server_close()


def test_semantic_context_twenty_char_threshold_and_fallback() -> None:
    server, state, url = _start_mock_worker()
    try:
        state.routes[("GET", "/api/search")] = (
            200,
            {},
            json.dumps(
                {"observations": [{"id": 7, "project": "nbi-proj", "title": "Fallback"}]}
            ).encode("utf-8"),
        )
        state.routes[("POST", "/api/context/semantic")] = (
            200,
            {},
            json.dumps(
                {
                    "context": "### User Prompt #99\nInline #88\n| #12 | Decision |\n- #14 Note",
                    "count": 2,
                }
            ).encode("utf-8"),
        )
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=url, project="nbi-proj"),
            environ={},
        )

        blank = client.semantic_context("   ")
        assert blank["ok"] is True and blank["count"] == 0
        assert state.requests == []

        nineteen = "1234567890123456789"
        assert len(nineteen) == 19
        res_short = client.semantic_context(nineteen)
        assert res_short["ok"] is True
        assert res_short["fallback"] == "search"
        assert state.requests[-1]["path"] == "/api/search"

        twenty = "12345678901234567890"
        assert len(twenty) == 20
        res_long = client.semantic_context(twenty)
        assert res_long["ok"] is True
        assert res_long["count"] == 2
        assert res_long["observation_ids"] == [12, 14]
        assert state.requests[-1]["path"] == "/api/context/semantic"
        assert state.requests[-1]["body"]["q"] == twenty

        state.routes[("POST", "/api/context/semantic")] = (500, {}, b'{"error": "boom"}')
        res_fb = client.semantic_context("query exceeding twenty chars")
        assert res_fb["ok"] is True
        assert res_fb["fallback"] == "search"
        assert res_fb["observation_ids"] == [7]
    finally:
        server.shutdown()
        server.server_close()


def test_timeline_xor_is_error_and_structural_ids() -> None:
    server, state, url = _start_mock_worker()
    try:
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=url, project="nbi-proj"),
            environ={},
        )
        with pytest.raises(ValueError, match="XOR"):
            client.timeline(anchor=1, query="both")
        with pytest.raises(ValueError, match="XOR"):
            client.timeline()
        assert state.requests == []

        state.routes[("GET", "/api/timeline")] = (
            200,
            {},
            json.dumps(
                {
                    "isError": True,
                    "content": [{"type": "text", "text": "| #999 | Error text |"}],
                }
            ).encode("utf-8"),
        )
        err_res = client.timeline(anchor=1)
        assert err_res["ok"] is False
        assert err_res["observation_ids"] == []

        state.routes[("GET", "/api/timeline")] = (
            200,
            {},
            json.dumps(
                {
                    "observations": [
                        {"id": 101, "type": "observation", "project": "nbi-proj"},
                        {"id": 202, "type": "observation", "project": "other"},
                        {"id": 303, "type": "user_prompt", "project": "nbi-proj"},
                    ],
                    "timeline": (
                        "### User Prompt #555\n"
                        "Inline prose #888 should be ignored.\n"
                        "| #105 | Structural table row |"
                    ),
                }
            ).encode("utf-8"),
        )
        ok_res = client.timeline(query="session")
        assert ok_res["ok"] is True
        assert ok_res["observation_ids"] == [101, 105]
        assert [obs["id"] for obs in ok_res["observations"]] == [101]
    finally:
        server.shutdown()
        server.server_close()


def test_observations_batch_recall_and_save_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    server, state, url = _start_mock_worker()
    try:
        state.routes[("POST", "/api/context/semantic")] = (
            200,
            {},
            json.dumps({"context": "| #11 | Decision A |", "count": 1}).encode("utf-8"),
        )
        state.routes[("GET", "/api/timeline")] = (
            200,
            {},
            json.dumps(
                {"timeline": "### User Prompt #99\n| #11 | Decision A |\n| #12 | Context B |"}
            ).encode("utf-8"),
        )
        state.routes[("POST", "/api/observations/batch")] = (
            200,
            {},
            json.dumps(
                {
                    "observations": [
                        {"id": 11, "project": "nbi-proj", "title": "Decision A"},
                        {"id": 12, "project": "nbi-proj", "title": "Context B"},
                        {"id": 13, "project": "other", "title": "Leak"},
                    ]
                }
            ).encode("utf-8"),
        )
        cfg = ClaudeMemConfig(
            enabled=True,
            allow_save=False,
            worker_url=url,
            project="nbi-proj",
            token="tok-save",
        )
        client = ClaudeMemClient(cfg, environ={})

        recalled = client.recall("jupyterlab kernel selection decision")
        assert recalled["ok"] is True
        assert [obs["id"] for obs in recalled["observations"]] == [11, 12]
        assert state.requests[-1]["body"]["countAccess"] is False

        assert client.save("note")["saved"] is False
        cfg.allow_save = True
        assert client.save("<private>only private</private>")["saved"] is False

        before_count = len(state.requests)
        monkeypatch.setattr(cm_mod, "MAX_SCRUB_PASSES", 1)
        pass_payload = (
            "<p" + "<private>x</private>" + "rivate>a</p" + "<private>y</private>" + "rivate>"
        )
        pass_refused = client.save(pass_payload)
        assert pass_refused["saved"] is False and pass_refused["pass_exhausted"] is True
        assert len(state.requests) == before_count

        monkeypatch.setattr(cm_mod, "MAX_SCRUB_PASSES", 8)
        # Un-monkeypatched finite default scan cap refuses 600,000-char save locally (0 HTTP calls)
        res_600k = client.save("A" * 600_000)
        assert res_600k["ok"] is False and res_600k["saved"] is False
        assert res_600k["truncated"] is True
        assert len(state.requests) == before_count

        res_600k_tagged = client.save("<private>" + ("A" * 600_000) + "</private>keep")
        assert res_600k_tagged["ok"] is False and res_600k_tagged["saved"] is False
        assert res_600k_tagged["truncated"] is True
        assert len(state.requests) == before_count

        monkeypatch.setattr(cm_mod, "MAX_SCRUB_STEPS_CAP", 5)
        scan_refused = client.save('<private attr="' + ("a" * 50) + '">keep')
        assert scan_refused["saved"] is False and scan_refused["truncated"] is True
        assert len(state.requests) == before_count

        monkeypatch.setattr(cm_mod, "MAX_SCRUB_STEPS_CAP", 524_288)
        state.routes[("POST", "/api/memory/save")] = (
            200,
            {},
            json.dumps({"success": False, "error": "rejected"}).encode("utf-8"),
        )
        refusal = client.save(
            "Use Bearer abcdef123456 and sk-test12345678",
            title="Key ghp_1234567890",
            metadata={"AKIA123456789012": "AIza123456789012"},
        )
        assert refusal["ok"] is False and refusal["saved"] is False
        posted = state.requests[-1]
        assert posted["headers"]["x-claude-mem-token"] == "tok-save"
        assert posted["headers"]["authorization"] == "Bearer tok-save"
        assert "abcdef123456" not in posted["body"]["text"]
        assert "sk-test12345678" not in posted["body"]["text"]
        assert "ghp_1234567890" not in posted["body"]["title"]
        assert all("AKIA" not in k for k in posted["body"]["metadata"])
        assert all("AIza" not in str(v) for v in posted["body"]["metadata"].values())
    finally:
        server.shutdown()
        server.server_close()


def test_per_request_revalidation_redirects_and_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = ClaudeMemConfig(enabled=True, worker_url="http://127.0.0.1:37777", project="nbi-proj")
    client = ClaudeMemClient(cfg, environ={})
    cfg.worker_url = "https://remote.example.com"
    with pytest.raises(ValueError, match="allow_remote"):
        client.health()

    with pytest.raises(ValueError, match="https://"):
        validate_worker_url("http://remote.example.com", allow_remote=True)
    assert validate_worker_url("https://remote.example.com/", allow_remote=True) == (
        "https://remote.example.com"
    )

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    server, state, url = _start_mock_worker()
    try:
        cfg.worker_url = url
        state.routes[("GET", "/api/health")] = (302, {"Location": "http://127.0.0.1:1"}, b"")
        assert client.health()["status"] == 302

        state.routes[("GET", "/api/health")] = (
            200,
            {"Content-Length": str(MAX_RESPONSE_BYTES + 1)},
            b"{}",
        )
        assert "1 MiB" in client.health()["error"]

        state.routes[("GET", "/api/health")] = (200, {"Content-Length": "100"}, b'{"ok": true}')
        assert "Truncated" in client.health()["error"]

        state.routes[("GET", "/api/health")] = (200, {}, b'{"n": ' + (b"9" * 4500) + b"}")
        assert "Invalid JSON" in client.health()["error"]

        state.routes[("GET", "/api/health")] = (
            200,
            {},
            (b"[" * 10000) + b"1" + (b"]" * 10000),
        )
        assert "Invalid JSON" in client.health()["error"]
    finally:
        server.shutdown()
        server.server_close()

    assert client.health()["offline"] is True


def test_private_scrubber_reconstructed_closer_and_nbi_toolset(tmp_path: Any) -> None:
    tricky = "<private>outer</priv<private>inner</private>ate>STILL_SECRET</private>VISIBLE"
    res = strip_private_tags(tricky)
    assert res.ok is True and res.text == "VISIBLE"

    t0 = time.monotonic()
    assert strip_private_tags("<private " * 5000).ok is True
    assert (time.monotonic() - t0) < 0.5

    pem = "-----BEGIN RSA PRIVATE KEY-----\nXYZ\n-----END RSA PRIVATE KEY-----"
    assert "[REDACTED_PEM]" in redact_secrets(pem)
    meta, ok, _ = sanitize_metadata({"Bearer abcdef1234": "xoxb-1234567890"})
    assert ok is True
    assert "[REDACTED]" in next(iter(meta.keys()))
    assert meta[next(iter(meta.keys()))] == "[REDACTED]"

    proj = derive_project_name(tmp_path / "my notebook")
    assert proj.startswith("my-notebook-")

    nbi_cfg = NBIConfig.__new__(NBIConfig)
    nbi_cfg.env_config = {}
    nbi_cfg.user_config = {}
    assert nbi_cfg.claude_mem.enabled is False

    toolset = create_claude_mem_toolset(nbi_cfg, workspace_dir=str(tmp_path), environ={})
    assert toolset.id == "claude-mem"
    recall_tool = toolset.tools[0]
    save_tool = toolset.tools[1]
    recall_out = json.loads(
        asyncio.run(recall_tool.handle_tool_call(None, None, {}, {"query": "test"}))
    )
    save_out = json.loads(
        asyncio.run(save_tool.handle_tool_call(None, None, {}, {"text": "note"}))
    )
    assert recall_out["disabled"] is True
    assert save_out["disabled"] is True and save_out["saved"] is False

    presets = get_claude_mem_mcp_servers()
    assert presets["claude_mem_local"]["enabled"] is False
    assert presets["claude_mem_local"]["command"] == LOCAL_MCP_COMMAND
    assert tuple(presets["claude_mem_local"]["args"]) == LOCAL_MCP_ARGS
    assert presets["claude_mem_hosted"]["url"] == HOSTED_MCP_URL
    assert presets["claude_mem_hosted"]["oauth_register_url"] == HOSTED_OAUTH_REGISTER_URL
