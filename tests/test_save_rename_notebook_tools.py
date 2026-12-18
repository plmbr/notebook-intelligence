"""Issue #567: create, save and rename tools target the request's notebook and report failures."""

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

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


def test_create_new_notebook_reports_path(monkeypatch):
    text, _ = _agent(toolsets.create_new_notebook, {"path": "Untitled1.ipynb"})
    assert text.startswith("Created new notebook at Untitled1.ipynb.")
    # The model is told where its later notebook tools go.
    assert "act on this notebook" in text

    text, is_error, _ = _claude(
        monkeypatch, claude.create_new_notebook, {"path": "Untitled1.ipynb"}, {}
    )
    assert not is_error
    assert "act on this notebook" in text


@pytest.mark.parametrize("ui_result", ["void", "Error executing command: boom", None])
def test_create_new_notebook_reports_failure(monkeypatch, ui_result):
    text, _ = _agent(toolsets.create_new_notebook, ui_result)
    assert text.startswith("Error: could not create the notebook")

    text, is_error, _ = _claude(monkeypatch, claude.create_new_notebook, ui_result, {})
    assert is_error
    assert text.startswith("Error: could not create the notebook")


def test_save_runs_the_targeted_command(monkeypatch):
    text, response = _agent(toolsets.save_notebook, SAVE_NOTEBOOK_SUCCESS)
    assert text == SAVE_NOTEBOOK_SUCCESS
    response.run_ui_command.assert_awaited_once_with(SAVE, {})

    text, is_error, response = _claude(
        monkeypatch, claude.save_notebook, SAVE_NOTEBOOK_SUCCESS, {}
    )
    assert (text, is_error) == (SAVE_NOTEBOOK_SUCCESS, False)
    response.run_ui_command.assert_awaited_once_with(SAVE, {})


@pytest.mark.parametrize(
    "ui_result",
    ["void", None, "Error: could not find the notebook to save."],
)
def test_save_reports_failure(monkeypatch, ui_result):
    text, _ = _agent(toolsets.save_notebook, ui_result)
    assert text.startswith("Error")

    text, is_error, _ = _claude(monkeypatch, claude.save_notebook, ui_result, {})
    assert is_error
    assert text.startswith("Error")


def test_rename_reports_success(monkeypatch):
    text, _ = _agent(toolsets.rename_notebook, RENAME_NOTEBOOK_SUCCESS, new_name="x")
    assert text == RENAME_NOTEBOOK_SUCCESS

    text, is_error, _ = _claude(
        monkeypatch, claude.rename_notebook, RENAME_NOTEBOOK_SUCCESS, {"new_name": "x"}
    )
    assert (text, is_error) == (RENAME_NOTEBOOK_SUCCESS, False)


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


def test_rename_does_not_double_an_error_prefix(monkeypatch):
    refusal = "Error: could not find the notebook to rename."
    text, is_error, _ = _claude(
        monkeypatch, claude.rename_notebook, refusal, {"new_name": "x"}
    )
    assert (text, is_error) == (refusal, True)
    assert _agent(toolsets.rename_notebook, refusal, new_name="x")[0] == refusal


def test_success_strings_match_the_frontend():
    """The tools compare against the frontend's literal answers."""
    target_ts = (REPO_ROOT / "src" / "task-target-notebook.ts").read_text(encoding="utf-8")
    index_ts = (REPO_ROOT / "src" / "index.ts").read_text(encoding="utf-8")
    assert re.search(
        r"RENAME_NOTEBOOK_SUCCESS = '" + re.escape(RENAME_NOTEBOOK_SUCCESS) + "'", target_ts
    )
    assert f"return '{SAVE_NOTEBOOK_SUCCESS}';" in index_ts
