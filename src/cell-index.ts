// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// Validation of the `cell_index` the agent passes to the index-based cell
// tools, kept free of JupyterLab imports so it can be tested without a
// notebook.

function parseCellIndex(cellIndex: unknown): number | null {
  if (typeof cellIndex === 'number') {
    return Number.isInteger(cellIndex) ? cellIndex : null;
  }
  // Some models send the index as a decimal string, which JavaScript
  // indexing used to coerce.
  if (typeof cellIndex === 'string' && /^\d+$/.test(cellIndex.trim())) {
    return Number(cellIndex.trim());
  }
  return null;
}

/**
 * Resolve the agent's `cellIndex` for a notebook with `cellCount` cells.
 * Returns the index as a number when it names a cell, or an `Error: ...`
 * message for the agent when it does not. With `forInsert`, `cellCount`
 * itself is also valid (append at the end). `outcome` is appended to the
 * message to say what was not done.
 */
export function resolveCellIndex(
  cellIndex: unknown,
  cellCount: number,
  options: { forInsert?: boolean; outcome?: string } = {}
): number | string {
  const maxIndex = options.forInsert ? cellCount : cellCount - 1;
  const index = parseCellIndex(cellIndex);
  if (index !== null && index >= 0 && index <= maxIndex) {
    return index;
  }
  const outcome = options.outcome ? ` ${options.outcome}` : '';
  if (maxIndex < 0) {
    return `Error: the notebook has no cells.${outcome}`;
  }
  // JSON shows the model a string's quotes; String keeps NaN and undefined
  // readable, which JSON would print as null or drop.
  const shown =
    typeof cellIndex === 'string' ||
    (typeof cellIndex === 'object' && cellIndex !== null)
      ? JSON.stringify(cellIndex)
      : String(cellIndex);
  return `Error: cell_index must be an integer from 0 to ${maxIndex}, not ${shown}.${outcome}`;
}
