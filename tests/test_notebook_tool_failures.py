"""Issue #555: notebook-editing tools report a missing or refused notebook as an error."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import re
from pathlib import Path

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude
from notebook_intelligence.util import RENAME_NOTEBOOK_SUCCESS, SAVE_NOTEBOOK_SUCCESS

REPO_ROOT = Path(__file__).resolve().parents[1]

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
    assert text.startswith("Created new notebook at Untitled1.ipynb.")
    # The model is told where its later notebook edits go (#555).
    assert "act on this notebook" in text

    text, is_error, _ = _claude(
        monkeypatch, claude.create_new_notebook, {"path": "Untitled1.ipynb"}, {}
    )
    assert not is_error
    assert "act on this notebook" in text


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
    assert "No notebook was found" in text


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


def test_save_reports_failure_in_agent_mode():
    text, _ = _agent(toolsets.save_notebook, "void")
    assert text.startswith("Error: could not save the notebook")


@pytest.mark.parametrize(
    "agent_tool,claude_tool,kwargs",
    [
        (toolsets.delete_cell, claude.delete_cell, {"cell_index": 0}),
        (
            toolsets.insert_cell,
            claude.insert_cell,
            {"cell_index": 0, "cell_type": "code", "source": "x"},
        ),
    ],
)
@pytest.mark.parametrize(
    "ui_result",
    ["void", "Error: the notebook this request tried to create is not available"],
)
def test_cell_tools_report_a_missing_notebook(monkeypatch, agent_tool, claude_tool, kwargs, ui_result):
    text, _ = _agent(agent_tool, ui_result, **kwargs)
    assert text.startswith("Error")

    text, is_error, _ = _claude(monkeypatch, claude_tool, ui_result, kwargs)
    assert is_error
    assert text.startswith("Error")


def test_cell_tools_report_success(monkeypatch):
    text, _ = _agent(toolsets.delete_cell, True, cell_index=2)
    assert text == "Deleted the cell at index: 2"
    text, is_error, _ = _claude(
        monkeypatch,
        claude.insert_cell,
        True,
        {"cell_index": 1, "cell_type": "markdown", "source": "x"},
    )
    assert (text, is_error) == ("Inserted a markdown cell at index: 1", False)


@pytest.mark.parametrize(
    "ui_result",
    ["Cannot rename non notebook files", "Failed to rename notebook: 409", "void"],
)
def test_rename_failure_is_an_error(monkeypatch, ui_result):
    text, is_error, _ = _claude(
        monkeypatch, claude.rename_notebook, ui_result, {"new_name": "x"}
    )
    assert is_error
    assert text.startswith("Error")
    assert _agent(toolsets.rename_notebook, ui_result, new_name="x")[0].startswith("Error")


def test_success_strings_match_the_frontend():
    """The tools compare against the frontend's literal answers."""
    target_ts = (REPO_ROOT / "src" / "task-target-notebook.ts").read_text(encoding="utf-8")
    index_ts = (REPO_ROOT / "src" / "index.ts").read_text(encoding="utf-8")
    assert re.search(
        r"RENAME_NOTEBOOK_SUCCESS = '" + re.escape(RENAME_NOTEBOOK_SUCCESS) + "'", target_ts
    )
    assert f"return '{SAVE_NOTEBOOK_SUCCESS}';" in index_ts


def test_rename_does_not_double_an_error_prefix(monkeypatch):
    refusal = "Error: the notebook this request tried to create is not available"
    text, is_error, _ = _claude(
        monkeypatch, claude.rename_notebook, refusal, {"new_name": "x"}
    )
    assert (text, is_error) == (refusal, True)
    assert _agent(toolsets.rename_notebook, refusal, new_name="x")[0] == refusal
