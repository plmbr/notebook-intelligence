"""Issue #567: save_notebook saves the request's notebook, not the front tab."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude
from notebook_intelligence.util import SAVE_NOTEBOOK_SUCCESS

REPO_ROOT = Path(__file__).resolve().parents[1]

SAVE = "notebook-intelligence:save-notebook"


def _agent(ui_result):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    text = asyncio.run(toolsets.save_notebook._tool_function(response=response))
    return text, response


def _claude(monkeypatch, ui_result):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    monkeypatch.setattr(claude, "get_current_response", lambda: response)
    monkeypatch.setattr(claude, "get_current_request", lambda: None)
    result = asyncio.run(claude.save_notebook.handler({}))
    return result["content"][0]["text"], result.get("is_error", False), response


def test_save_runs_the_targeted_command(monkeypatch):
    text, response = _agent(SAVE_NOTEBOOK_SUCCESS)
    assert text == SAVE_NOTEBOOK_SUCCESS
    response.run_ui_command.assert_awaited_once_with(SAVE, {})

    text, is_error, response = _claude(monkeypatch, SAVE_NOTEBOOK_SUCCESS)
    assert (text, is_error) == (SAVE_NOTEBOOK_SUCCESS, False)
    response.run_ui_command.assert_awaited_once_with(SAVE, {})


@pytest.mark.parametrize(
    "ui_result",
    ["void", None, "Error: could not find the notebook to save."],
)
def test_save_reports_failure(monkeypatch, ui_result):
    text, _ = _agent(ui_result)
    assert text.startswith("Error")

    text, is_error, _ = _claude(monkeypatch, ui_result)
    assert is_error
    assert text.startswith("Error")


def test_save_success_string_matches_the_frontend():
    index_ts = (REPO_ROOT / "src" / "index.ts").read_text(encoding="utf-8")
    assert f"return '{SAVE_NOTEBOOK_SUCCESS}';" in index_ts
