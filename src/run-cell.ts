// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// Decisions for the agent's `run-cell` tool, kept free of JupyterLab
// imports so they can be tested without a notebook.

export function runCellIndexError(
  cellIndex: unknown,
  cellCount: number
): string | null {
  if (
    typeof cellIndex === 'number' &&
    Number.isInteger(cellIndex) &&
    cellIndex >= 0 &&
    cellIndex < cellCount
  ) {
    return null;
  }
  return `Error: cell_index must be an integer from 0 to ${cellCount - 1}, not ${String(cellIndex)}. No cell was run.`;
}

export interface IRunCellResult {
  cellIndex: number;
  // `ok`: ran and finished. `error`: ran and raised. `not-run`: the kernel
  // never executed it (still starting, missing, or the run was cancelled).
  status: 'ok' | 'error' | 'not-run';
}

interface IRunnableNotebook<TCell> {
  readonly widgets: readonly TCell[];
  activeCellIndex: number;
  deselectAll(): void;
}

/**
 * Run exactly one cell.
 *
 * Prefers `NotebookActions.runCells` (JupyterLab 4.1+), which runs only the
 * cells it is given and leaves the user's selection alone. Without it, the
 * selection is cleared first, because `NotebookActions.run` runs every
 * selected cell and setting `activeCellIndex` to the already-active cell
 * keeps the selection (#556).
 *
 * JupyterLab's boolean does not say whether a code cell executed: it is
 * false both for a cell that raised and for one skipped (kernel starting,
 * pending input), and true when no kernel was available at all. Whether
 * the cell was sent to the kernel is what shows it ran.
 */
export async function runSingleCell<
  TNotebook extends IRunnableNotebook<TCell>,
  TCell
>(
  notebook: TNotebook,
  cellIndex: number,
  actions: {
    runCells?: (
      notebook: TNotebook,
      cells: readonly TCell[]
    ) => Promise<boolean>;
    run: (notebook: TNotebook) => Promise<boolean>;
    isCodeCell: (cell: TCell) => boolean;
    // Calls `listener` for each cell sent to a kernel until the returned
    // function is called.
    onExecutionScheduled: (listener: (cell: TCell) => void) => () => void;
  }
): Promise<IRunCellResult> {
  const cell = notebook.widgets[cellIndex];
  let scheduled = false;
  const stopListening = actions.onExecutionScheduled(scheduledCell => {
    if (scheduledCell === cell) {
      scheduled = true;
    }
  });
  let ok: boolean;
  try {
    if (actions.runCells) {
      ok = await actions.runCells(notebook, [cell]);
    } else {
      notebook.deselectAll();
      notebook.activeCellIndex = cellIndex;
      ok = await actions.run(notebook);
    }
  } finally {
    stopListening();
  }
  if (actions.isCodeCell(cell) ? !scheduled : !ok) {
    return { cellIndex, status: 'not-run' };
  }
  return { cellIndex, status: ok ? 'ok' : 'error' };
}
