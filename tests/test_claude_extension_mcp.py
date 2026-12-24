"""Extension MCP provision, dispatch and Claude startup integration."""

import asyncio
from contextlib import asynccontextmanager
from queue import Queue
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import anyio
from claude_agent_sdk import create_sdk_mcp_server
from mcp import ClientSession
from mcp.shared.memory import create_client_server_memory_streams

from notebook_intelligence import claude
from notebook_intelligence.api import CancelToken, ChatRequest, ClaudeToolType, SignalImpl, Toolset
from notebook_intelligence.claude_extension_mcp import ExtensionToolTurn, build_extension_mcp_tools
from notebook_intelligence.config import NBIConfig
from notebook_intelligence.extension import (
    FEATURE_POLICY_SPEC, NotebookIntelligence, _build_feature_policies_response,
    _resolve_claude_extension_tools_policy,
)

POLICY = "claude_jupyter_extension_tools"
ENV = "NBI_CLAUDE_JUPYTER_EXTENSION_TOOLS_POLICY"


def make_host(policy="force-on"):
    config = NBIConfig.__new__(NBIConfig)
    config.options = {}
    config.env_config = {}
    config.user_config = {"claude_settings": {"tools": []}}
    config._feature_policies = {POLICY: policy} if policy is not None else {}
    config._string_overrides = {}
    registry = {}
    return SimpleNamespace(
        nbi_config=config,
        websocket_connector=None,
        get_extension_toolsets=lambda: registry,
        get_skill_manager=lambda: None,
    )


def register(host, extension="extension_a", toolset_id="example_tools", name="list_items"):
    tool = SimpleNamespace(
        name=name, description="List items",
        schema={"function": {"parameters": {
            "type": "object", "properties": {"limit": {"type": "integer"}},
            "required": ["limit"], "additionalProperties": False,
        }}},
        handle_tool_call=AsyncMock(return_value='{"items": ["example"]}'),
    )
    toolset = Toolset(toolset_id, "Example tools", "Example extension tools", None, [tool], "Use list_items to inspect items.")
    host.get_extension_toolsets().setdefault(extension, []).append(toolset)
    return toolset, tool


@pytest.mark.parametrize("policy,enabled", [(None, False), ("force-off", False), ("force-on", True), ("user-choice", False)])
def test_provision_policy_has_no_user_preference(policy, enabled):
    host = make_host(policy)
    host.nbi_config.user_config[POLICY] = True
    assert host.nbi_config.claude_extension_tools_enabled is enabled
    register(host)
    tools, instructions = build_extension_mcp_tools(host, lambda: None)
    assert bool(tools) is enabled
    assert bool(instructions) is enabled


def test_policy_environment_wiring_and_invalid_values(monkeypatch):
    assert (POLICY, ENV, POLICY + "_policy") in FEATURE_POLICY_SPEC
    trait = NotebookIntelligence.class_traits()[POLICY + "_policy"]
    assert trait.default_value == "off"
    assert set(trait.values) == {"on", "off", "force-on", "force-off", "user-choice"}
    for value, expected in (
        ("on", "force-on"), ("off", "force-off"),
        ("force-on", "force-on"), ("force-off", "force-off"),
        ("ON", "force-on"), ("OFF", "force-off"),
        ("  FoRcE-On  ", "force-on"), ("  FORCE-OFF  ", "force-off"),
    ):
        monkeypatch.setenv(ENV, value)
        assert _resolve_claude_extension_tools_policy(ENV, "off") == expected
    for value in ("true", "typo"):
        monkeypatch.setenv(ENV, value)
        with pytest.raises(ValueError, match=ENV):
            _resolve_claude_extension_tools_policy(ENV, "off")
    monkeypatch.delenv(ENV)
    assert _resolve_claude_extension_tools_policy(ENV, trait.default_value) == "force-off"
    assert _resolve_claude_extension_tools_policy(ENV, "on") == "force-on"
    assert _resolve_claude_extension_tools_policy(ENV, "  FORCE-ON  ") == "force-on"
    assert _resolve_claude_extension_tools_policy(ENV, "FORCE-OFF") == "force-off"
    monkeypatch.setenv(ENV, "  off  ")
    assert _resolve_claude_extension_tools_policy(ENV, "on") == "force-off"


