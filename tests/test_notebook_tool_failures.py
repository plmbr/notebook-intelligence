"""Issue #555: notebook tools report a missing notebook instead of success."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude

SAVE = "notebook-intelligence:save-notebook"


def _agent(tool, ui_result, **kwargs):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    text = asyncio.run(tool._tool_function(response=response, **kwargs))
    return text, response


def _claude(monkeypatch, tool, ui_result, args):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    monkeypatch.setattr(claude, "get_current_response", lambda: response)
    monkeypatch.setattr(claude, "get_current_request", lambda: None)
    result = asyncio.run(tool.handler(args))
    return result["content"][0]["text"], result.get("is_error", False), response


@pytest.mark.parametrize("ui_result", ["void", "Error executing command: boom", None])
def test_create_new_notebook_reports_failure(monkeypatch, ui_result):
    text, _ = _agent(toolsets.create_new_notebook, ui_result)
    assert text.startswith("Error: could not create the notebook")

    text, is_error, _ = _claude(monkeypatch, claude.create_new_notebook, ui_result, {})
    assert is_error
    assert text.startswith("Error: could not create the notebook")


def test_create_new_notebook_reports_path(monkeypatch):
    text, _ = _agent(toolsets.create_new_notebook, {"path": "Untitled1.ipynb"})
    assert text == "Created new notebook at Untitled1.ipynb"


@pytest.mark.parametrize(
    "agent_tool,claude_tool",
    [
        (toolsets.add_code_cell, claude.add_code_cell),
        (toolsets.add_markdown_cell, claude.add_markdown_cell),
    ],
)
def test_add_cell_reports_a_closed_notebook(monkeypatch, agent_tool, claude_tool):
    text, _ = _agent(agent_tool, "void", source="x")
    assert text.startswith("Error: could not add the")

    text, is_error, _ = _claude(monkeypatch, claude_tool, "void", {"source": "x"})
    assert is_error
    assert "notebook may have been closed" in text


def test_add_cell_passes_a_frontend_refusal_through(monkeypatch):
    refusal = (
        "Error: the notebook this request tried to create is not available, "
        "so no notebook was changed."
    )
    text, _ = _agent(toolsets.add_code_cell, refusal, source="x")
    assert text == refusal

    text, is_error, _ = _claude(monkeypatch, claude.add_code_cell, refusal, {"source": "x"})
    assert (text, is_error) == (refusal, True)


def test_save_targets_the_request_notebook(monkeypatch):
    text, response = _agent(toolsets.save_notebook, "Saved the notebook")
    assert text == "Saved the notebook"
    response.run_ui_command.assert_awaited_once_with(SAVE, {})

    text, is_error, response = _claude(
        monkeypatch, claude.save_notebook, "Saved the notebook", {}
    )
    assert (text, is_error) == ("Saved the notebook", False)
    response.run_ui_command.assert_awaited_once_with(SAVE, {})


def test_save_reports_failure(monkeypatch):
    text, is_error, _ = _claude(
        monkeypatch,
        claude.save_notebook,
        "Error: could not find the notebook to save.",
        {},
    )
    assert is_error
