"""Notebook tools read 0, '' and False from the frontend as real answers (#562)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude
from notebook_intelligence.ui_command_result import (
    EMPTY_CELL_OUTPUT,
    NOTEBOOK_NOT_FOUND_ERROR,
)


def _response(value):
    return SimpleNamespace(run_ui_command=AsyncMock(return_value=value))


def _run_builtin(tool, value, **kwargs):
    return asyncio.run(tool._tool_function(response=_response(value), **kwargs))


def _run_claude(monkeypatch, tool, value, args):
    monkeypatch.setattr(claude, "get_current_response", lambda: _response(value))
    result = asyncio.run(tool.handler(args))
    return result["content"][0]["text"], result.get("is_error", False)


BUILTIN_NOTEBOOK_TOOLS = [
    (toolsets.get_number_of_cells, {}),
    (toolsets.get_cell_type_and_source, {"cell_index": 0}),
    (toolsets.get_cell_output, {"cell_index": 0}),
    (
        toolsets.set_cell_type_and_source,
        {"cell_index": 0, "cell_type": "code", "source": "x"},
    ),
]

CLAUDE_NOTEBOOK_TOOLS = [
    (claude.get_number_of_cells, {}),
    (claude.get_cell_type_and_source, {"cell_index": 0}),
    (claude.get_cell_output, {"cell_index": 0}),
    (
        claude.set_cell_type_and_source,
        {"cell_index": 0, "cell_type": "code", "source": "x"},
    ),
]


@pytest.mark.parametrize("tool,kwargs", BUILTIN_NOTEBOOK_TOOLS)
def test_builtin_tool_reports_missing_notebook(tool, kwargs):
    assert _run_builtin(tool, False, **kwargs) == NOTEBOOK_NOT_FOUND_ERROR


@pytest.mark.parametrize("tool,args", CLAUDE_NOTEBOOK_TOOLS)
def test_claude_tool_reports_missing_notebook(monkeypatch, tool, args):
    text, is_error = _run_claude(monkeypatch, tool, False, args)

    assert text == NOTEBOOK_NOT_FOUND_ERROR
    assert is_error is True


def test_builtin_insert_cell_reports_missing_notebook():
    # insert-cell treats any answer other than True as a failed edit (#558),
    # which covers the False the frontend now passes through.
    text = _run_builtin(
        toolsets.insert_cell, False, cell_index=0, cell_type="code", source="x"
    )

    assert text.startswith("Error: could not insert the cell.")


def test_claude_insert_cell_reports_missing_notebook(monkeypatch):
    text, is_error = _run_claude(
        monkeypatch,
        claude.insert_cell,
        False,
        {"cell_index": 0, "cell_type": "code", "source": "x"},
    )

    assert text.startswith("Error: could not insert the cell.")
    assert is_error is True


def test_builtin_get_number_of_cells_reports_zero():
    assert _run_builtin(toolsets.get_number_of_cells, 0) == "0"


def test_claude_get_number_of_cells_reports_zero(monkeypatch):
    text, is_error = _run_claude(monkeypatch, claude.get_number_of_cells, 0, {})

    assert text == "0"
    assert is_error is False


def test_empty_cell_output_says_text_output():
    # The frontend collects only text outputs, so a cell whose only output
    # is an image also answers ''.
    assert EMPTY_CELL_OUTPUT == "The cell has no text output."


def test_builtin_get_cell_output_reports_empty_output():
    assert (
        _run_builtin(toolsets.get_cell_output, "", cell_index=0)
        == EMPTY_CELL_OUTPUT
    )


def test_claude_get_cell_output_reports_empty_output(monkeypatch):
    text, is_error = _run_claude(
        monkeypatch, claude.get_cell_output, "", {"cell_index": 0}
    )

    assert text == EMPTY_CELL_OUTPUT
    assert is_error is False