@pytest.mark.parametrize("value", ["on", "off", "force-on", "force-off", "ON", "OFF", "FORCE-ON", "Force-Off", "user-choice", "USER-CHOICE", "User-Choice"])
def test_policy_trait_accepts_case_insensitive_aliases(value):
    extension = NotebookIntelligence()
    extension.claude_jupyter_extension_tools_policy = value
    assert extension.claude_jupyter_extension_tools_policy == value.lower()


@pytest.mark.parametrize("value", ["true", "typo"])
def test_policy_trait_rejects_invalid_values(value):
    from traitlets import TraitError

    extension = NotebookIntelligence()
    with pytest.raises(TraitError):
        extension.claude_jupyter_extension_tools_policy = value


@pytest.mark.parametrize("source,value", [
    ("environment", "user-choice"), ("environment", "USER-CHOICE"),
    ("environment", "  UsEr-ChOiCe  "),
    ("traitlet", "user-choice"), ("traitlet", "USER-CHOICE"),
    ("traitlet", "UsEr-ChOiCe"),
])
def test_user_choice_warns_and_keeps_extension_tools_disabled(source, value, monkeypatch, caplog):
    trait_value = "on"
    if source == "environment":
        monkeypatch.setenv(ENV, value)
    else:
        monkeypatch.delenv(ENV, raising=False)
        extension = NotebookIntelligence()
        extension.claude_jupyter_extension_tools_policy = value
        trait_value = extension.claude_jupyter_extension_tools_policy

    policy = _resolve_claude_extension_tools_policy(ENV, trait_value)

    assert policy == "force-off"
    assert f"{ENV}=user-choice is treated as off" in caplog.text
    host = make_host(policy)
    host.nbi_config.user_config[POLICY] = True
    register(host)
    assert host.nbi_config.claude_extension_tools_enabled is False
    assert build_extension_mcp_tools(host, lambda: None) == ([], "")
    assert _build_feature_policies_response({POLICY: policy}, host.nbi_config)[POLICY] == {
        "enabled": False, "locked": True,
    }


def test_environment_override_of_user_choice_does_not_warn(monkeypatch, caplog):
    monkeypatch.setenv(ENV, "force-on")

    assert _resolve_claude_extension_tools_policy(ENV, "user-choice") == "force-on"
    assert "user-choice is treated as off" not in caplog.text


def test_capabilities_reports_locked_provision_gate():
    host = make_host()
    assert _build_feature_policies_response({}, host.nbi_config)[POLICY] == {
        "enabled": False, "locked": True,
    }
    assert _build_feature_policies_response({POLICY: "force-on"}, host.nbi_config)[POLICY] == {
        "enabled": True, "locked": True,
    }


def test_schema_copy_stable_names_and_instructions():
    host = make_host()
    _, original = register(host)
    register(host, extension="extension_b")
    tools, instructions = build_extension_mcp_tools(host, lambda: None)
    again, _ = build_extension_mcp_tools(host, lambda: None)
    assert tools[0].name != tools[1].name
    assert [tool.name for tool in tools] == [tool.name for tool in again]
    assert all(len(tool.name) <= 64 for tool in tools)
    assert tools[0].input_schema == original.schema["function"]["parameters"]
    tools[0].input_schema["properties"]["limit"]["type"] = "string"
    assert original.schema["function"]["parameters"]["properties"]["limit"]["type"] == "integer"
    assert "Use list_items to inspect items." in instructions
    assert f"mcp__nbi_extensions__{tools[0].name}" in instructions


@pytest.mark.parametrize("name", ["example_project_context", "a_very_long_extension_tool_name_to_check_limits", "도구 이름" * 30])
def test_qualified_tool_names_fit_claude_limit(name):
    host = make_host()
    register(host, name=name)
    tools, _ = build_extension_mcp_tools(host, lambda: None)
    assert len(f"mcp__nbi_extensions__{tools[0].name}") <= 64


