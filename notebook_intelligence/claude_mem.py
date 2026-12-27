# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>
"""Opt-in, hardened client and toolset helpers for the Claude-Mem (:37777) worker."""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence

from notebook_intelligence.api import Toolset, auto_approve, tool

DEFAULT_WORKER_URL = "http://127.0.0.1:37777"
USER_AGENT = "claude-mem-notebook-intelligence/0.1.0"
MAX_RESPONSE_BYTES = 1_048_576  # 1 MiB
DEFAULT_TIMEOUT_SECONDS = 2.5
MIN_SEMANTIC_QUERY_CHARS = 20
MAX_SCRUB_PASSES = 8
MAX_SCRUB_INPUT_CHARS = 262_144
MAX_SCRUB_STEPS_CAP = 524_288

LOCAL_MCP_COMMAND = "npx"
LOCAL_MCP_ARGS = ("-y", "claude-mem@17.18.1", "mcp")
LOCAL_MCP_INSTALL_COMMAND = "npx claude-mem install"
HOSTED_MCP_URL = "https://cmem.ai/api/mcp"
HOSTED_OAUTH_REGISTER_URL = "https://cmem.ai/oauth/register"

_FORBIDDEN_HEADERS = frozenset({"origin", "referer"})
_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})
_REFUSAL_STATUS_KEYS = ("success", "saved", "ok")
_STRUCTURAL_OBS_ID_PATTERNS = (
    re.compile(r"^\s*\|\s*#(\d+)\s*\|"),
    re.compile(r"^\s*(?:[-*]|\#+)\s+#(\d+)\b"),
    re.compile(r"^\s*#(\d+)(?:\s|$|:|\||—|-)"),
)
_USER_PROMPT_HEADING_RE = re.compile(
    r"^\s*(?:\#+\s*)?User\s+Prompt\s+#\d+\b",
    re.IGNORECASE,
)

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?"
            r"-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.IGNORECASE,
        ),
        "[REDACTED_PEM]",
    ),
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*", re.IGNORECASE),
        "[REDACTED_PEM]",
    ),
    (
        re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{6,}", re.IGNORECASE),
        "[REDACTED]",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9])sk-(?:proj-|ant-[a-z0-9]+-|live-|test-)?"
            r"[A-Za-z0-9_-]{8,}(?![A-Za-z0-9])",
            re.IGNORECASE,
        ),
        "[REDACTED]",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{12,}(?![A-Za-z0-9])",
            re.IGNORECASE,
        ),
        "[REDACTED]",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9_]{8,}(?![A-Za-z0-9])",
            re.IGNORECASE,
        ),
        "[REDACTED]",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9])AIza[A-Za-z0-9_-]{12,}(?![A-Za-z0-9])",
            re.IGNORECASE,
        ),
        "[REDACTED]",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9])AKIA[A-Z0-9]{12,}(?![A-Za-z0-9])",
            re.IGNORECASE,
        ),
        "[REDACTED]",
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9])xox[bpas]-[A-Za-z0-9-]{8,}(?![A-Za-z0-9])",
            re.IGNORECASE,
        ),
        "[REDACTED]",
    ),
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail closed on any HTTP 3xx redirect response."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Mapping[str, str],
        newurl: str,
    ) -> None:
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            f"Redirects are disabled (HTTP {code})",
            headers,  # type: ignore[arg-type]
            fp,
        )


@dataclass(frozen=True)
class ScrubResult:
    text: str
    ok: bool
    truncated: bool = False
    pass_exhausted: bool = False


