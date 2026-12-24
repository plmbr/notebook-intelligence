"""Issue #557: set-cell-type-and-source reports a refused edit as an error."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude
from notebook_intelligence.ui_command_result import NOTEBOOK_NOT_FOUND_ERROR


def _claude(monkeypatch, ui_result):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    monkeypatch.setattr(claude, "get_current_response", lambda: response)
    result = asyncio.run(
        claude.set_cell_type_and_source.handler(
            {"cell_index": 0, "cell_type": "markdown", "source": "x"}
        )
    )
    return result["content"][0]["text"], result.get("is_error", False)


def _agent(ui_result):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    return asyncio.run(
        toolsets.set_cell_type_and_source._tool_function(
            cell_index=0, cell_type="markdown", source="x", response=response
        )
    )


def test_success_text_is_passed_through(monkeypatch):
    assert _claude(monkeypatch, "Updated the source of cell 0.") == (
        "Updated the source of cell 0.",
        False,
    )
    assert _agent("Updated the source of cell 0.") == "Updated the source of cell 0."


def test_refusal_is_an_error(monkeypatch):
    refusal = "Error: cell_index must be an integer from 0 to 2, not 9. The cell was left unchanged."
    assert _claude(monkeypatch, refusal) == (refusal, True)
    assert _agent(refusal) == refusal


@pytest.mark.parametrize("ui_result", ["void", None, ""])
def test_missing_notebook_is_an_error(monkeypatch, ui_result):
    text, is_error = _claude(monkeypatch, ui_result)
    assert is_error
    assert text.startswith("Error: could not edit the cell. No notebook was found")
    assert _agent(ui_result).startswith("Error: could not edit the cell. No notebook was found")


def test_false_answer_is_the_notebook_not_found_error(monkeypatch):
    # The frontend answers False when it finds no notebook (#573).
    assert _claude(monkeypatch, False) == (NOTEBOOK_NOT_FOUND_ERROR, True)
    assert _agent(False) == NOTEBOOK_NOT_FOUND_ERROR


def test_old_frontend_success_is_not_reported_as_failure(monkeypatch):
    assert _claude(monkeypatch, True) == ("Updated the cell.", False)