@pytest.mark.parametrize("invalid", ["schema_missing", "schema_invalid", "non_object", "empty_name", "bad_description", "duplicate"])
def test_bad_extension_tool_does_not_prevent_valid_tools_loading(invalid, caplog):
    host = make_host()
    _, bad = register(host)
    if invalid == "schema_missing":
        bad.schema = {}
    elif invalid == "schema_invalid":
        bad.schema["function"]["parameters"]["properties"]["limit"]["type"] = "invalid"
    elif invalid == "non_object":
        bad.schema["function"]["parameters"] = {"type": "string"}
    elif invalid == "empty_name":
        bad.name = ""
    elif invalid == "bad_description":
        bad.description = None
    else:
        register(host)
    register(host, extension="extension_b", name="valid_tool")
    tools, instructions = build_extension_mcp_tools(host, lambda: None)
    assert any(tool.name.startswith("valid_tool_") for tool in tools)
    assert len(tools) == (2 if invalid == "duplicate" else 1)
    assert "Skipping invalid Claude extension tool" in caplog.text


@pytest.mark.parametrize("keyword", ["anyOf", "oneOf", "allOf"])
@pytest.mark.parametrize("explicit_type", [False, True])
def test_top_level_composition_skips_only_unsupported_tool(keyword, explicit_type, caplog):
    host = make_host()
    _, bad = register(host, name="unsupported_tool")
    parameters = {keyword: [{"required": ["limit"]}]}
    if explicit_type:
        parameters["type"] = "object"
    bad.schema["function"]["parameters"] = parameters
    register(host, extension="extension_c", name="valid_tool")

    tools, instructions = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].name.startswith("valid_tool_")
    assert "unsupported_tool" not in instructions
    assert "valid_tool" in instructions
    assert f"Unsupported top-level schema keywords: {keyword}" in caplog.text
    assert bad.schema["function"]["parameters"] == parameters


@pytest.mark.parametrize("keyword", ["anyOf", "oneOf", "allOf"])
def test_nested_composition_is_preserved(keyword):
    host = make_host()
    _, original = register(host)
    parameters = original.schema["function"]["parameters"]
    parameters["properties"]["limit"] = {keyword: [{"type": "integer"}, {"type": "number"}]}

    tools, _ = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].input_schema == parameters


@pytest.mark.parametrize("name", ["table name", "$filter", "@timestamp", "", "a" * 65, "도구", "name\n", "a/b"])
def test_invalid_parameter_name_skips_only_its_tool(name, caplog):
    host = make_host()
    _, original = register(host, name="invalid_parameters")
    parameters = {"type": "object", "properties": {name: {"type": "string"}}}
    original.schema["function"]["parameters"] = parameters
    register(host, extension="extension_b", name="valid_tool")

    tools, instructions = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].name.startswith("valid_tool_")
    assert "invalid_parameters" not in instructions
    assert "Unsupported tool parameter name:" in caplog.text
    assert repr(name) in caplog.text
    assert "extension_a/example_tools/invalid_parameters" in caplog.text
    assert original.schema["function"]["parameters"] == parameters


@pytest.mark.parametrize("name", ["a", "a" * 64, "a.b-c_d", "0", "_", "-"])
def test_supported_parameter_names_are_preserved(name):
    host = make_host()
    _, original = register(host)
    parameters = {"type": "object", "properties": {name: {"type": "string"}}}
    original.schema["function"]["parameters"] = parameters

    tools, _ = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].input_schema == parameters


@pytest.mark.parametrize("location", [
    "properties", "items", "prefixItems", "contains", "additionalProperties",
    "unevaluatedProperties", "unevaluatedItems", "propertyNames", "not",
    "if", "then", "else", "contentSchema", "anyOf", "oneOf", "allOf",
    "$defs", "definitions", "patternProperties", "dependentSchemas",
])
def test_invalid_nested_parameter_names_are_skipped(location, caplog):
    host = make_host()
    _, original = register(host, name="invalid_parameters")
    leaf = {"type": "object", "properties": {"bad key": {"type": "string"}}}
    if location in ("prefixItems", "anyOf", "oneOf", "allOf"):
        nested = {location: [leaf]}
    elif location in ("properties", "$defs", "definitions", "patternProperties", "dependentSchemas"):
        nested = {location: {"child": leaf}}
    else:
        nested = {location: leaf}
    parameters = {"type": "object", "properties": {"payload": nested}}
    original.schema["function"]["parameters"] = parameters
    register(host, extension="extension_b", name="valid_tool")

    tools, instructions = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].name.startswith("valid_tool_")
    assert "invalid_parameters" not in instructions
    assert "Unsupported tool parameter name: 'bad key'" in caplog.text
    assert original.schema["function"]["parameters"] == parameters


