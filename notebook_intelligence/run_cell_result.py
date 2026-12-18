# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

"""Shared checks for the Agent and Claude-mode `run-cell` tools.

The frontend command answers with `{"cellIndex": n, "status": ...}` when it
tried the cell, an `Error: ...` string when it refused, and `"void"` when it
could not find the notebook. Anything else means the run was not confirmed,
so the tool must not claim the cell ran (#556).
"""

from typing import Any, Optional, Union


def normalize_cell_index(cell_index: Any) -> Union[int, str]:
    """Return the index as an int, or an error string when it cannot name a cell.

    Integral floats (`2.0`) and digit strings (`"2"`) are accepted because
    some providers send arguments that way.
    """
    if isinstance(cell_index, bool):
        value: Optional[int] = None
    elif isinstance(cell_index, int):
        value = cell_index
    elif isinstance(cell_index, float) and cell_index.is_integer():
        value = int(cell_index)
    elif isinstance(cell_index, str) and cell_index.strip().isdecimal():
        try:
            value = int(cell_index.strip())
        except ValueError:
            value = None
    else:
        value = None
    if value is None or value < 0:
        return (
            f"Error: cell_index must be a non-negative integer, not {cell_index!r}. "
            "No cell was run."
        )
    return value


def describe_run_cell_result(cell_index: int, ui_cmd_response: Any) -> tuple[str, bool]:
    """Map the frontend's answer to `(tool text, is_error)`."""
    if isinstance(ui_cmd_response, dict) and ui_cmd_response.get("cellIndex") == cell_index:
        status = ui_cmd_response.get("status")
        if status == "ok":
            return f"Ran the cell at index: {cell_index}", False
        if status == "error":
            return (
                f"Ran the cell at index: {cell_index}, but it did not finish "
                "cleanly: it raised an error or was interrupted. Check the "
                "cell's output.",
                False,
            )
        if status == "not-run":
            return (
                f"Error: the cell at index {cell_index} did not run. The kernel "
                "may still be starting, be unavailable, or be waiting for input.",
                True,
            )
    if isinstance(ui_cmd_response, str) and ui_cmd_response.startswith("Error"):
        return ui_cmd_response, True
    return (
        f"Error: could not confirm that the cell at index {cell_index} ran. "
        "The notebook may have been closed.",
        True,
    )