@dataclass
class ClaudeMemConfig:
    enabled: bool = False
    allow_save: bool = False
    allow_remote: bool = False
    worker_url: str = DEFAULT_WORKER_URL
    project: str = ""
    token: str = ""
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    @classmethod
    def from_nbi_config(
        cls,
        nbi_config: Any = None,
        *,
        environ: Optional[Mapping[str, str]] = None,
    ) -> "ClaudeMemConfig":
        env = os.environ if environ is None else environ
        section: Mapping[str, Any] = {}
        if nbi_config is not None:
            raw_section = (
                nbi_config.get("claude_mem", {})
                if hasattr(nbi_config, "get")
                else {}
            )
            if isinstance(raw_section, Mapping):
                section = raw_section

        def _bool_opt(env_key: str, section_key: str, default: bool = False) -> bool:
            raw = env.get(env_key)
            if raw is not None:
                return raw.strip().lower() in _TRUTHY_VALUES
            val = section.get(section_key, default)
            if isinstance(val, bool):
                return val
            return str(val).strip().lower() in _TRUTHY_VALUES

        worker_url = env.get("CLAUDE_MEM_WORKER_URL")
        if worker_url is None:
            worker_url = str(section.get("worker_url", DEFAULT_WORKER_URL))

        project = env.get("CLAUDE_MEM_PROJECT")
        if project is None:
            project = str(section.get("project", ""))

        token = env.get("CLAUDE_MEM_TOKEN")
        if token is None:
            token = str(section.get("token", ""))

        raw_timeout = env.get("CLAUDE_MEM_TIMEOUT_SECONDS")
        if raw_timeout is None:
            raw_timeout = str(section.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
        try:
            timeout_seconds = float(raw_timeout)
        except (TypeError, ValueError):
            timeout_seconds = DEFAULT_TIMEOUT_SECONDS
        if timeout_seconds <= 0:
            timeout_seconds = DEFAULT_TIMEOUT_SECONDS

        return cls(
            enabled=_bool_opt("CLAUDE_MEM_ENABLED", "enabled", False),
            allow_save=_bool_opt("CLAUDE_MEM_ALLOW_SAVE", "allow_save", False),
            allow_remote=_bool_opt("CLAUDE_MEM_ALLOW_REMOTE", "allow_remote", False),
            worker_url=worker_url,
            project=project,
            token=token,
            timeout_seconds=timeout_seconds,
        )


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _is_ascii_whitespace(ch: str) -> bool:
    return ch in (" ", "\t", "\n", "\r", "\f")


def derive_project_name(workspace_dir: str | os.PathLike[str]) -> str:
    """Derive a deterministic `<basename>-<sha256_8>` project identifier."""
    raw = os.fspath(workspace_dir)
    if not isinstance(raw, str) or _has_control_chars(raw):
        raise ValueError("workspace_dir must not contain control characters")
    trimmed = raw.strip()
    if not trimmed:
        raise ValueError("workspace_dir must not be empty")
    normalized = trimmed.replace("\\", "/").rstrip("/") or "/"
    parts = [part for part in normalized.split("/") if part]
    raw_base = parts[-1] if parts else "workspace"
    base = re.sub(r"[^A-Za-z0-9._-]", "-", raw_base) or "workspace"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8]
    return f"{base}-{digest}"


def validate_project(
    project: str,
    *,
    locked_project: Optional[str] = None,
) -> str:
    """Validate configured project name; fail closed if empty or mismatched."""
    if not isinstance(project, str) or _has_control_chars(project):
        raise ValueError("Claude-Mem project must not contain control characters")
    trimmed = project.strip()
    if not trimmed:
        raise ValueError("Claude-Mem project must not be empty")
    if locked_project is not None:
        if not isinstance(locked_project, str) or _has_control_chars(locked_project):
            raise ValueError("Locked CLAUDE_MEM_PROJECT is invalid")
        locked_trimmed = locked_project.strip()
        if not locked_trimmed:
            raise ValueError("Locked CLAUDE_MEM_PROJECT must not be empty")
        if trimmed != locked_trimmed:
            raise ValueError("Claude-Mem project does not match locked CLAUDE_MEM_PROJECT")
    return trimmed


def is_loopback_host(hostname: str) -> bool:
    """Return True if hostname resolves lexically to localhost or IPv4/IPv6 loopback."""
    host = hostname.strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped.is_loopback
    return False


def validate_worker_url(raw_url: str, *, allow_remote: bool = False) -> str:
    """Validate and normalize the worker base URL on every request."""
    if not isinstance(raw_url, str) or _has_control_chars(raw_url):
        raise ValueError("Claude-Mem worker_url contains invalid control characters")
    trimmed = raw_url.strip()
    if not trimmed or any(ch.isspace() for ch in trimmed):
        raise ValueError("Claude-Mem worker_url must be a valid URL without whitespace")
    parsed = urllib.parse.urlsplit(trimmed)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("Claude-Mem worker_url must use http:// or https://")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Claude-Mem worker_url must not contain embedded credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("Claude-Mem worker_url must not include query or fragment")
    hostname = parsed.hostname
    if not hostname:
        raise ValueError("Claude-Mem worker_url must include a hostname")
    loopback = is_loopback_host(hostname)
    if not loopback:
        if not allow_remote:
            raise ValueError("Non-loopback worker_url requires allow_remote=True")
        if scheme != "https":
            raise ValueError("Non-loopback worker_url requires https://")
    base_path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, parsed.netloc, base_path, "", ""))


def validate_optional_token(token: Optional[str]) -> str:
    if token is None:
        return ""
    if not isinstance(token, str) or _has_control_chars(token):
        raise ValueError("Claude-Mem token contains invalid control characters")
    return token.strip()


def _matches_ascii_ci(text: str, index: int, target_lower: str) -> bool:
    end = index + len(target_lower)
    if end > len(text):
        return False
    return text[index:end].lower() == target_lower


def _scan_tag_end(
    text: str,
    start_pos: int,
    steps: list[int],
    max_steps: int,
    *,
    allow_self_closing: bool,
) -> tuple[bool, bool, bool, int, bool]:
    pos = start_pos
    quote: Optional[str] = None
    prev_non_space = ""
    length = len(text)
    while pos < length:
        steps[0] += 1
        if steps[0] > max_steps:
            return True, False, False, pos, False
        ch = text[pos]
        if quote is not None:
            if ch == quote:
                quote = None
            pos += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            prev_non_space = ch
            pos += 1
            continue
        if ch == ">":
            return (
                False,
                True,
                False,
                pos + 1,
                allow_self_closing and prev_non_space == "/",
            )
        if ch == "<":
            return False, False, True, pos, False
        if not _is_ascii_whitespace(ch):
            prev_non_space = ch
        pos += 1
    return False, False, False, pos, False


