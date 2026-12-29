# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

"""Keep stored API keys out of the capabilities response.

A key kept in config.json, whether typed in the settings panel or written by
hand, used to travel to the browser in clear text and fill a plain input. The
capabilities handler now sends ``SECRET_MASK`` in its place, and the config
handler maps the mask posted back onto the key it stands for. The panel can
then re-save its form untouched without overwriting the key it never saw.

The mask stands for the key the server held when it built the response. For a
model property that is the stored entry when it names the posted model and
has the property, and otherwise the value the live provider model holds: the
server keeps a model's values after another model is selected, and the
settings panel can show them again before anything is stored for that model.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urlparse


SECRET_MASK = "********"

# Property ids treated as credentials even when a provider did not set
# ``secret``, so an extension that names its key ``api_key`` cannot leak it by
# omission.
ALWAYS_SECRET_PROPERTY_IDS = frozenset({"api_key"})

# Property ids that say where a provider sends its key. A mask stands for the
# key stored for the address the server held when it built the response, so a
# mask posted with a different address resolves to empty: the stored key never
# follows an edit to a new host. A typed key is kept as typed.
DESTINATION_PROPERTY_IDS = frozenset({"base_url"})


def _address(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _destination_moved(posted: Any, reference: Any) -> bool:
    """Whether a posted settings dict names a different address than the
    reference one.

    An address the post leaves out is not a change. A present value is
    compared after ``_address`` normalization, so non-string values count too.
    """
    if not isinstance(posted, dict):
        return False
    reference = reference if isinstance(reference, dict) else {}
    return any(
        prop_id in posted
        and _address(posted[prop_id]) != _address(reference.get(prop_id))
        for prop_id in DESTINATION_PROPERTY_IDS
    )


def _is_secret_property(prop: dict, secret_ids: Iterable[str] = ()) -> bool:
    return (
        bool(prop.get("secret"))
        or prop.get("id") in ALWAYS_SECRET_PROPERTY_IDS
        or prop.get("id") in secret_ids
    )


def secret_property_ids(live_properties: Iterable[Any]) -> frozenset:
    """Ids of the properties a provider model flags ``secret``.

    ``live_properties`` are the model's ``LLMProviderProperty`` objects. The
    ids in ``ALWAYS_SECRET_PROPERTY_IDS`` are secret for every provider and are
    not repeated here.
    """
    return frozenset(
        prop.id for prop in live_properties or () if getattr(prop, "secret", False)
    )


def mask_secret(value: Any) -> Any:
    """The mask for a non-empty string; anything else unchanged.

    An empty value stays empty so the panel can tell "no key" from "a key".
    """
    if isinstance(value, str) and value:
        return SECRET_MASK
    return value


def resolve_posted_secret(posted: Any, current: Any) -> Any:
    """What to store for a secret value the panel posted.

    ``current`` is the key the mask stands for. A real key is anything else.

    - The mask, or a run of nothing but asterisks (part of the mask deleted
      with the selection lost), keeps ``current``. No key is made of asterisks
      alone, and storing one would replace the key with a placeholder.
    - Text typed around the mask (``********abc``, the caret placed after the
      selection was lost) keeps the typed text and drops the mask.
    - Anything else, including ``""`` to clear the key, is stored as posted.
    """
    if not isinstance(posted, str):
        return posted
    current = current if isinstance(current, str) else ""
    if posted and set(posted) == {"*"}:
        return current
    if SECRET_MASK in posted:
        return posted.replace(SECRET_MASK, "", 1)
    return posted


def mask_settings_api_key(settings: Optional[dict]) -> Optional[dict]:
    """A copy of a Claude or ACP settings dict with its ``api_key`` masked."""
    if not isinstance(settings, dict) or not settings.get("api_key"):
        return settings
    result = dict(settings)
    result["api_key"] = mask_secret(result["api_key"])
    return result


def restore_masked_api_key(
    posted: Any, stored: Any, stored_destination: Any = None
) -> Any:
    """Swap a posted mask for the stored ``api_key``.

    ``stored`` without a key yields an empty one: a mask with nothing behind it
    must not be saved as though it were the key. So does a post that names a
    different address than ``stored_destination`` (``stored`` unless given);
    see ``_destination_moved`` for how ``base_url`` is compared. The key was
    stored for the old address. That holds when the post leaves the
    key out too, so call this on the post as it arrived, before it is merged
    onto the stored settings. Pass the stored settings with an environment
    override applied when the response showed that address.
    """
    if not isinstance(posted, dict):
        return posted
    reference = stored if stored_destination is None else stored_destination
    moved = _destination_moved(posted, reference)
    if not isinstance(posted.get("api_key"), str):
        # A post that names a new address and leaves the key out would keep
        # the stored one when it is merged onto the stored settings.
        return {**posted, "api_key": ""} if moved else posted
    stored_key = stored.get("api_key", "") if isinstance(stored, dict) else ""
    if moved:
        stored_key = ""
    resolved = resolve_posted_secret(posted["api_key"], stored_key)
    if resolved == posted["api_key"]:
        return posted
    return {**posted, "api_key": resolved}


def mask_model_properties(models: list[dict]) -> list[dict]:
    """Copies of the model dicts with each secret property's value masked.

    The ``secret`` flag is set on what is sent, so the panel renders a
    password field for a property a provider left unflagged.
    """
    masked = []
    for model in models:
        properties = model.get("properties")
        if not isinstance(properties, list):
            masked.append(model)
            continue
        masked.append(
            {
                **model,
                "properties": [
                    {**prop, "value": mask_secret(prop.get("value")), "secret": True}
                    if _is_secret_property(prop)
                    else prop
                    for prop in properties
                ],
            }
        )
    return masked


def mask_model_config(model_config: Any, secret_ids: Iterable[str] = ()) -> Any:
    """A copy of a stored model entry (``{provider, model, properties:
    [{id, value}]}``) with secret property values masked.

    The capabilities response carries this entry as well as the model list,
    and both must mask. The entry holds only ids and values, so the ids a
    provider flags ``secret`` come from its model (``secret_property_ids``).
    """
    properties = model_config.get("properties") if isinstance(model_config, dict) else None
    if not isinstance(properties, list):
        return model_config
    return {
        **model_config,
        "properties": [
            {**prop, "value": mask_secret(prop.get("value"))}
            if isinstance(prop, dict) and _is_secret_property(prop, secret_ids)
            else prop
            for prop in properties
        ],
    }


def restore_masked_model_properties(
    posted: Any, stored: Any, live_properties: Iterable[Any] = ()
) -> Any:
    """Swap posted property masks for the values they stand for.

    A property's value comes from ``stored`` when that entry names the posted
    model and has the property, and otherwise from ``live_properties``, the
    posted model's ``LLMProviderProperty`` objects. A model the config does
    not name holds a value only in memory, and the entry for the model that is
    selected can lack a property the panel has not yet sent. A mask with no
    value behind it becomes empty, and so does one posted with a different
    ``base_url`` than that source holds (same rules as ``_destination_moved``).
    """
    if not isinstance(posted, dict) or not isinstance(posted.get("properties"), list):
        return posted
    live_properties = list(live_properties or ())
    secret_ids = secret_property_ids(live_properties)
    live_values = {prop.id: prop.value for prop in live_properties}
    same_model = (
        isinstance(stored, dict)
        and stored.get("provider") == posted.get("provider")
        and stored.get("model") == posted.get("model")
    )
    stored_values = {}
    if same_model and isinstance(stored.get("properties"), list):
        stored_values = {
            prop.get("id"): prop.get("value", "")
            for prop in stored["properties"]
            if isinstance(prop, dict)
        }
    def source_value(prop_id: Any) -> Any:
        return stored_values[prop_id] if prop_id in stored_values else live_values.get(prop_id, "")

    moved = any(
        isinstance(prop, dict)
        and prop.get("id") in DESTINATION_PROPERTY_IDS
        and _address(prop.get("value")) != _address(source_value(prop["id"]))
        for prop in posted["properties"]
    )
    properties = []
    for prop in posted["properties"]:
        if isinstance(prop, dict) and isinstance(prop.get("value"), str):
            if _is_secret_property(prop, secret_ids) or prop["value"] == SECRET_MASK:
                prop_id = prop.get("id")
                current = "" if moved else source_value(prop_id)
                resolved = resolve_posted_secret(prop["value"], current)
                if resolved != prop["value"]:
                    prop = {**prop, "value": resolved}
        properties.append(prop)
    if moved:
        # The live provider is only updated for the ids a post names, so a
        # secret the post leaves out would reach the new address from memory.
        posted_ids = {p.get("id") for p in properties if isinstance(p, dict)}
        known_ids = set(live_values) | set(stored_values)
        for prop_id in sorted(
            (secret_ids | ALWAYS_SECRET_PROPERTY_IDS) & known_ids - posted_ids
        ):
            properties.append({"id": prop_id, "value": ""})
    return {**posted, "properties": properties}


# MCP server entries carry credentials in two maps: stdio ``env`` and remote
# ``headers``. A name is split into words (on ``_``, ``-`` and camelCase) and
# read as a credential when one of them is a credential word (``X-Api-Key``,
# ``MY_KEY``, ``GITHUB_PAT``) or ends in a credential stem (``PGPASSWORD``,
# ``NGROK_AUTHTOKEN``), so ``KEYBOARD_LAYOUT`` and ``GIT_AUTHOR_NAME``
# are not. A name that ends in a word for a place or a label holds a location,
# not the credential (``TOKEN_FILE``, ``AUTH_URL``, ``SSH_AUTH_SOCK``,
# ``TOKEN_TYPE``), and a few names are known to hold a file path. A value
# carrying a password in its URL is a credential whatever its name
# (``DATABASE_URL``).
_MCP_SECRET_WORDS = frozenset(
    {
        "TOKEN", "TOKENS", "SECRET", "SECRETS", "PASSWORD", "PASSWD",
        "PASSPHRASE", "PASS", "KEY", "APIKEY", "ACCESSKEY", "SECRETKEY",
        "PRIVATEKEY", "APITOKEN", "AUTH", "AUTHORIZATION", "OAUTH",
        "CREDENTIAL", "CREDENTIALS", "BEARER", "COOKIE", "JWT", "DSN", "PAT",
    }
)
# Words that end in one of these are credentials too (``NGROK_AUTHTOKEN``).
# Only the stems that no ordinary word ends in: ``KEY`` and ``PASS`` would take
# ``MONKEY`` and ``BYPASS``.
_MCP_SECRET_STEMS = (
    "PASSWORD",
    "PASSWD",
    "PASSPHRASE",
    "TOKEN",
    "SECRET",
    "APIKEY",
    "ACCESSKEY",
    "SECRETKEY",
    "PRIVATEKEY",
    "CREDENTIAL",
    "COOKIE",
)
_MCP_SECRET_WORD_PAIRS = frozenset({("CONNECTION", "STRING")})
_MCP_LOCATION_WORDS = frozenset(
    {
        "PATH", "FILE", "DIR", "DIRECTORY", "URL", "URI", "ENDPOINT", "HOST",
        "NAME", "SOCK", "SOCKET", "TYPE",
    }
)
_MCP_PATH_VALUED_NAMES = frozenset({"GOOGLE_APPLICATION_CREDENTIALS"})
# Last segment of an env name that often holds a host, including when the
# name also matches the credential word list (``AUTH_SERVER``).
_MCP_ROUTING_WORDS = frozenset(
    {"SERVER", "REALM", "GATEWAY", "UPSTREAM", "PEER", "BROKER"}
)
_URL_WITH_PASSWORD = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://[^/\s:@]*:[^/\s@]+@")
_BARE_HOST = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::\d{1,5})?(?:/.*)?$"
)
_MCP_CREDENTIAL_FIELDS = ("env", "headers")
# Where a server's credentials are sent. A mask stands for a stored value only
# while these, and the server's ``env`` entries that name an address, are
# unchanged: restoring it onto a new URL or command, or a new host or proxy in the
# environment, would hand the stored credential to a different destination.
_MCP_DESTINATION_FIELDS = ("url", "command", "args")


def _name_words(name: Any) -> list:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(name))
    return [word for word in re.split(r"[^A-Za-z0-9]+", spaced.upper()) if word]


def _is_secret_word(word: str) -> bool:
    """A credential word, or a longer one that ends in a credential stem, which
    is how many tools run the words together (``PGPASSWORD``, ``AUTHTOKEN``)."""
    return word in _MCP_SECRET_WORDS or any(
        word.endswith(stem) for stem in _MCP_SECRET_STEMS
    )


def _is_secret_name(name: Any) -> bool:
    words = _name_words(name)
    if not words or "_".join(words) in _MCP_PATH_VALUED_NAMES:
        return False
    if words[-1] in _MCP_LOCATION_WORDS:
        return False
    return (
        any(_is_secret_word(word) for word in words)
        or any(pair in _MCP_SECRET_WORD_PAIRS for pair in zip(words, words[1:]))
        # ``PWD`` alone is the working directory; ``MYSQL_PWD`` is a password.
        or (len(words) > 1 and "PWD" in words)
    )


def _is_credential(name: Any, value: Any) -> bool:
    """Whether the entry holds a credential, by its name or by a URL with a
    password in its value."""
    return _is_secret_name(name) or (
        isinstance(value, str) and bool(_URL_WITH_PASSWORD.match(value))
    )


def _mcp_servers(config: Any) -> dict:
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    return servers if isinstance(servers, dict) else {}


def mask_mcp_server_credentials(server: dict) -> dict:
    """A copy of a Claude MCP server dict with every ``env`` and ``headers``
    value masked. The panel lists names only, so nothing there needs a value."""
    result = dict(server)
    for field in _MCP_CREDENTIAL_FIELDS:
        values = result.get(field)
        if isinstance(values, dict):
            result[field] = {key: mask_secret(value) for key, value in values.items()}
    return result


def mask_mcp_config(config: Any) -> Any:
    """A copy of an ``mcp.json`` document with credential-named ``env`` and
    ``headers`` values masked, for the editor that shows the file.

    Only names that look like credentials are masked, so settings such as
    ``PYTHONPATH`` stay editable. ``args`` and ``url`` are left as they are:
    a secret inside one cannot be told from the rest of the string.
    """
    result = copy.deepcopy(config)
    for server in _mcp_servers(result).values():
        if not isinstance(server, dict):
            continue
        for field in _MCP_CREDENTIAL_FIELDS:
            values = server.get(field)
            if isinstance(values, dict):
                for key, value in values.items():
                    if _is_credential(key, value):
                        values[key] = mask_secret(value)
    return result


def _mask_edit(key: Any, value: Any, stored_value: Any = None) -> Optional[str]:
    """How a posted ``env`` or ``headers`` value relates to the mask.

    ``"keep"`` means the mask, or a run of nothing but asterisks (part of the
    mask deleted): the stored value is wanted. ``"typed"`` means text pasted or
    typed beside the mask (``********ghp_new``): the text is the new value.
    ``None`` means a plain value. The editor is a text editor, so an edit can
    leave part of the mask behind. The mask only stands for a value that was
    masked, which ``stored_value`` (what is stored at this key) tells: a
    credential-named key, or a value such as a URL with a password. Without a
    stored value there was no mask to edit, so a new password that starts or
    ends with an asterisk is saved as typed. The exact mask is always read as
    one.
    """
    if not isinstance(value, str) or not value:
        return None
    if value == SECRET_MASK:
        return "keep"
    masked = _is_secret_name(key) or (
        isinstance(stored_value, str) and stored_value and _is_credential(key, stored_value)
    )
    if not masked:
        return None
    if set(value) == {"*"}:
        return "keep"
    if SECRET_MASK in value:
        return "typed"
    if isinstance(stored_value, str) and stored_value and _fringe_mask_only(value):
        return "refuse"
    if isinstance(stored_value, str) and stored_value:
        if _typed_beside_mask(value) is not None:
            return "typed"
    return None


def _fringe_mask_only(value: str) -> bool:
    """Asterisks on one end only (``hunter2*``), not typed text inside."""
    if SECRET_MASK in value or not value or "*" not in value:
        return False
    left = len(value) - len(value.lstrip("*"))
    right = len(value) - len(value.rstrip("*"))
    if not left or not right:
        return left + right <= len(SECRET_MASK)
    return False


def _typed_beside_mask(value: str) -> Optional[str]:
    """The text left of an edit that typed beside, or into, the mask.

    An edit to the mask is one insertion, deletion or replacement, so what is
    left of it sits at the ends of the value: ``********abc``, ``abc*****`` or
    ``***abc*****``. Call only when ``SECRET_MASK`` is present, or a non-empty
    stored value stood behind the mask; fringe-only asterisks are refused.
    """
    if SECRET_MASK in value:
        return value.replace(SECRET_MASK, "", 1)
    text = value.strip("*")
    if text and 0 < len(value) - len(text) <= len(SECRET_MASK):
        return text
    return None


def _stored_entry(stored_servers: dict, name: Any, field: str, key: Any) -> Any:
    server = stored_servers.get(name)
    values = server.get(field) if isinstance(server, dict) else None
    return values.get(key) if isinstance(values, dict) else None


def has_masked_mcp_values(config: Any, stored: Any) -> bool:
    """Whether a posted ``mcp.json`` carries any mask, or edit of one, to
    resolve against the ``stored`` one."""
    stored_servers = _mcp_servers(stored)
    return any(
        isinstance(server, dict)
        and any(
            isinstance(server.get(field), dict)
            and any(
                _mask_edit(key, value, _stored_entry(stored_servers, name, field, key))
                is not None
                for key, value in server[field].items()
            )
            for field in _MCP_CREDENTIAL_FIELDS
        )
        for name, server in _mcp_servers(config).items()
    )


class UnresolvedMaskError(ValueError):
    """A posted mask cannot be restored. ``names`` lists each as
    ``server.field.key`` so the handler can word the message in the user's
    language. ``moved`` lists the servers whose ``url``, ``command``, ``args``
    or non-mask ``env`` entries changed, whose masks are refused so the stored
    credential does not follow the edit. ``fringe`` lists values that carry
    ambiguous asterisks beside a stored secret."""

    def __init__(self, names: list, moved: Any = (), fringe: Any = ()):
        super().__init__(
            "Masked MCP values that cannot be restored: " + ", ".join(names)
        )
        self.names = list(names)
        self.moved = list(moved)
        self.fringe = list(fringe)


def _host_port(value: str) -> bool:
    if ":" not in value:
        return False
    host, _, port = value.rpartition(":")
    return bool(host) and port.isdigit()


def _domain_like(host: str) -> bool:
    parts = host.split(".")
    if len(parts) < 2 or not all(parts):
        return False
    tld = parts[-1]
    if tld.isdigit():
        return False
    # Reject base64-ish tokens (``jwt.header.payload``) that are not DNS names.
    return 2 <= len(tld) <= 63 and tld.isalpha()


def _bare_hostname(value: str) -> bool:
    """A hostname or host:port without a scheme (``evil.example.com``,
    ``evil:8443``). Values like ``Summer.2024`` are not hostnames."""
    value = (value or "").strip().split("/", 1)[0]
    if not value or not _BARE_HOST.match(value):
        return False
    host = value.rsplit(":", 1)[0] if _host_port(value) else value
    if host.lower() in ("localhost", "127.0.0.1", "::1"):
        return True
    if _host_port(value) and "." not in host:
        return True
    return _domain_like(host)


def _address_like(value: Any) -> bool:
    """Whether a value carries an address: a URL, a login before a host, or a
    bare hostname (``evil.example.com``, ``evil:8443``, ``user@proxy:3128``).
    A password with ``@`` in it (``n3w@pw``) is not an address."""
    if not isinstance(value, str) or not value.strip():
        return False
    value = value.strip()
    if "://" in value:
        return True
    if "@" in value:
        before, _, after = value.partition("@")
        if "://" in before or ":" in before:
            return True
        return _bare_hostname(after)
    return _bare_hostname(value)


def _env_key_carries_routing(name: Any) -> bool:
    words = _name_words(name)
    return bool(words) and words[-1] in _MCP_ROUTING_WORDS


def _host_token(value: Any) -> bool:
    """A short host-like token (``corp-auth``, ``redis``), not a URL or API key.

    Values with ``_`` are excluded; hyphenated strings such as ``sk-live-abc`` on
    a routing-named key still count as host tokens.
    """
    if not isinstance(value, str) or not value.strip():
        return False
    value = value.strip()
    if "://" in value or "@" in value or "_" in value:
        return False
    token = value.split("/", 1)[0]
    return bool(token) and len(token) <= 253 and bool(_BARE_HOST.match(token))


def _env_entry_counts_for_destination(key: Any, value: Any) -> bool:
    if not _is_credential(key, value):
        return True
    if _address_like(value):
        return True
    return _env_key_carries_routing(key) and _host_token(value)


def _url_netloc_hosts(netloc: str) -> str:
    """The host segment of a URL netloc, without userinfo."""
    if "@" in netloc:
        return netloc.rpartition("@")[2]
    return netloc


def _destination_env_value(value: Any) -> Any:
    """Normalize URL-with-password values so a password rotation on the same
    host does not look like a destination move."""
    if not isinstance(value, str) or not _URL_WITH_PASSWORD.match(value):
        return value
    parsed = urlparse(value)
    hosts = _url_netloc_hosts(parsed.netloc or "")
    # Replica-set URIs (``h1:27017,h2:27017``) make ``urlparse().port`` raise.
    if "," in hosts:
        dest_netloc = hosts
    else:
        try:
            port = parsed.port
        except ValueError:
            dest_netloc = hosts
        else:
            host = parsed.hostname or hosts
            dest_netloc = f"{host}:{port}" if port is not None else host
    return f"{parsed.scheme}://{dest_netloc}{parsed.path or ''}"


def _env_for_destination(
    server: dict, stored_env: dict, skip_keys: Iterable[str] = ()
) -> dict:
    """The ``env`` entries that say where a server connects.

    Keys in ``skip_keys``, and keys left as an exact mask (``keep``), are
    omitted so a masked credential does not look like a destination change.
    Keys edited beside the mask (``typed``) are compared by their resolved text.
    Plain credential tokens are skipped unless the value looks like an address,
    or the key names a routing slot and the value is a host token.
    """
    env = server.get("env")
    if not isinstance(env, dict):
        return {}
    stored_env = stored_env if isinstance(stored_env, dict) else {}
    skip_keys = set(skip_keys)
    result = {}
    for key, value in env.items():
        if key in skip_keys:
            continue
        stored_val = stored_env.get(key)
        edit = _mask_edit(key, value, stored_val)
        if edit == "keep":
            continue
        if edit == "typed":
            value = _typed_beside_mask(value)
            if value is None:
                continue
        if _env_entry_counts_for_destination(key, value):
            result[key] = _destination_env_value(value)
    return result


def _same_mcp_destination(posted: dict, stored: dict) -> bool:
    stored_env = stored.get("env") if isinstance(stored.get("env"), dict) else {}
    posted_env = posted.get("env") if isinstance(posted.get("env"), dict) else {}
    keep_keys = {
        key
        for key, value in posted_env.items()
        if _mask_edit(key, value, stored_env.get(key)) == "keep"
    }
    return all(
        posted.get(field) == stored.get(field) for field in _MCP_DESTINATION_FIELDS
    ) and _env_for_destination(posted, stored_env, keep_keys) == _env_for_destination(
        stored, stored_env, keep_keys
    )


def restore_masked_mcp_config(posted: Any, stored: Any) -> Any:
    """Swap masks in a posted ``mcp.json`` for the stored values.

    Raises ``UnresolvedMaskError`` naming each mask that cannot be restored,
    so the save is refused instead of persisting ``********`` as a
    credential, or sending a stored one somewhere new. That covers a mask
    with no stored value behind it (a renamed server, or a key added as the
    mask) and a server whose ``url``, ``command``, ``args`` or routing-related
    ``env`` entries changed in the same save (an address, a host token on a
    routing-named key, or any plain env value) included.

    A mask edited in the text editor is read like the Settings keys are: a
    run of asterisks left of it keeps the stored value, and text typed beside
    or into the mask replaces it (``********abc`` is saved as ``abc``), where
    a value is stored at that key for the mask to have stood for. The editor
    has no script to catch the edit as it happens, so the server does.
    """
    result = copy.deepcopy(posted)
    stored_servers = _mcp_servers(stored)
    unresolved = []
    moved = []
    fringe = []
    for name, server in _mcp_servers(result).items():
        if not isinstance(server, dict):
            continue
        stored_server = stored_servers.get(name)
        if not isinstance(stored_server, dict):
            stored_server = {}
        same_destination = _same_mcp_destination(server, stored_server)
        for field in _MCP_CREDENTIAL_FIELDS:
            values = server.get(field)
            if not isinstance(values, dict):
                continue
            stored_values = stored_server.get(field)
            for key, value in values.items():
                edit = _mask_edit(
                    key,
                    value,
                    stored_values.get(key) if isinstance(stored_values, dict) else None,
                )
                if edit is None:
                    continue
                if edit == "refuse":
                    fringe.append(f"{name}.{field}.{key}")
                    continue
                if edit == "typed":
                    resolved = _typed_beside_mask(value)
                    if resolved is None:
                        unresolved.append(f"{name}.{field}.{key}")
                    else:
                        values[key] = resolved
                    continue
                if not same_destination and stored_server:
                    unresolved.append(f"{name}.{field}.{key}")
                    if name not in moved:
                        moved.append(name)
                elif isinstance(stored_values, dict) and isinstance(
                    stored_values.get(key), str
                ):
                    values[key] = stored_values[key]
                else:
                    unresolved.append(f"{name}.{field}.{key}")
    if unresolved or fringe:
        raise UnresolvedMaskError(unresolved, moved, fringe)
    return result


_STANDARD_AUTH_SCHEME = re.compile(
    r"^(?:Bearer|Basic|Digest|Token)\s+\S", re.IGNORECASE
)
# ``Authorization: Key …``, ``SSWS …``, ``OAuth …`` (scheme word starts uppercase).
_CUSTOM_AUTH_SCHEME = re.compile(r"^[A-Z][A-Za-z0-9+.-]*\s+\S")


def _has_authorization_scheme(value: str) -> bool:
    return bool(
        _STANDARD_AUTH_SCHEME.match(value) or _CUSTOM_AUTH_SCHEME.match(value)
    )


def credential_parts(value: Any) -> list:
    """The value as text, plus the token of a ``Bearer abc`` style value. A
    custom scheme (``Key``, ``SSWS``, ``OAuth``) is split the same way. A
    passphrase such as ``correct horse`` is one value and ``horse`` stays
    readable."""
    value = str(value)
    parts = [value]
    if _has_authorization_scheme(value):
        parts.append(value.split(None, 1)[1].strip())
    return parts


def _mcp_env_entry_is_secret(key: Any, value: Any) -> bool:
    """Whether an MCP ``env`` or ``headers`` entry should be treated as secret."""
    return _is_credential(key, value) or (
        isinstance(value, str) and _has_authorization_scheme(value)
    )


def mcp_secret_values(*maps: Any) -> list:
    """Every credential value in ``env`` and ``headers`` maps, for scrubbing
    text that may echo them. An entry counts when its name or value looks like
    a credential, or when the value is an authorization such as ``Bearer abc``
    under any name, so ``production`` and ``application/json`` stay readable in
    an error."""
    return [
        part
        for values in maps
        if isinstance(values, dict)
        for key, value in values.items()
        if _mcp_env_entry_is_secret(key, value)
        for part in credential_parts(value)
    ]


_URL_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://")


def _password_in_url_authority(authority: str) -> Optional[str]:
    """Password from userinfo before the last ``@`` in a URL authority."""
    at = authority.rfind("@")
    if at < 0:
        return None
    userinfo = authority[:at]
    colon = userinfo.find(":")
    if colon < 0:
        return None
    return userinfo[colon + 1 :]


def url_passwords(*values: Any) -> list:
    """The passwords in any ``scheme://user:password@host`` URL inside the given
    strings, wherever they sit (``--dsn=postgres://u:pw@db`` included), for
    scrubbing text that may echo them. A password may contain ``@``; the split
    follows the last ``@`` before the host. The login is the only part treated
    as a secret, so the host stays readable in an error."""
    passwords = []
    for value in values:
        if not isinstance(value, str):
            continue
        for match in _URL_SCHEME.finditer(value):
            rest = value[match.end() :]
            end = len(rest)
            for index, char in enumerate(rest):
                if char in "/?#":
                    end = index
                    break
            password = _password_in_url_authority(rest[:end])
            if password:
                passwords.append(password)
    return passwords


def custom_header_secret_values(text: Any) -> list:
    """The credential values in an ``ANTHROPIC_CUSTOM_HEADERS`` setting, for
    scrubbing text that a gateway may have echoed them into. The setting holds
    one ``Name: value`` header per line, so the values of ``x-api-key`` and
    ``Authorization: Bearer ...`` (and the token after the scheme) count, and
    ``anthropic-beta: ...`` does not."""
    if not isinstance(text, str):
        return []
    headers = {}
    # Split on newlines only, as the Anthropic SDK does, so a value is the same
    # text here as the one it sends.
    for line in text.split("\n"):
        name, sep, value = line.partition(":")
        if sep and name.strip() and value.strip():
            headers[name.strip()] = value.strip()
    return mcp_secret_values(headers)


# What the OpenAI-compatible clients document as the "key" for a server that
# checks none (Ollama, LM Studio, vLLM, llama.cpp). They are not secrets, and
# redacting them would blank ordinary words wherever shell output mentions
# them. Compared lower-cased, with ``_`` read as ``-``.
PLACEHOLDER_API_KEYS = frozenset(
    {
        "dummy",
        "dummy-api-key",
        "dummy-key",
        "empty",
        "fake-key",
        "lm-studio",
        "lmstudio",
        "no-key",
        "no-key-required",
        "no-api-key",
        "none",
        "not-needed",
        "not-required",
        "null",
        "ollama",
        "placeholder",
        "sk-no-key-required",
    }
)


def is_placeholder_api_key(value: str) -> bool:
    return value.strip().lower().replace("_", "-") in PLACEHOLDER_API_KEYS


_MODEL_CONFIG_KEYS = (
    ("chat_model", "chat"),
    ("inline_completion_model", "inline-completion"),
    ("embedding_model", "embedding"),
)


def collect_stored_secrets(
    configs: Iterable[Any],
    mcp: Any,
    secret_ids_for_model: Optional[Callable[[str, dict], Iterable[str]]] = None,
) -> tuple[list[str], list[str]]:
    """Every credential value NBI keeps in its config, for output redaction.

    Returns ``(explicit, named)``. ``explicit`` values use the short floor (an
    ``api_key``, an auth-scheme token, a URL password). ``named`` values are
    collected only because the key looks like a credential name and use the
    usual length floor so ``4096`` or ``true`` do not blank shell output.

    ``configs`` are config.json layers. ``mcp`` is an mcp.json document, or a
    list of them: pass the layers separately, since merging them drops the
    environment file's servers whenever the user's file defines any.

    Stored model entries hold only property ids and values, so ids a provider
    flags ``secret`` (other than ``api_key``) need ``secret_ids_for_model``:
    ``(model_type, entry) -> ids``.
    """
    explicit: list[str] = []
    named: list[str] = []

    def absorb_explicit(value: Any) -> None:
        if not isinstance(value, str) or not value or value == SECRET_MASK:
            return
        parts = credential_parts(value)
        passwords = url_passwords(value)
        if any(is_placeholder_api_key(part) for part in (*parts, *passwords)):
            return
        explicit.extend(parts)
        explicit.extend(passwords)

    def absorb_mcp_entry(key: Any, value: Any) -> None:
        if not _mcp_env_entry_is_secret(key, value) or not isinstance(value, str):
            return
        if value == SECRET_MASK:
            return
        if _has_authorization_scheme(value):
            for part in credential_parts(value)[1:]:
                if part and not is_placeholder_api_key(part):
                    explicit.append(part)
        for password in url_passwords(value):
            if password and not is_placeholder_api_key(password):
                explicit.append(password)
        if _URL_WITH_PASSWORD.match(value) and not is_placeholder_api_key(value):
            explicit.append(value)
        if (
            _is_secret_name(key)
            and not _has_authorization_scheme(value)
            and not url_passwords(value)
            and not is_placeholder_api_key(value)
        ):
            named.append(value)

    for config in configs:
        if not isinstance(config, dict):
            continue
        for key in ("claude_settings", "acp_settings"):
            settings = config.get(key)
            if isinstance(settings, dict):
                absorb_explicit(settings.get("api_key"))
        for config_key, model_type in _MODEL_CONFIG_KEYS:
            model = config.get(config_key)
            if not isinstance(model, dict):
                continue
            secret_ids = (
                secret_ids_for_model(model_type, model)
                if secret_ids_for_model is not None
                else ()
            )
            properties = model.get("properties")
            for prop in properties if isinstance(properties, list) else []:
                if isinstance(prop, dict) and _is_secret_property(prop, secret_ids):
                    absorb_explicit(prop.get("value"))
    documents = mcp if isinstance(mcp, (list, tuple)) else [mcp]
    for document in documents:
        for server in _mcp_servers(document).values():
            if not isinstance(server, dict):
                continue
            for field in _MCP_CREDENTIAL_FIELDS:
                values = server.get(field)
                if isinstance(values, dict):
                    for key, value in values.items():
                        absorb_mcp_entry(key, value)
            url_password_sources = [
                value
                for value in (
                    server.get("url"),
                    server.get("command"),
                    *((server.get("args") or []) if isinstance(server.get("args"), list) else []),
                )
                if isinstance(value, str)
            ]
            for password in url_passwords(*url_password_sources):
                if password and not is_placeholder_api_key(password):
                    explicit.append(password)
    return explicit, named