@pytest.mark.parametrize("keyword", ["default", "examples", "enum", "const"])
def test_parameter_name_validation_does_not_inspect_data(keyword):
    host = make_host()
    _, original = register(host)
    data = {"properties": {"bad key": "example value"}}
    parameters = {"type": "object", "properties": {"payload": {"type": "object"}},
                  keyword: [data] if keyword in ("examples", "enum") else data}
    original.schema["function"]["parameters"] = parameters

    tools, _ = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].input_schema == parameters


@pytest.mark.parametrize("keyword", ["$defs", "definitions", "patternProperties", "dependentSchemas"])
def test_schema_map_names_are_not_parameter_names(keyword):
    host = make_host()
    _, original = register(host)
    parameters = {"type": "object", "properties": {},
                  keyword: {"bad key": {"type": "object", "properties": {"valid": {"type": "string"}}}}}
    original.schema["function"]["parameters"] = parameters

    tools, _ = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].input_schema == parameters


def test_schema_keyword_parameter_names_and_boolean_schemas_are_preserved():
    host = make_host()
    _, original = register(host)
    parameters = {"type": "object", "properties": {
        "properties": {"type": "object", "properties": {"items": True}},
        "default": {"type": "string"}, "enum": {"type": "string"},
    }, "additionalProperties": False}
    original.schema["function"]["parameters"] = parameters

    tools, _ = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].input_schema == parameters


@pytest.mark.parametrize("failure", ["tools_property", "tools_none", "tools_iteration", "id", "instructions"])
def test_broken_toolset_does_not_prevent_valid_tools_loading(failure, caplog):
    host = make_host()

    def fail():
        raise RuntimeError("broken toolset")

    def broken_iterator():
        yield SimpleNamespace()
        fail()

    class BrokenToolset:
        @property
        def id(self):
            return fail() if failure == "id" else "broken"

        @property
        def tools(self):
            if failure == "tools_property":
                return fail()
            if failure in ("id", "instructions"):
                return []
            return None if failure == "tools_none" else broken_iterator()

        @property
        def instructions(self):
            return fail() if failure == "instructions" else "Broken instructions"

    # Put both toolsets in the same extension to check iteration continues.
    host.get_extension_toolsets()["extension_c"] = [BrokenToolset()]
    register(host, extension="extension_c", name="valid_tool")

    tools, instructions = build_extension_mcp_tools(host, lambda: None)

    assert len(tools) == 1
    assert tools[0].name.startswith("valid_tool_")
    assert "valid_tool" in instructions
    assert "Broken instructions" not in instructions
    assert "Skipping invalid Claude extension toolset in extension_c" in caplog.text


def test_dispatch_uses_real_turn_and_shared_context():
    host = make_host()
    _, original = register(host)
    request = ChatRequest(host=host, cancel_token=CancelToken())
    response = object()
    turn = ExtensionToolTurn(request, response)
    tools, _ = build_extension_mcp_tools(host, lambda: turn)
    args = {"limit": 3}
    result = asyncio.run(tools[0].handler(args))
    original.handle_tool_call.assert_awaited_once_with(request, response, turn.tool_context, args)
    assert result == {"content": [{"type": "text", "text": '{"items": ["example"]}'}], "is_error": False}


@pytest.mark.parametrize("reason", ["no_turn", "cancelled", "disabled", "unregistered_tool", "unregistered_toolset", "other_host"])
def test_dispatch_rechecks_current_state(reason):
    host = make_host()
    toolset, original = register(host)
    request = ChatRequest(host=host, cancel_token=CancelToken())
    turn = ExtensionToolTurn(request, object())
    tools, _ = build_extension_mcp_tools(host, lambda: turn)
    if reason == "no_turn":
        turn = None
    elif reason == "cancelled":
        request.cancel_token._cancellation_requested = True
    elif reason == "disabled":
        host.nbi_config._feature_policies[POLICY] = "force-off"
    elif reason == "unregistered_tool":
        toolset.tools.clear()
    elif reason == "unregistered_toolset":
        host.get_extension_toolsets().clear()
    else:
        request.host = make_host()
    assert asyncio.run(tools[0].handler({"limit": 1}))["is_error"] is True
    original.handle_tool_call.assert_not_awaited()


