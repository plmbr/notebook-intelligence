# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

"""Shared checks for the Agent and Claude-mode `run-cell` tools.

The frontend command answers with `{"cellIndex": n, "status": "ok" | "error"}`
when it ran the cell, an `Error: ...` string when it refused, and `"void"`
when it could not find the notebook. Anything else means the run was not
confirmed, so the tool must not claim the cell ran (#556).
"""

from typing import Any, Optional


def run_cell_index_error(cell_index: Any) -> Optional[str]:
    """Return an error for an index that cannot name a cell, else None."""
    if isinstance(cell_index, bool) or not isinstance(cell_index, int) or cell_index < 0:
        return (
            f"Error: cell_index must be a non-negative integer, not {cell_index!r}. "
            "No cell was run."
        )
    return None


def describe_run_cell_result(cell_index: int, ui_cmd_response: Any) -> tuple[str, bool]:
    """Map the frontend's answer to `(tool text, is_error)`."""
    if isinstance(ui_cmd_response, dict) and ui_cmd_response.get("cellIndex") == cell_index:
        if ui_cmd_response.get("status") == "ok":
            return f"Ran the cell at index: {cell_index}", False
        if ui_cmd_response.get("status") == "error":
            return (
                f"Ran the cell at index: {cell_index}, but it did not finish "
                "successfully. Check its output with get-cell-output.",
                False,
            )
    if isinstance(ui_cmd_response, str) and ui_cmd_response.startswith("Error"):
        return ui_cmd_response, True
    return (
        f"Error: could not confirm that the cell at index {cell_index} ran. "
        "The notebook may have been closed.",
        True,
    )
