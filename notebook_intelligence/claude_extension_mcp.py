"""Expose registered NBI extension toolsets through Claude's SDK MCP server."""

from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import json
import logging
import re
from typing import Callable, Optional

from claude_agent_sdk import SdkMcpTool
from jsonschema import Draft202012Validator

from notebook_intelligence.api import ChatRequest, ChatResponse, Host, Tool, Toolset

log = logging.getLogger(__name__)
EXTENSION_MCP_SERVER_NAME = "nbi_extensions"
_MCP_TOOL_PREFIX = f"mcp__{EXTENSION_MCP_SERVER_NAME}__"
_TOOL_NAME_LIMIT = 64
_IDENTITY_DIGEST_LENGTH = 20
_PROPERTY_NAME_PATTERN = re.compile(r"[a-zA-Z0-9_.-]{1,64}")


@dataclass
class ExtensionToolTurn:
    request: ChatRequest
    response: ChatResponse
    tool_context: dict = field(default_factory=dict)
    sdk_client: object = None


def _tool_alias(extension_id: str, toolset_id: str, name: str) -> str:
    identity = json.dumps([extension_id, toolset_id, name], ensure_ascii=False)
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:_IDENTITY_DIGEST_LENGTH]
    prefix_limit = _TOOL_NAME_LIMIT - len(_MCP_TOOL_PREFIX) - _IDENTITY_DIGEST_LENGTH - 1
    prefix = re.sub(r"[^A-Za-z0-9_-]", "_", name)[:prefix_limit] or "tool"
    return f"{prefix}_{digest}"


def _validate_property_names(parameters: dict) -> None:
    """Check parameter names only at JSON Schema locations."""
    pending = [parameters]
    while pending:
        schema = pending.pop()
        if not isinstance(schema, dict):
            continue
        properties = schema.get("properties")
        if isinstance(properties, dict):
            for name in properties:
                if not isinstance(name, str) or not _PROPERTY_NAME_PATTERN.fullmatch(name):
                    raise ValueError(f"Unsupported tool parameter name: {name!r}")
            pending.extend(properties.values())
        for keyword in ("$defs", "definitions", "patternProperties", "dependentSchemas"):
            value = schema.get(keyword)
            if isinstance(value, dict):
                pending.extend(value.values())
        for keyword in (
            "items", "prefixItems", "contains", "additionalProperties",
            "unevaluatedProperties", "unevaluatedItems", "propertyNames",
            "anyOf", "oneOf", "allOf", "not", "if", "then", "else", "contentSchema",
        ):
            value = schema.get(keyword)
            pending.extend(value if isinstance(value, list) else [value])


def _text_result(text: str, *, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "is_error": is_error}


def _tool_handler(
    host: Host,
    get_turn: Callable[[], Optional[ExtensionToolTurn]],
    extension_id: str,
    toolset: Toolset,
    tool: Tool,
):
    async def handle(arguments: dict) -> dict:
        if host.nbi_config.claude_extension_tools_enabled is not True:
            return _text_result("NBI extension tools are disabled.", is_error=True)
        turn = get_turn()
        if turn is None:
            return _text_result("No active NBI chat turn.", is_error=True)
        request = turn.request
        if request.host is not host:
            return _text_result("The chat turn belongs to another NBI host.", is_error=True)
        if request.cancel_token is not None and request.cancel_token.is_cancel_requested:
            return _text_result("The chat turn was cancelled.", is_error=True)
        registered = host.get_extension_toolsets().get(extension_id, [])
        if not any(candidate is toolset for candidate in registered) or not any(
            candidate is tool for candidate in toolset.tools
        ):
            return _text_result("The extension tool is no longer registered.", is_error=True)
        try:
            result = await tool.handle_tool_call(
                request, turn.response, turn.tool_context, arguments
            )
            return _text_result(str(result))
        except Exception:
            log.exception("NBI extension tool failed: %s/%s/%s", extension_id, toolset.id, tool.name)
            return _text_result("The NBI extension tool failed. See the server log for details.", is_error=True)

    return handle


def build_extension_mcp_tools(
    host: Host, get_turn: Callable[[], Optional[ExtensionToolTurn]]
) -> tuple[list[SdkMcpTool], str]:
    """Snapshot registered tools; recheck policy and registration on every call.

    This adapter only provides tools. Claude's existing permission callback
    remains responsible for approval; none of these names are auto-allowed.
    """
    if host.nbi_config.claude_extension_tools_enabled is not True:
        return [], ""
    tools = []
    instructions = []
    aliases = set()
    for extension_id, toolsets in host.get_extension_toolsets().items():
        for toolset in toolsets:
            try:
                toolset_id = toolset.id
                if not isinstance(toolset_id, str):
                    raise ValueError("Toolset id must be a string")
                toolset_tools = list(toolset.tools)
                toolset_instructions = toolset.instructions
            except Exception:
                log.warning("Skipping invalid Claude extension toolset in %s", extension_id, exc_info=True)
                continue
            names = []
            for tool in toolset_tools:
                original_name = None
                try:
                    original_name = tool.name
                    if not isinstance(original_name, str) or not original_name:
                        raise ValueError("Tool name must be a non-empty string")
                    alias = _tool_alias(extension_id, toolset_id, original_name)
                    if alias in aliases:
                        raise ValueError("Duplicate extension tool identity")
                    parameters = deepcopy(tool.schema["function"]["parameters"])
                    if not isinstance(parameters, dict) or parameters.get("type", "object") != "object":
                        raise ValueError("Tool parameters must be an object JSON schema")
                    unsupported = {"anyOf", "oneOf", "allOf"} & parameters.keys()
                    if unsupported:
                        raise ValueError(
                            f"Unsupported top-level schema keywords: {', '.join(sorted(unsupported))}"
                        )
                    # The SDK recognizes a JSON schema only when both keys
                    # are present; otherwise it treats the dict as shorthand.
                    parameters.setdefault("type", "object")
                    parameters.setdefault("properties", {})
                    Draft202012Validator.check_schema(parameters)
                    _validate_property_names(parameters)
                    description = tool.description
                    if not isinstance(description, str):
                        raise ValueError("Tool description must be a string")
                    sdk_tool = SdkMcpTool(
                        name=alias,
                        description=description,
                        input_schema=parameters,
                        handler=_tool_handler(host, get_turn, extension_id, toolset, tool),
                    )
                except Exception:
                    log.warning("Skipping invalid Claude extension tool in %s/%s/%s", extension_id, toolset_id, original_name, exc_info=True)
                    continue
                aliases.add(alias)
                tools.append(sdk_tool)
                names.append(f"{original_name}: {_MCP_TOOL_PREFIX}{alias}")
            if names:
                instructions.append("\n".join([
                    f"NBI extension {extension_id}, toolset {toolset_id}:",
                    toolset_instructions if isinstance(toolset_instructions, str) else "",
                    "Tool name mapping:",
                    *names,
                ]))
    return tools, "\n\n".join(instructions)
