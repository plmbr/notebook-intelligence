"""Issue #566: refusals for read-only or undeletable cells reach the model as errors."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude

READ_ONLY = (
    'Error: cell 2 is read-only (its metadata has "editable": false), so it '
    "was left unchanged. Ask the user to make it editable first."
)
UNDELETABLE = (
    'Error: cell 2 is protected from deletion (its metadata has "deletable": '
    "false), so it was not deleted. Ask the user to delete it or remove the "
    "protection."
)
SET_ARGS = {"cell_index": 2, "cell_type": "markdown", "source": "x"}


def _response(ui_result):
    return SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))


def _claude(monkeypatch, tool, args, ui_result):
    response = _response(ui_result)
    monkeypatch.setattr(claude, "get_current_response", lambda: response)
    result = asyncio.run(tool.handler(args))
    return result["content"][0]["text"], result.get("is_error", False)


def test_set_cell_refusal_is_an_error(monkeypatch):
    assert _claude(
        monkeypatch, claude.set_cell_type_and_source, SET_ARGS, READ_ONLY
    ) == (READ_ONLY, True)
    assert (
        asyncio.run(
            toolsets.set_cell_type_and_source._tool_function(
                response=_response(READ_ONLY), **SET_ARGS
            )
        )
        == READ_ONLY
    )


def test_set_cell_success_is_not_an_error(monkeypatch):
    updated = "Updated the source of cell 2."
    assert _claude(
        monkeypatch, claude.set_cell_type_and_source, SET_ARGS, updated
    ) == (updated, False)


def test_delete_cell_refusal_is_an_error(monkeypatch):
    assert _claude(
        monkeypatch, claude.delete_cell, {"cell_index": 2}, UNDELETABLE
    ) == (UNDELETABLE, True)
    assert (
        asyncio.run(
            toolsets.delete_cell._tool_function(
                cell_index=2, response=_response(UNDELETABLE)
            )
        )
        == UNDELETABLE
    )


def test_delete_cell_success_is_unchanged(monkeypatch):
    assert _claude(monkeypatch, claude.delete_cell, {"cell_index": 2}, True) == (
        "Deleted the cell at index: 2",
        False,
    )
