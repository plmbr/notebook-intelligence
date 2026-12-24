"""Issue #564: run-cell reports a frontend error instead of claiming the cell ran."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import notebook_intelligence.built_in_toolsets as toolsets
import notebook_intelligence.claude as claude

NO_KERNEL = "Error: the notebook has no kernel, so the cell was not run. Ask the user to select a kernel."


def _agent_run_cell(ui_result):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    return asyncio.run(toolsets.run_cell._tool_function(cell_index=1, response=response))


def _claude_run_cell(monkeypatch, ui_result):
    response = SimpleNamespace(run_ui_command=AsyncMock(return_value=ui_result))
    monkeypatch.setattr(claude, "get_current_response", lambda: response)
    result = asyncio.run(claude.run_cell.handler({"cell_index": 1}))
    return result["content"][0]["text"], result.get("is_error", False)


def test_agent_passes_frontend_error_through():
    assert _agent_run_cell(NO_KERNEL) == NO_KERNEL


def test_claude_passes_frontend_error_through_as_error(monkeypatch):
    assert _claude_run_cell(monkeypatch, NO_KERNEL) == (NO_KERNEL, True)


def test_successful_run_is_still_reported(monkeypatch):
    # The frontend confirms the run with its status (#556).
    ran = {"cellIndex": 1, "status": "ok"}
    assert _agent_run_cell(ran) == "Ran the cell at index: 1"
    assert _claude_run_cell(monkeypatch, ran) == ("Ran the cell at index: 1", False)