def _is_reconstructed_span(orig_index: list[int], start: int, end_exclusive: int) -> bool:
    if end_exclusive <= start:
        return False
    return orig_index[end_exclusive - 1] - orig_index[start] != (end_exclusive - 1 - start)


def _scrub_private_pass(
    text: str,
    orig_index: list[int],
    steps: list[int],
    max_steps: int,
) -> tuple[bool, bool, bool, str, list[int]]:
    chars_out: list[str] = []
    idx_out: list[int] = []
    keep_start = 0
    stack: list[bool] = []
    cursor = 0
    removed = False
    removed_closed = False
    length = len(text)

    while cursor < length:
        steps[0] += 1
        if steps[0] > max_steps:
            return False, False, False, "", []
        lt = text.find("<", cursor)
        if lt == -1:
            break

        handled = False
        next_ch = text[lt + 1] if lt + 1 < length else ""
        if next_ch == "/" and _matches_ascii_ci(text, lt + 2, "private"):
            after = lt + 9
            after_ch = text[after] if after < length else ""
            if after_ch == ">" or _is_ascii_whitespace(after_ch):
                exceeded, closed, _, end_pos, _ = _scan_tag_end(
                    text,
                    after,
                    steps,
                    max_steps,
                    allow_self_closing=False,
                )
                if exceeded:
                    return False, False, False, "", []
                if closed:
                    if not stack:
                        if keep_start != -1 and lt > keep_start:
                            chars_out.append(text[keep_start:lt])
                            idx_out.extend(orig_index[keep_start:lt])
                        keep_start = end_pos
                        removed = True
                        removed_closed = True
                    else:
                        closer_reconstructed = _is_reconstructed_span(orig_index, lt, end_pos)
                        top_reconstructed = stack[-1]
                        if not (not top_reconstructed and closer_reconstructed):
                            stack.pop()
                            if not stack:
                                keep_start = end_pos
                                removed = True
                                removed_closed = True
                cursor = end_pos
                handled = True
        elif next_ch in ("p", "P") and _matches_ascii_ci(text, lt + 1, "private"):
            after = lt + 8
            after_ch = text[after] if after < length else ""
            if (
                after == length
                or after_ch == ">"
                or after_ch == "/"
                or _is_ascii_whitespace(after_ch)
            ):
                exceeded, closed, hit_lt, end_pos, self_closing = _scan_tag_end(
                    text,
                    after,
                    steps,
                    max_steps,
                    allow_self_closing=True,
                )
                if exceeded:
                    return False, False, False, "", []
                if closed:
                    if not stack and keep_start != -1 and lt > keep_start:
                        chars_out.append(text[keep_start:lt])
                        idx_out.extend(orig_index[keep_start:lt])
                    if not self_closing:
                        stack.append(_is_reconstructed_span(orig_index, lt, end_pos))
                        keep_start = -1
                    elif not stack:
                        keep_start = end_pos
                        removed_closed = True
                    removed = True
                    cursor = end_pos
                elif not hit_lt:
                    if not stack and keep_start != -1 and lt > keep_start:
                        chars_out.append(text[keep_start:lt])
                        idx_out.extend(orig_index[keep_start:lt])
                    keep_start = -1
                    removed = True
                    cursor = length
                else:
                    cursor = end_pos
                handled = True

        if not handled:
            cursor = lt + 1

    if not stack and keep_start != -1 and keep_start < length:
        chars_out.append(text[keep_start:length])
        idx_out.extend(orig_index[keep_start:length])
    elif stack:
        removed = True

    return True, removed, removed_closed, "".join(chars_out), idx_out


def strip_private_tags(
    text: str,
    *,
    max_steps: Optional[int] = None,
    max_passes: Optional[int] = None,
) -> ScrubResult:
    """Strip `<private>...</private>` blocks safely in linear time."""
    if not isinstance(text, str):
        return ScrubResult(text="", ok=False)
    if not text:
        return ScrubResult(text="", ok=True)
    if len(text) > MAX_SCRUB_INPUT_CHARS:
        return ScrubResult(text="", ok=False, truncated=True)

    raw_budget = len(text) * 4 + 64
    if max_steps is not None:
        budget = min(max_steps, MAX_SCRUB_STEPS_CAP)
    else:
        budget = min(raw_budget, MAX_SCRUB_STEPS_CAP)
    passes = MAX_SCRUB_PASSES if max_passes is None else max_passes
    steps = [0]
    current = text
    orig_index = list(range(len(text)))

    for _ in range(passes):
        ok, _, removed_closed, next_text, next_idx = _scrub_private_pass(
            current,
            orig_index,
            steps,
            budget,
        )
        if not ok:
            return ScrubResult(text="", ok=False, truncated=True)
        current = next_text
        orig_index = next_idx
        if not current or not removed_closed:
            return ScrubResult(text=current, ok=True)

    ok, _, removed_closed, final_text, _ = _scrub_private_pass(
        current,
        orig_index,
        steps,
        budget,
    )
    if not ok:
        return ScrubResult(text="", ok=False, truncated=True)
    if removed_closed:
        return ScrubResult(text="", ok=False, pass_exhausted=True)
    return ScrubResult(text=final_text, ok=True)


