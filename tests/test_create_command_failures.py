"""Issue #563: create commands report a failed creation instead of crashing."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
from notebook_intelligence.api import CancelToken, ChatMode, ChatRequest
from notebook_intelligence.util import markdown_code_span
from notebook_intelligence.base_chat_participant import (
    BaseChatParticipant,
    CreateNewNotebookTool,
)

FAILURES = ["void", "Error executing command: kernel 'nope' not found", None, {}]


def _response(ui_result):
    response = Mock()
    response.run_ui_command = AsyncMock(return_value=ui_result)
    response.stream = Mock()
    response.finish = Mock()
    return response


def _request(command):
    chat_model = Mock()
    chat_model.completions = Mock(
        return_value={"choices": [{"message": {"content": "print(1)"}}]}
    )
    host = Mock()
    host.chat_model = chat_model
    return ChatRequest(
        host=host,
        chat_mode=ChatMode("ask", "Ask"),
        command=command,
        prompt="make something",
        chat_history=[{"role": "user", "content": "make something"}],
        cancel_token=Mock(spec=CancelToken),
    )


def _streamed_text(response):
    return " ".join(
        call.args[0].content for call in response.stream.call_args_list
    )


def _assert_tool_failure(text, prefix, ui_result):
    if isinstance(ui_result, str) and ui_result.startswith("Error"):
        assert text == f"{prefix}: {ui_result}"
    else:
        # No meaningless "void" or "{}" suffix.
        assert text == f"{prefix}."


@pytest.mark.parametrize("ui_result", FAILURES)
def test_create_new_notebook_tool_reports_failure(ui_result):
    response = _response(ui_result)
    text = asyncio.run(
        CreateNewNotebookTool().handle_tool_call(
            _request(""),
            response,
            {},
            {"cell_sources": [{"cell_type": "code", "source": "x = 1"}]},
        )
    )
    _assert_tool_failure(text, "Error: could not create the notebook", ui_result)
    # No cells were added to some other notebook.
    assert response.run_ui_command.await_count == 1


def test_create_new_notebook_tool_reports_path():
    response = _response({"path": "Untitled1.ipynb"})
    text = asyncio.run(
        CreateNewNotebookTool().handle_tool_call(_request(""), response, {}, {})
    )
    assert text == "Notebook created successfully at Untitled1.ipynb"


@pytest.mark.parametrize("ui_result", FAILURES)
def test_create_new_python_file_tool_reports_failure(ui_result):
    response = _response(ui_result)
    text = asyncio.run(
        toolsets.create_new_python_file._tool_function(code="x = 1", response=response)
    )
    _assert_tool_failure(text, "Error: could not create the file", ui_result)


def test_create_new_python_file_tool_reports_path():
    response = _response({"path": "untitled.py"})
    text = asyncio.run(
        toolsets.create_new_python_file._tool_function(code="x = 1", response=response)
    )
    assert text == "Created new Python file at untitled.py"


@pytest.mark.parametrize(
    "command,expected",
    [("newNotebook", "Could not create the notebook"), ("newPythonFile", "Could not create the file")],
)
@pytest.mark.parametrize("ui_result", FAILURES)
def test_chat_commands_report_failure(command, expected, ui_result):
    participant = BaseChatParticipant()
    participant.generate_code_cell = AsyncMock(return_value="x = 1")
    participant.generate_markdown_for_code = AsyncMock(return_value="# x")
    request = _request(command)
    response = _response(ui_result)

    asyncio.run(participant.handle_ask_mode_chat_request(request, response))

    text = _streamed_text(response)
    assert text.startswith(expected)
    if isinstance(ui_result, str) and ui_result.startswith("Error"):
        assert f"`{ui_result}`" in text
    else:
        assert text == f"{expected}."
    response.finish.assert_called_once()
    # Nothing is generated or added once creation has failed.
    participant.generate_code_cell.assert_not_awaited()
    assert response.run_ui_command.await_count == 1


def test_chat_command_detail_cannot_render_as_markdown():
    participant = BaseChatParticipant()
    detail = "Error executing command: kernel `*x*` [y](z) not found"
    response = _response(detail)

    asyncio.run(
        participant.handle_ask_mode_chat_request(_request("newNotebook"), response)
    )

    assert _streamed_text(response) == f"Could not create the notebook: ``{detail}``"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("a*b*", "`a*b*`"),
        ("a`b", "``a`b``"),
        ("`a", "`` `a ``"),
        ("x\n\n# Kernel *gone*\n", "`x # Kernel *gone*`"),
        ("a \t\r\n  b", "`a b`"),
    ],
)
def test_markdown_code_span(text, expected):
    assert markdown_code_span(text) == expected


def test_chat_command_multi_line_detail_stays_in_one_code_span():
    participant = BaseChatParticipant()
    response = _response("Error executing command: x\n\n# Kernel *gone*")

    asyncio.run(
        participant.handle_ask_mode_chat_request(_request("newPythonFile"), response)
    )

    assert _streamed_text(response) == (
        "Could not create the file: `Error executing command: x # Kernel *gone*`"
    )