def test_handler_failure_becomes_tool_error():
    host = make_host()
    _, original = register(host)
    original.handle_tool_call.side_effect = RuntimeError("private connection details")
    turn = ExtensionToolTurn(ChatRequest(host=host), object())
    tools, _ = build_extension_mcp_tools(host, lambda: turn)
    result = asyncio.run(tools[0].handler({}))
    assert result["is_error"] is True
    assert "private connection details" not in result["content"][0]["text"]


def test_real_sdk_mcp_server_lists_validates_and_dispatches_tools():
    host = make_host()
    _, original = register(host)
    turn = ExtensionToolTurn(ChatRequest(host=host), object())
    tools, _ = build_extension_mcp_tools(host, lambda: turn)
    server = create_sdk_mcp_server("nbi_extensions", tools=tools)["instance"]

    async def exercise():
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            async with anyio.create_task_group() as group:
                group.start_soon(server.run, *server_streams, server.create_initialization_options())
                async with ClientSession(*client_streams) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    assert [tool.name for tool in listed.tools] == [tools[0].name]
                    assert listed.tools[0].inputSchema == tools[0].input_schema
                    invalid = await session.call_tool(tools[0].name, {"limit": "invalid"})
                    assert invalid.isError is True
                    original.handle_tool_call.assert_not_awaited()
                    result = await session.call_tool(tools[0].name, {"limit": 2})
                    assert result.isError is False
                    assert result.content[0].text == '{"items": ["example"]}'
                    host.nbi_config._feature_policies[POLICY] = "force-off"
                    denied = await session.call_tool(tools[0].name, {"limit": 2})
                    assert "disabled" in denied.content[0].text
                    assert original.handle_tool_call.await_count == 1
                group.cancel_scope.cancel()

    asyncio.run(exercise())


@pytest.mark.parametrize("parameters", [{}, {"type": "object"}, {"properties": {"limit": {"type": "integer"}}, "required": ["limit"], "additionalProperties": False}])
def test_sdk_wire_schema_preserves_schemas_with_omitted_keys(parameters):
    host = make_host()
    _, original = register(host)
    original.schema["function"]["parameters"] = parameters
    tools, _ = build_extension_mcp_tools(host, lambda: None)
    server = create_sdk_mcp_server("nbi_extensions", tools=tools)["instance"]

    async def list_schema():
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            async with anyio.create_task_group() as group:
                group.start_soon(server.run, *server_streams, server.create_initialization_options())
                async with ClientSession(*client_streams) as session:
                    await session.initialize()
                    schema = (await session.list_tools()).tools[0].inputSchema
                group.cancel_scope.cancel()
        return schema

    expected = {"type": "object", "properties": {}, **parameters}
    assert asyncio.run(list_schema()) == expected
    assert original.schema["function"]["parameters"] == parameters


@pytest.mark.parametrize("ui_enabled", [False, True])
def test_client_options_provide_extension_server_without_autoapproval(monkeypatch, ui_enabled):
    host = make_host()
    register(host)
    if ui_enabled:
        host.nbi_config.user_config["claude_settings"]["tools"] = [ClaudeToolType.JupyterUITools]
    monkeypatch.setattr(claude, "get_jupyter_root_dir", lambda: "/tmp")
    monkeypatch.setattr(claude, "resolve_claude_cli_path", lambda: None)
    participant = claude.ClaudeCodeChatParticipant(host, autoconnect=False)
    assert "nbi_extensions" not in participant._client_options.mcp_servers
    options = participant._client._create_client().options
    assert "nbi_extensions" in options.mcp_servers
    assert ("nbi" in options.mcp_servers) is ui_enabled
    assert all(not name.startswith("mcp__nbi_extensions__") for name in options.allowed_tools)
    assert options.can_use_tool is claude.custom_permission_handler
    assert options.permission_mode == claude.DEFAULT_PERMISSION_MODE
    assert "Use list_items to inspect items." in options.system_prompt
    host.nbi_config._feature_policies[POLICY] = "force-off"
    assert "nbi_extensions" not in participant._client._create_client().options.mcp_servers