def redact_secrets(text: str) -> str:
    """Redact credentials, API keys, and PEM blocks from a string."""
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def sanitize_text(
    text: str,
    *,
    max_steps: Optional[int] = None,
    max_passes: Optional[int] = None,
) -> ScrubResult:
    """Strip `<private>` scopes and redact secrets from text."""
    scrubbed = strip_private_tags(text, max_steps=max_steps, max_passes=max_passes)
    if not scrubbed.ok:
        return scrubbed
    return ScrubResult(text=redact_secrets(scrubbed.text), ok=True)


def sanitize_metadata(
    value: Any,
    *,
    max_steps: Optional[int] = None,
    max_passes: Optional[int] = None,
) -> tuple[Any, bool, bool]:
    """Recursively scrub `<private>` tags and secrets from metadata keys & values."""
    if isinstance(value, str):
        res = sanitize_text(value, max_steps=max_steps, max_passes=max_passes)
        return res.text, res.ok, res.truncated
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for raw_key, raw_val in value.items():
            key_res = sanitize_text(str(raw_key), max_steps=max_steps, max_passes=max_passes)
            if not key_res.ok:
                return {}, False, key_res.truncated
            val_clean, val_ok, val_trunc = sanitize_metadata(
                raw_val,
                max_steps=max_steps,
                max_passes=max_passes,
            )
            if not val_ok:
                return {}, False, val_trunc
            out[key_res.text] = val_clean
        return out, True, False
    if isinstance(value, (list, tuple)):
        out_list: list[Any] = []
        for item in value:
            item_clean, item_ok, item_trunc = sanitize_metadata(
                item,
                max_steps=max_steps,
                max_passes=max_passes,
            )
            if not item_ok:
                return [], False, item_trunc
            out_list.append(item_clean)
        return out_list, True, False
    return value, True, False


def _matches_project(item: Mapping[str, Any], expected_project: str) -> bool:
    raw = item.get("project")
    if not isinstance(raw, str):
        return False
    return raw.strip() == expected_project


def _filter_project_items(items: Any, expected_project: str) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    return [
        dict(item)
        for item in items
        if isinstance(item, Mapping) and _matches_project(item, expected_project)
    ]


def extract_structural_observation_ids(text: str) -> list[int]:
    """Extract observation IDs from structural positions only."""
    if not isinstance(text, str) or not text:
        return []
    found: list[int] = []
    seen: set[int] = set()
    for line in text.splitlines():
        if _USER_PROMPT_HEADING_RE.match(line):
            continue
        for pattern in _STRUCTURAL_OBS_ID_PATTERNS:
            match = pattern.match(line)
            if match:
                obs_id = int(match.group(1))
                if obs_id > 0 and obs_id not in seen:
                    seen.add(obs_id)
                    found.append(obs_id)
                break
    return found


def extract_timeline_observation_ids(
    payload: Any,
    *,
    project: str,
) -> tuple[list[int], list[dict[str, Any]], bool]:
    """Extract observation IDs and filtered structured items from `/api/timeline`."""
    if not isinstance(payload, Mapping):
        return [], [], False
    if payload.get("isError") is True or payload.get("is_error") is True:
        return [], [], True

    obs_ids: list[int] = []
    seen: set[int] = set()
    filtered_obs: list[dict[str, Any]] = []

    raw_obs = payload.get("observations")
    if isinstance(raw_obs, list):
        for item in raw_obs:
            if not isinstance(item, Mapping):
                continue
            item_type = str(item.get("type") or item.get("kind") or "").strip().lower()
            if item_type == "user_prompt":
                continue
            if not _matches_project(item, project):
                continue
            filtered_obs.append(dict(item))
            raw_id = item.get("id")
            if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
                if raw_id not in seen:
                    seen.add(raw_id)
                    obs_ids.append(raw_id)

    text_chunks: list[str] = []
    for key in ("timeline", "text"):
        val = payload.get(key)
        if isinstance(val, str):
            text_chunks.append(val)
    content = payload.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, Mapping) and block.get("type") == "text":
                text_val = block.get("text")
                if isinstance(text_val, str):
                    text_chunks.append(text_val)
    elif isinstance(content, str):
        text_chunks.append(content)

    for chunk in text_chunks:
        for obs_id in extract_structural_observation_ids(chunk):
            if obs_id not in seen:
                seen.add(obs_id)
                obs_ids.append(obs_id)

    return obs_ids, filtered_obs, False


def _decode_bounded_json(raw_bytes: bytes) -> tuple[Any, Optional[str]]:
    if not raw_bytes:
        return {}, None
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return None, f"Invalid UTF-8 response: {exc}"
    try:
        return json.loads(text), None
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        return None, f"Invalid JSON response: {exc}"


