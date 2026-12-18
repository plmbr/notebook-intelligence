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
  return `Error: cell index ${String(cellIndex)} is out of range; the notebook has ${cellCount} cell(s). No cell was run.`;
}

export interface IRunCellResult {
  cellIndex: number;
  // `error` covers both a cell that raised and a kernel that could not
  // run it; the cell's output says which.
  status: 'ok' | 'error';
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
  }
): Promise<IRunCellResult> {
  const cell = notebook.widgets[cellIndex];
  let ok: boolean;
  if (actions.runCells) {
    ok = await actions.runCells(notebook, [cell]);
  } else {
    notebook.deselectAll();
    notebook.activeCellIndex = cellIndex;
    ok = await actions.run(notebook);
  }
  return { cellIndex, status: ok ? 'ok' : 'error' };
}
