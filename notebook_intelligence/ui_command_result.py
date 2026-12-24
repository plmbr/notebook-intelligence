# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

"""Tool text for notebook UI command results that carry no data.

The frontend passes a command's result through unchanged and sends `"void"`
only for `undefined` or `null` (#562). So `0` and `""` are real answers, and
the notebook commands answer `False` when they cannot find the notebook.
"""

NOTEBOOK_NOT_FOUND_ERROR = (
    "Error: could not find the notebook. It may have been closed or renamed, "
    "or no notebook is open."
)
EMPTY_CELL_OUTPUT = "The cell has no text output."