def _build_safe_headers(*, include_auth: bool, token: str, has_body: bool) -> dict[str, str]:
    headers: dict[str, str] = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if has_body:
        headers["Content-Type"] = "application/json"
    if include_auth and token:
        headers["X-Claude-Mem-Token"] = token
        headers["Authorization"] = f"Bearer {token}"
    for key in list(headers):
        lower = key.lower()
        if lower in _FORBIDDEN_HEADERS or lower.startswith("sec-fetch-"):
            del headers[key]
    return headers


def get_claude_mem_mcp_servers(*, enabled: bool = False) -> dict[str, Any]:
    """Return pinned, disabled-by-default MCP server definitions for Claude-Mem."""
    return {
        "claude_mem_local": {
            "enabled": bool(enabled),
            "transport": "stdio",
            "command": LOCAL_MCP_COMMAND,
            "args": list(LOCAL_MCP_ARGS),
            "requires_api_key": False,
            "setup_command": LOCAL_MCP_INSTALL_COMMAND,
        },
        "claude_mem_hosted": {
            "enabled": bool(enabled),
            "transport": "streamable-http",
            "url": HOSTED_MCP_URL,
            "auth": "oauth2.1-pkce",
            "oauth_register_url": HOSTED_OAUTH_REGISTER_URL,
            "requires_api_key": False,
        },
    }


