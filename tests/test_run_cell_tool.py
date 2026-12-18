"""Issue #556: run-cell validates its index and reports what actually ran."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude

RUN_CELL = "notebook-intelligence:run-cell-at-index"


def _agent_run_cell(cell_index, ui_result):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    text = asyncio.run(
        toolsets.run_cell._tool_function(cell_index=cell_index, response=response)
    )
    return text, response


def _claude_run_cell(monkeypatch, args, ui_result):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    monkeypatch.setattr(claude, "get_current_response", lambda: response)
    result = asyncio.run(claude.run_cell.handler(args))
    return result["content"][0]["text"], result.get("is_error", False), response


@pytest.mark.parametrize("cell_index", [None, -1, 1.5, True, "one", "-1"])
def test_agent_rejects_bad_index_without_running(cell_index):
    text, response = _agent_run_cell(cell_index, {"cellIndex": 0, "status": "ok"})

    assert text.startswith("Error: cell_index must be a non-negative integer")
    response.run_ui_command.assert_not_awaited()


@pytest.mark.parametrize("args", [{}, {"cell_index": None}, {"cell_index": -2}])
def test_claude_rejects_missing_or_bad_index_without_running(monkeypatch, args):
    text, is_error, response = _claude_run_cell(monkeypatch, args, None)

    assert is_error
    assert "No cell was run" in text
    response.run_ui_command.assert_not_awaited()


def test_index_zero_is_accepted(monkeypatch):
    text, response = _agent_run_cell(0, {"cellIndex": 0, "status": "ok"})
    assert text == "Ran the cell at index: 0"
    response.run_ui_command.assert_awaited_once_with(RUN_CELL, {"cellIndex": 0})

    text, is_error, _ = _claude_run_cell(
        monkeypatch, {"cell_index": 0}, {"cellIndex": 0, "status": "ok"}
    )
    assert (text, is_error) == ("Ran the cell at index: 0", False)


def test_agent_rejects_missing_index_without_running():
    response = SimpleNamespace(run_ui_command=AsyncMock())
    text = asyncio.run(toolsets.run_cell._tool_function(response=response))
    assert text.startswith("Error: cell_index must be a non-negative integer")
    response.run_ui_command.assert_not_awaited()


@pytest.mark.parametrize("cell_index", [2.0, "2", " 2 "])
def test_integral_index_forms_are_accepted(monkeypatch, cell_index):
    text, response = _agent_run_cell(cell_index, {"cellIndex": 2, "status": "ok"})
    assert text == "Ran the cell at index: 2"
    response.run_ui_command.assert_awaited_once_with(RUN_CELL, {"cellIndex": 2})


def test_cell_that_raised_is_not_reported_as_clean_run(monkeypatch):
    text, response = _agent_run_cell(1, {"cellIndex": 1, "status": "error"})
    assert "raised an error" in text

    text, is_error, _ = _claude_run_cell(
        monkeypatch, {"cell_index": 1}, {"cellIndex": 1, "status": "error"}
    )
    assert "raised an error" in text
    assert not is_error


def test_cell_that_never_ran_is_an_error(monkeypatch):
    text, _ = _agent_run_cell(1, {"cellIndex": 1, "status": "not-run"})
    assert text.startswith("Error: the cell at index 1 did not run")

    text, is_error, _ = _claude_run_cell(
        monkeypatch, {"cell_index": 1}, {"cellIndex": 1, "status": "not-run"}
    )
    assert is_error
    assert text.startswith("Error: the cell at index 1 did not run")


@pytest.mark.parametrize(
    "ui_result",
    [
        "void",
        None,
        {},
        {"cellIndex": 9, "status": "ok"},
    ],
)
def test_unconfirmed_run_is_an_error(monkeypatch, ui_result):
    text, response = _agent_run_cell(2, ui_result)
    assert text.startswith("Error: could not confirm")

    text, is_error, _ = _claude_run_cell(monkeypatch, {"cell_index": 2}, ui_result)
    assert is_error
    assert text.startswith("Error: could not confirm")


def test_frontend_refusal_is_passed_through(monkeypatch):
    refusal = "Error: cell_index must be an integer from 0 to 1, not 9. No cell was run."
    text, _ = _agent_run_cell(9, refusal)
    assert text == refusal

    text, is_error, _ = _claude_run_cell(monkeypatch, {"cell_index": 9}, refusal)
    assert (text, is_error) == (refusal, True)
