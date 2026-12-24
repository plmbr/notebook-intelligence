# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

"""Issue #561: the Python side recognizes every cell_index refusal the frontend sends.

`is_cell_index_error` matches the frontend messages by prefix, so a reworded
message in `src/cell-index.ts` would silently turn a refusal back into a
success. This reads the TypeScript as text, as
test_run_ui_command_allowlist_parity.py does, because only pytest can see
both halves.
"""

import re
from pathlib import Path

from notebook_intelligence.util import _CELL_INDEX_ERROR_PREFIXES, is_cell_index_error

CELL_INDEX_TS = Path(__file__).resolve().parents[1] / "src" / "cell-index.ts"


def _frontend_messages() -> list:
    """Every message cell-index.ts returns that starts `Error:`."""
    return re.findall(r"return\s+[`'](Error:[^`']*)[`']", CELL_INDEX_TS.read_text())


def test_every_frontend_message_is_recognized():
    messages = _frontend_messages()
    assert len(messages) == len(_CELL_INDEX_ERROR_PREFIXES)
    for message in messages:
        assert is_cell_index_error(message), message


def test_every_prefix_matches_a_frontend_message():
    messages = _frontend_messages()
    for prefix in _CELL_INDEX_ERROR_PREFIXES:
        assert any(message.startswith(prefix) for message in messages), prefix