@pytest.mark.parametrize("failure", ["builder", "registry", "server"])
@pytest.mark.parametrize("preset", [False, True])
def test_extension_setup_failure_preserves_claude_options(monkeypatch, caplog, failure, preset):
    host = make_host()
    register(host)
    host.nbi_config.user_config["claude_settings"]["tools"] = [ClaudeToolType.JupyterUITools]
    monkeypatch.setattr(claude, "get_jupyter_root_dir", lambda: "/tmp")
    monkeypatch.setattr(claude, "resolve_claude_cli_path", lambda: None)
    participant = claude.ClaudeCodeChatParticipant(host, autoconnect=False)
    client = participant._client
    base_prompt = {"type": "preset", "preset": "claude_code", "append": "Base prompt"} if preset else "Base prompt"
    client.client_options.system_prompt = base_prompt
    base_servers = dict(client.client_options.mcp_servers)

    if failure == "builder":
        monkeypatch.setattr(claude, "build_extension_mcp_tools", Mock(side_effect=RuntimeError("build failed")))
    elif failure == "registry":
        host.get_extension_toolsets = Mock(return_value=None)
    else:
        monkeypatch.setattr(claude, "create_compatible_sdk_mcp_server", Mock(side_effect=RuntimeError("server failed")))

    sdk_client = client._create_client()

    assert sdk_client.options.mcp_servers == base_servers
    assert "nbi" in sdk_client.options.mcp_servers
    assert "nbi_extensions" not in sdk_client.options.mcp_servers
    assert sdk_client.options.system_prompt == base_prompt
    assert sdk_client.options.allowed_tools == client.client_options.allowed_tools
    assert sdk_client.options.can_use_tool is claude.custom_permission_handler
    assert sdk_client.options.permission_mode == claude.DEFAULT_PERMISSION_MODE
    assert client.client_options.system_prompt == base_prompt
    assert client.client_options.mcp_servers == base_servers
    assert "connecting without nbi_extensions" in caplog.text


def test_start_snapshots_extensions_after_registration(monkeypatch):
    host = make_host()
    monkeypatch.setattr(claude, "get_jupyter_root_dir", lambda: "/tmp")
    monkeypatch.setattr(claude, "resolve_claude_cli_path", lambda: None)
    connect = Mock()
    monkeypatch.setattr(claude.ClaudeCodeClient, "connect_in_background", connect)
    participant = claude.ClaudeCodeChatParticipant(host, autoconnect=False)
    assert "nbi_extensions" not in participant._client.client_options.mcp_servers
    connect.assert_not_called()
    register(host)
    participant.start()
    connect.assert_called_once()
    assert "nbi_extensions" in participant._client._create_client().options.mcp_servers


def test_old_sdk_mcp_callback_cannot_execute_in_reconnected_turn(monkeypatch):
    host = make_host()
    _, original = register(host)
    captured = []
    original_factory = claude.create_compatible_sdk_mcp_server

    def capture_server(name, version, tools):
        if name == "nbi_extensions":
            captured.append(tools)
        return original_factory(name=name, version=version, tools=tools)

    monkeypatch.setattr(claude, "create_compatible_sdk_mcp_server", capture_server)
    monkeypatch.setattr(claude, "get_jupyter_root_dir", lambda: "/tmp")
    monkeypatch.setattr(claude, "resolve_claude_cli_path", lambda: None)
    participant = claude.ClaudeCodeChatParticipant(host, autoconnect=False)
    client = participant._client
    assert captured == []
    first_sdk = client._create_client()
    assert len(captured) == 1
    old_tool = captured[-1][0]
    second_sdk = client._create_client()
    assert len(captured) == 2
    new_tool = captured[-1][0]
    turn = ExtensionToolTurn(ChatRequest(host=host), object(), sdk_client=second_sdk)
    client.active_extension_turn = turn

    assert asyncio.run(old_tool.handler({"limit": 1}))["is_error"] is True
    original.handle_tool_call.assert_not_awaited()
    assert asyncio.run(new_tool.handler({"limit": 1}))["is_error"] is False
    original.handle_tool_call.assert_awaited_once()
    assert first_sdk.options.mcp_servers["nbi_extensions"] is not second_sdk.options.mcp_servers["nbi_extensions"]