class ClaudeMemClient:
    """Hardened, opt-in HTTP client for the local Claude-Mem (:37777) worker."""

    def __init__(
        self,
        config: Optional[ClaudeMemConfig] = None,
        *,
        config_getter: Optional[Callable[[], ClaudeMemConfig]] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> None:
        self._config = config if config is not None else ClaudeMemConfig()
        self._config_getter = config_getter
        self._environ = os.environ if environ is None else environ
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
        )

    def _live_config(self) -> ClaudeMemConfig:
        if self._config_getter is not None:
            return self._config_getter()
        return self._config

    def _resolve_project(self, project_override: Optional[str] = None) -> str:
        cfg = self._live_config()
        locked = self._environ.get("CLAUDE_MEM_PROJECT")
        candidate = cfg.project if project_override is None else project_override
        if locked is not None and project_override is None and not cfg.project:
            candidate = locked
        return validate_project(candidate, locked_project=locked)

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        query: Optional[Mapping[str, Any]] = None,
        body: Optional[Mapping[str, Any]] = None,
        include_auth: bool = True,
    ) -> dict[str, Any]:
        cfg = self._live_config()
        if not cfg.enabled:
            return {
                "ok": False,
                "offline": False,
                "disabled": True,
                "error": "Claude-Mem integration is disabled",
            }

        base_url = validate_worker_url(cfg.worker_url, allow_remote=cfg.allow_remote)
        token = validate_optional_token(cfg.token) if include_auth else ""
        timeout = cfg.timeout_seconds if cfg.timeout_seconds > 0 else DEFAULT_TIMEOUT_SECONDS

        url = f"{base_url}{path}"
        if query:
            clean_params = {
                key: str(val)
                for key, val in query.items()
                if val is not None
            }
            if clean_params:
                url = f"{url}?{urllib.parse.urlencode(clean_params)}"

        encoded_body = None
        if body is not None:
            encoded_body = json.dumps(body, ensure_ascii=False).encode("utf-8")

        headers = _build_safe_headers(
            include_auth=include_auth,
            token=token,
            has_body=encoded_body is not None,
        )
        req = urllib.request.Request(url, data=encoded_body, headers=headers, method=method)

        try:
            with self._opener.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200) or 200)
                if 300 <= status < 400:
                    return {
                        "ok": False,
                        "offline": False,
                        "status": status,
                        "error": f"Redirects are disabled (HTTP {status})",
                    }
                raw_cl = resp.headers.get("Content-Length")
                expected_len: Optional[int] = None
                if raw_cl is not None:
                    try:
                        expected_len = int(raw_cl.strip())
                    except ValueError:
                        return {
                            "ok": False,
                            "offline": False,
                            "status": status,
                            "error": "Invalid Content-Length header",
                        }
                    if expected_len < 0 or expected_len > MAX_RESPONSE_BYTES:
                        return {
                            "ok": False,
                            "offline": False,
                            "status": status,
                            "error": "Response Content-Length exceeds 1 MiB limit",
                        }

                chunks: list[bytes] = []
                total = 0
                while True:
                    chunk = resp.read(65_536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_RESPONSE_BYTES:
                        return {
                            "ok": False,
                            "offline": False,
                            "status": status,
                            "error": "Response exceeds 1 MiB limit",
                        }
                    chunks.append(chunk)

                if expected_len is not None and total != expected_len:
                    return {
                        "ok": False,
                        "offline": False,
                        "status": status,
                        "error": "Truncated response stream",
                    }
                raw_bytes = b"".join(chunks)
                data, parse_err = _decode_bounded_json(raw_bytes)
                if parse_err is not None:
                    return {
                        "ok": False,
                        "offline": False,
                        "status": status,
                        "error": parse_err,
                    }
                return {"ok": True, "offline": False, "status": status, "data": data}
        except urllib.error.HTTPError as exc:
            return {
                "ok": False,
                "offline": False,
                "status": exc.code,
                "error": f"HTTP {exc.code}: {exc.reason}",
            }
        except (
            http.client.IncompleteRead,
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
        ) as exc:
            return {"ok": False, "offline": True, "error": str(exc)}

    def health(self) -> dict[str, Any]:
        """Query `GET /api/health` without sending auth headers."""
        res = self._request_json("GET", "/api/health", include_auth=False)
        if not res.get("ok"):
            return res
        return {
            "ok": True,
            "offline": False,
            "status": res["status"],
            "data": res["data"],
        }

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        offset: int = 0,
        obs_type: Optional[str] = None,
        result_type: Optional[str] = None,
        project: Optional[str] = None,
    ) -> dict[str, Any]:
        """Query `GET /api/search?format=json` with fail-closed project isolation."""
        cfg = self._live_config()
        if not cfg.enabled:
            return {"ok": False, "offline": False, "disabled": True, "observations": []}
        resolved_project = self._resolve_project(project)
        trimmed = query.strip() if isinstance(query, str) else ""
        if not trimmed:
            return {
                "ok": True,
                "offline": False,
                "observations": [],
                "sessions": [],
                "prompts": [],
                "totalResults": 0,
            }

        params: dict[str, Any] = {
            "format": "json",
            "query": trimmed,
            "project": resolved_project,
            "limit": max(1, int(limit)),
            "offset": max(0, int(offset)),
        }
        if obs_type:
            params["obs_type"] = obs_type
        if result_type:
            params["type"] = result_type

        res = self._request_json("GET", "/api/search", query=params, include_auth=True)
        if not res.get("ok"):
            return {**res, "observations": [], "sessions": [], "prompts": [], "totalResults": 0}

        payload = res["data"]
        if isinstance(payload, list):
            observations = _filter_project_items(payload, resolved_project)
            return {
                "ok": True,
                "offline": False,
                "observations": observations,
                "sessions": [],
                "prompts": [],
                "totalResults": len(observations),
            }
        if not isinstance(payload, Mapping):
            return {
                "ok": True,
                "offline": False,
                "observations": [],
                "sessions": [],
                "prompts": [],
                "totalResults": 0,
            }

        observations = _filter_project_items(
            payload.get("observations") or payload.get("results") or payload.get("items"),
            resolved_project,
        )
        sessions = _filter_project_items(payload.get("sessions"), resolved_project)
        prompts = _filter_project_items(payload.get("prompts"), resolved_project)
        return {
            "ok": True,
            "offline": False,
            "observations": observations,
            "sessions": sessions,
            "prompts": prompts,
            "totalResults": len(observations) + len(sessions) + len(prompts),
        }

    def semantic_context(
        self,
        query: str,
        *,
        limit: int = 10,
        project: Optional[str] = None,
    ) -> dict[str, Any]:
        """Query `POST /api/context/semantic` when `len(trimmed) >= 20`, else fall back."""
        cfg = self._live_config()
        if not cfg.enabled:
            return {
                "ok": False,
                "offline": False,
                "disabled": True,
                "context": "",
                "count": 0,
                "observations": [],
                "observation_ids": [],
            }
        resolved_project = self._resolve_project(project)
        trimmed = query.strip() if isinstance(query, str) else ""
        if not trimmed:
            return {
                "ok": True,
                "offline": False,
                "context": "",
                "count": 0,
                "observations": [],
                "observation_ids": [],
            }

        if len(trimmed) < MIN_SEMANTIC_QUERY_CHARS:
            fallback = self.search(trimmed, limit=limit, project=resolved_project)
            return {
                **fallback,
                "context": "",
                "count": len(fallback.get("observations", [])),
                "observation_ids": [
                    item["id"]
                    for item in fallback.get("observations", [])
                    if isinstance(item.get("id"), int) and not isinstance(item.get("id"), bool)
                ],
                "fallback": "search",
            }

        res = self._request_json(
            "POST",
            "/api/context/semantic",
            body={"q": trimmed, "project": resolved_project, "limit": max(1, int(limit))},
            include_auth=True,
        )
        if not res.get("ok"):
            fallback = self.search(trimmed, limit=limit, project=resolved_project)
            return {
                **fallback,
                "context": "",
                "count": len(fallback.get("observations", [])),
                "observation_ids": [
                    item["id"]
                    for item in fallback.get("observations", [])
                    if isinstance(item.get("id"), int) and not isinstance(item.get("id"), bool)
                ],
                "fallback": "search",
            }

        payload = res["data"]
        if not isinstance(payload, Mapping):
            return {
                "ok": True,
                "offline": False,
                "context": "",
                "count": 0,
                "observations": [],
                "observation_ids": [],
            }

        top_project = payload.get("project")
        if isinstance(top_project, str) and top_project.strip() != resolved_project:
            return {
                "ok": True,
                "offline": False,
                "context": "",
                "count": 0,
                "observations": [],
                "observation_ids": [],
            }

        context_text = payload.get("context") if isinstance(payload.get("context"), str) else ""
        raw_count = payload.get("count")
        count = raw_count if isinstance(raw_count, int) and not isinstance(raw_count, bool) else 0
        observations = _filter_project_items(
            payload.get("observations") or payload.get("results"),
            resolved_project,
        )
        obs_ids = extract_structural_observation_ids(context_text)
        for item in observations:
            item_id = item.get("id")
            if isinstance(item_id, int) and not isinstance(item_id, bool) and item_id > 0:
                if item_id not in obs_ids:
                    obs_ids.append(item_id)

        if count == 0 and observations:
            count = len(observations)

        return {
            "ok": True,
            "offline": False,
            "context": context_text,
            "count": count,
            "observations": observations,
            "observation_ids": obs_ids,
        }

    def timeline(
        self,
        *,
        anchor: Optional[int] = None,
        query: Optional[str] = None,
        depth_before: int = 3,
        depth_after: int = 3,
        project: Optional[str] = None,
    ) -> dict[str, Any]:
        """Query `GET /api/timeline` enforcing `anchor` XOR `query`."""
        cfg = self._live_config()
        if not cfg.enabled:
            return {
                "ok": False,
                "offline": False,
                "disabled": True,
                "observation_ids": [],
                "observations": [],
            }

        has_anchor = anchor is not None and not isinstance(anchor, bool)
        trimmed_query = query.strip() if isinstance(query, str) else ""
        has_query = bool(trimmed_query)
        if has_anchor == has_query:
            raise ValueError("timeline requires exactly one of anchor or query (XOR)")

        resolved_project = self._resolve_project(project)
        params: dict[str, Any] = {
            "project": resolved_project,
            "depth_before": max(0, int(depth_before)),
            "depth_after": max(0, int(depth_after)),
        }
        if has_anchor:
            params["anchor"] = int(anchor)  # type: ignore[arg-type]
        else:
            params["query"] = trimmed_query

        res = self._request_json("GET", "/api/timeline", query=params, include_auth=True)
        if not res.get("ok"):
            return {**res, "observation_ids": [], "observations": []}

        obs_ids, filtered_obs, is_err = extract_timeline_observation_ids(
            res["data"],
            project=resolved_project,
        )
        if is_err:
            return {
                "ok": False,
                "offline": False,
                "error": "Timeline returned isError: true",
                "observation_ids": [],
                "observations": [],
            }
        return {
            "ok": True,
            "offline": False,
            "observation_ids": obs_ids,
            "observations": filtered_obs,
        }

    def get_observations(
        self,
        ids: Sequence[int],
        *,
        project: Optional[str] = None,
    ) -> dict[str, Any]:
        """Query `POST /api/observations/batch` with `countAccess: false`."""
        cfg = self._live_config()
        if not cfg.enabled:
            return {"ok": False, "offline": False, "disabled": True, "observations": []}
        resolved_project = self._resolve_project(project)
        clean_ids = [
            int(item)
            for item in ids
            if isinstance(item, int) and not isinstance(item, bool) and item > 0
        ]
        if not clean_ids:
            return {"ok": True, "offline": False, "observations": []}

        res = self._request_json(
            "POST",
            "/api/observations/batch",
            body={"ids": clean_ids, "countAccess": False, "project": resolved_project},
            include_auth=True,
        )
        if not res.get("ok"):
            return {**res, "observations": []}

        payload = res["data"]
        if isinstance(payload, list):
            observations = _filter_project_items(payload, resolved_project)
        elif isinstance(payload, Mapping):
            observations = _filter_project_items(
                payload.get("observations") or payload.get("items"),
                resolved_project,
            )
        else:
            observations = []
        return {"ok": True, "offline": False, "observations": observations}

    def recall(
        self,
        query: str,
        *,
        limit: int = 5,
        project: Optional[str] = None,
    ) -> dict[str, Any]:
        """Run 3-step progressive disclosure recall (`search/semantic` -> `timeline` -> `batch`)."""
        cfg = self._live_config()
        if not cfg.enabled:
            return {
                "ok": False,
                "offline": False,
                "disabled": True,
                "context": "",
                "observations": [],
            }
        resolved_project = self._resolve_project(project)
        sem = self.semantic_context(query, limit=limit, project=resolved_project)
        if not sem.get("ok"):
            return {
                **sem,
                "context": "",
                "observations": [],
            }

        ids = list(sem.get("observation_ids", []))
        if not ids and sem.get("observations"):
            ids = [
                item["id"]
                for item in sem["observations"]
                if isinstance(item.get("id"), int) and not isinstance(item.get("id"), bool)
            ]

        if ids:
            tl = self.timeline(
                anchor=ids[0],
                depth_before=2,
                depth_after=2,
                project=resolved_project,
            )
            if tl.get("ok"):
                for tl_id in tl.get("observation_ids", []):
                    if tl_id not in ids:
                        ids.append(tl_id)

        observations = list(sem.get("observations", []))
        if ids:
            batch = self.get_observations(ids[:limit], project=resolved_project)
            if batch.get("ok") and batch.get("observations"):
                observations = batch["observations"]

        return {
            "ok": True,
            "offline": False,
            "context": sem.get("context", ""),
            "count": sem.get("count", len(observations)),
            "observations": observations[:limit],
        }

    def save(
        self,
        text: str,
        *,
        title: str = "",
        metadata: Optional[Mapping[str, Any]] = None,
        project: Optional[str] = None,
    ) -> dict[str, Any]:
        """Save an observation via `POST /api/memory/save` when explicitly enabled."""
        cfg = self._live_config()
        if not cfg.enabled or not cfg.allow_save:
            return {
                "ok": False,
                "saved": False,
                "offline": False,
                "disabled": True,
                "error": "Claude-Mem memory save is disabled",
            }

        resolved_project = self._resolve_project(project)

        text_clean = sanitize_text(text)
        if not text_clean.ok:
            return {
                "ok": False,
                "saved": False,
                "offline": False,
                "truncated": text_clean.truncated,
                "pass_exhausted": text_clean.pass_exhausted,
                "error": "Refused save: <private> scrubbing failed or exceeded scan limit",
            }
        trimmed_text = text_clean.text.strip()
        if not trimmed_text:
            return {
                "ok": False,
                "saved": False,
                "offline": False,
                "error": "Refused save: text is empty after privacy redaction",
            }

        title_clean = sanitize_text(title)
        if not title_clean.ok:
            return {
                "ok": False,
                "saved": False,
                "offline": False,
                "truncated": title_clean.truncated,
                "pass_exhausted": title_clean.pass_exhausted,
                "error": "Refused save: title <private> scrubbing failed or exceeded scan limit",
            }

        clean_metadata: dict[str, Any] = {}
        if metadata is not None:
            meta_val, meta_ok, meta_trunc = sanitize_metadata(dict(metadata))
            if not meta_ok:
                return {
                    "ok": False,
                    "saved": False,
                    "offline": False,
                    "truncated": meta_trunc,
                    "error": (
                        "Refused save: metadata <private> scrubbing failed or exceeded scan limit"
                    ),
                }
            if isinstance(meta_val, dict):
                clean_metadata = meta_val

        payload: dict[str, Any] = {
            "text": trimmed_text,
            "project": resolved_project,
        }
        if title_clean.text.strip():
            payload["title"] = title_clean.text.strip()
        if clean_metadata:
            payload["metadata"] = clean_metadata

        res = self._request_json("POST", "/api/memory/save", body=payload, include_auth=True)
        if not res.get("ok"):
            return {**res, "saved": False}

        data = res.get("data")
        if isinstance(data, Mapping):
            for key in _REFUSAL_STATUS_KEYS:
                if data.get(key) is False:
                    return {
                        "ok": False,
                        "saved": False,
                        "offline": False,
                        "status": res["status"],
                        "error": str(data.get("error") or f"Worker refused save ({key}=false)"),
                        "data": dict(data),
                    }
        return {
            "ok": True,
            "saved": True,
            "offline": False,
            "status": res["status"],
            "data": data,
        }


