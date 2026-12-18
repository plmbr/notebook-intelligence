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
  if (cellCount === 0) {
    return 'Error: the notebook has no cells. No cell was run.';
  }
  return `Error: cell_index must be an integer from 0 to ${cellCount - 1}, not ${String(cellIndex)}. No cell was run.`;
}

export interface IRunCellResult {
  cellIndex: number;
  // `ok`: ran and finished. `error`: sent to the kernel but did not finish
  // cleanly (raised, interrupted, or aborted behind an earlier error).
  // `not-run`: never sent to a kernel (still starting, none available,
  // pending input elsewhere).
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
 * selected cell and setting `activeCellIndex` never clears the selection
 * (#556).
 *
 * JupyterLab's boolean does not say whether a code cell executed: it is
 * false both for a cell that raised and for one skipped (kernel starting,
 * pending input), and true when no kernel was available at all. Whether
 * the cell was sent to the kernel is what shows it ran. A cell executor
 * from another extension may not report scheduling, so a new execution
 * count also counts as a run.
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
    // The cell's execution count (code cells only).
    executionCount: (cell: TCell) => number | null;
    // Calls `listener` for each cell sent to a kernel until the returned
    // function is called.
    onExecutionScheduled: (listener: (cell: TCell) => void) => () => void;
  }
): Promise<IRunCellResult> {
  const cell = notebook.widgets[cellIndex];
  // Read before running: the cell can be disposed while it runs.
  const isCode = actions.isCodeCell(cell);
  const countBefore = isCode ? actions.executionCount(cell) : null;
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
  if (isCode && !scheduled) {
    const countAfter = actions.executionCount(cell);
    scheduled = countAfter !== null && countAfter !== countBefore;
  }
  if (isCode ? !scheduled : !ok) {
    return { cellIndex, status: 'not-run' };
  }
  return { cellIndex, status: ok ? 'ok' : 'error' };
}