@pytest.mark.parametrize("preset", [False, True])
def test_sdk_prompt_and_tools_use_one_snapshot_without_accumulating(monkeypatch, preset):
    host = make_host()
    monkeypatch.setattr(claude, "get_jupyter_root_dir", lambda: "/tmp")
    monkeypatch.setattr(claude, "resolve_claude_cli_path", lambda: None)
    participant = claude.ClaudeCodeChatParticipant(host, autoconnect=False)
    client = participant._client
    base_prompt = {"type": "preset", "preset": "claude_code", "append": "Base prompt"} if preset else "Base prompt"
    client.client_options.system_prompt = base_prompt
    register(host)
    first = client._create_client()
    prompt = first.options.system_prompt["append"] if preset else first.options.system_prompt
    assert prompt.count("NBI extension extension_a, toolset example_tools:") == 1
    assert "list_items:" in prompt
    host.get_extension_toolsets().clear()
    register(host, extension="extension_c", name="find_documents")
    second = client._create_client()
    prompt = second.options.system_prompt["append"] if preset else second.options.system_prompt
    assert "list_items:" not in prompt
    assert prompt.count("NBI extension extension_c, toolset example_tools:") == 1
    assert "find_documents:" in prompt
    host.get_extension_toolsets().clear()
    third = client._create_client()
    assert "nbi_extensions" not in third.options.mcp_servers
    assert third.options.system_prompt == base_prompt
    assert client.client_options.system_prompt == base_prompt


def test_no_registered_tools_means_no_extension_server(monkeypatch):
    host = make_host()
    monkeypatch.setattr(claude, "get_jupyter_root_dir", lambda: "/tmp")
    monkeypatch.setattr(claude, "resolve_claude_cli_path", lambda: None)
    participant = claude.ClaudeCodeChatParticipant(host, autoconnect=False)
    assert "nbi_extensions" not in participant._client_options.mcp_servers
    sdk_client = participant._client._create_client()
    assert "nbi_extensions" not in sdk_client.options.mcp_servers


def test_manager_initializes_extensions_before_claude_start(monkeypatch):
    from notebook_intelligence import ai_service_manager as manager_module
    events = []
    participant = Mock()
    participant.start.side_effect = lambda: events.append("start")
    factory = Mock(return_value=participant)
    monkeypatch.setattr(manager_module, "ClaudeCodeChatParticipant", factory)
    monkeypatch.setattr(manager_module, "MCPManager", lambda *a, **kw: SimpleNamespace(get_mcp_participants=lambda: []))
    manager = manager_module.AIServiceManager.__new__(manager_module.AIServiceManager)
    manager._nbi_config = SimpleNamespace(mcp={})
    manager._options = {}
    manager._openai_compatible_llm_provider = object()
    manager._litellm_compatible_llm_provider = object()
    manager._ollama_llm_provider = object()
    manager.register_llm_provider = Mock()
    manager.update_models_from_config = Mock()
    manager.initialize_extensions = lambda: events.append("register")
    manager.initialize()
    assert events == ["register", "start"]
    factory.assert_called_once_with(manager, autoconnect=False)


@pytest.mark.parametrize("fail,superseded", [(False, False), (True, False), (False, True)])
def test_worker_sets_and_clears_client_turn_even_on_error(fail, superseded):
    host = make_host()
    client = claude.ClaudeCodeClient(host, None, autoconnect=False)
    request = ChatRequest(host=host, cancel_token=CancelToken(), chat_history=[{"role": "user", "content": "hello"}])
    response = Mock()
    observed = []
    replacement_turn = ExtensionToolTurn(ChatRequest(host=host), object())
    sdk = Mock()
    sdk.set_permission_mode = AsyncMock()

    async def query(text):
        observed.append(client.active_extension_turn)
        if superseded:
            # A reconnect can start a new worker before the old one exits.
            client.active_extension_turn = replacement_turn
        if fail:
            raise RuntimeError("failed query")

    async def receive():
        if False:
            yield None

    sdk.query = query
    sdk.receive_response = receive

    @asynccontextmanager
    async def context():
        yield sdk

    async def get_client():
        return context()

    client._get_client = get_client
    client._client_queue = Queue()
    client._client_thread_signal = SignalImpl()
    client._client_queue.put({"id": "query", "type": claude.ClaudeAgentEventType.Query, "args": {"request": request, "response": response}})
    client._client_queue.put({"id": "stop", "type": claude.ClaudeAgentEventType.StopClient})
    asyncio.run(client._client_thread_func())
    assert len(observed) == 1
    assert observed[0].request is request
    assert observed[0].response is response
    assert observed[0].sdk_client is sdk
    assert client.active_extension_turn is (replacement_turn if superseded else None)
    assert claude.get_current_request() is None
    assert claude.get_current_response() is None