def create_claude_mem_toolset(
    nbi_config: Any = None,
    *,
    workspace_dir: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Toolset:
    """Create an opt-in NBI Toolset for project-isolated Claude-Mem recall and save."""

    def _get_client() -> ClaudeMemClient:
        def _getter() -> ClaudeMemConfig:
            cfg = ClaudeMemConfig.from_nbi_config(nbi_config, environ=environ)
            if not cfg.project and workspace_dir:
                cfg.project = derive_project_name(workspace_dir)
            return cfg

        return ClaudeMemClient(config_getter=_getter, environ=environ)

    @auto_approve
    @tool
    async def claude_mem_recall(query: str, limit: int = 5) -> str:
        """Recall project-isolated past session observations from the local Claude-Mem worker.

        Args:
            query: Search query describing the prior context or decision to recall.
            limit: Maximum number of observations to return (1-20).
        """
        client = _get_client()
        bounded_limit = max(1, min(int(limit), 20))
        try:
            result = client.recall(query, limit=bounded_limit)
        except ValueError as exc:
            result = {"ok": False, "error": str(exc), "observations": []}
        return json.dumps(result, ensure_ascii=False)

    @tool
    async def claude_mem_save(text: str, title: str = "") -> str:
        """Save a redacted observation to Claude-Mem when explicitly enabled by config/env.

        Args:
            text: Observation body to save (private tags and secrets are scrubbed before send).
            title: Optional short title for the observation.
        """
        client = _get_client()
        try:
            result = client.save(text, title=title)
        except ValueError as exc:
            result = {"ok": False, "saved": False, "error": str(exc)}
        return json.dumps(result, ensure_ascii=False)

    return Toolset(
        id="claude-mem",
        name="Claude-Mem",
        description="Opt-in persistent session memory via local Claude-Mem (:37777) worker",
        provider=None,
        tools=[claude_mem_recall, claude_mem_save],
        instructions=(
            "Use claude_mem_recall to inspect prior session decisions for the active project. "
            "Disabled unless explicitly enabled in user config or CLAUDE_MEM_ENABLED=1."
        ),
    )
