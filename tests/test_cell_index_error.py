"""Issue #561: an out-of-range cell_index is reported as an error, not success."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude

INDEX_ERROR = "Error: cell_index must be an integer from 0 to 1, not 9."
CELL_TOOLS = [
    ("delete_cell", {}),
    ("insert_cell", {"cell_type": "code", "source": "x"}),
    ("get_cell_type_and_source", {}),
    ("get_cell_output", {}),
]


def _response(ui_result):
    return SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))


def _claude(monkeypatch, name, extra, ui_result):
    response = _response(ui_result)
    monkeypatch.setattr(claude, "get_current_response", lambda: response)
    result = asyncio.run(
        getattr(claude, name).handler({"cell_index": 9, **extra})
    )
    return result["content"][0]["text"], result.get("is_error", False)


def _agent(name, extra, ui_result):
    return asyncio.run(
        getattr(toolsets, name)._tool_function(
            cell_index=9, response=_response(ui_result), **extra
        )
    )


@pytest.mark.parametrize("name,extra", CELL_TOOLS)
@pytest.mark.parametrize(
    "refusal",
    [
        INDEX_ERROR + " No cell was deleted.",
        "Error: the notebook has no cells.",
    ],
)
def test_index_refusal_is_passed_through_as_error(monkeypatch, name, extra, refusal):
    assert _claude(monkeypatch, name, extra, refusal) == (refusal, True)
    assert _agent(name, extra, refusal) == refusal


def test_paged_output_does_not_slice_the_refusal(monkeypatch):
    response = _response(INDEX_ERROR)
    monkeypatch.setattr(claude, "get_current_response", lambda: response)
    result = asyncio.run(
        claude.get_cell_output.handler({"cell_index": 9, "offset": 5})
    )
    assert result["content"][0]["text"] == INDEX_ERROR
    assert result["is_error"] is True
    assert (
        asyncio.run(
            toolsets.get_cell_output._tool_function(
                cell_index=9, offset=5, response=_response(INDEX_ERROR)
            )
        )
        == INDEX_ERROR
    )


def test_cell_output_starting_with_error_is_not_a_refusal(monkeypatch):
    output = "Error: file not found\n"
    assert _claude(monkeypatch, "get_cell_output", {}, output) == (output, False)


def test_delete_success_is_unchanged(monkeypatch):
    assert _claude(monkeypatch, "delete_cell", {}, True) == (
        "Deleted the cell at index: 9",
        False,
    )
    assert _agent("delete_cell", {}, True) == "Deleted the cell at index: 9"
