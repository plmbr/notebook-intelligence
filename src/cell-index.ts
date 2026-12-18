// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// Validation of the `cell_index` the agent passes to the index-based cell
// tools, kept free of JupyterLab imports so it can be tested without a
// notebook.

/**
 * Return an `Error: ...` message for the agent when `cellIndex` does not
 * name a cell of a notebook with `cellCount` cells, or null when it does.
 * With `forInsert`, `cellCount` itself is also valid (append at the end).
 * `outcome` is appended to the message to say what was not done.
 */
export function cellIndexError(
  cellIndex: unknown,
  cellCount: number,
  options: { forInsert?: boolean; outcome?: string } = {}
): string | null {
  const maxIndex = options.forInsert ? cellCount : cellCount - 1;
  if (
    typeof cellIndex === 'number' &&
    Number.isInteger(cellIndex) &&
    cellIndex >= 0 &&
    cellIndex <= maxIndex
  ) {
    return null;
  }
  const outcome = options.outcome ? ` ${options.outcome}` : '';
  if (maxIndex < 0) {
    return `Error: the notebook has no cells.${outcome}`;
  }
  return `Error: cell_index must be an integer from 0 to ${maxIndex}, not ${String(cellIndex)}.${outcome}`;
}
