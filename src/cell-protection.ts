// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// The agent's cell tools honor the same per-cell locks as JupyterLab, kept
// free of JupyterLab imports so they can be tested without a notebook.
// JupyterLab treats a cell as read-only only when `editable` is exactly
// false, and as protected from deletion only when `deletable` is exactly
// false; a missing key means the cell is unlocked.

type CellMetadata = { readonly [key: string]: unknown } | undefined;

interface ICellWithMetadata {
  readonly metadata?: CellMetadata;
}

export function isCellEditable(metadata: CellMetadata): boolean {
  return metadata?.editable !== false;
}

export function isCellDeletable(metadata: CellMetadata): boolean {
  return metadata?.deletable !== false;
}

function parseCellIndex(cellIndex: unknown): number | null {
  if (typeof cellIndex === 'number') {
    return Number.isInteger(cellIndex) ? cellIndex : null;
  }
  // Some models send the index as a decimal string.
  if (typeof cellIndex === 'string' && /^\d+$/.test(cellIndex.trim())) {
    return Number(cellIndex.trim());
  }
  return null;
}

/**
 * Resolve the cell the agent wants to edit (`set-cell-type-and-source`)
 * or delete (`delete-cell`). Returns its index, or an `Error: ...` message
 * for the agent when the index names no cell or the cell is locked.
 *
 * The index is checked first because the shared model's `deleteCell`
 * accepts a negative index and removes a cell counted from the start,
 * which would get past the lock check.
 */
export function resolveUnlockedCell(
  cells: readonly ICellWithMetadata[],
  cellIndex: unknown,
  action: 'edit' | 'delete'
): number | string {
  const index = parseCellIndex(cellIndex);
  if (index === null || index < 0 || index >= cells.length) {
    if (cells.length === 0) {
      return 'Error: the notebook has no cells.';
    }
    return `Error: cell_index must be an integer from 0 to ${cells.length - 1}, not ${String(cellIndex)}.`;
  }
  const metadata = cells[index].metadata;
  if (action === 'edit' && !isCellEditable(metadata)) {
    return `Error: cell ${index} is read-only (its metadata has "editable": false), so it was left unchanged. Ask the user to make it editable first.`;
  }
  if (!isCellDeletable(metadata)) {
    // Stricter than JupyterLab, which lets a user edit such a cell, because
    // this tool replaces the cell to edit it; #560 makes same-type edits in place.
    return action === 'edit'
      ? `Error: cell ${index} is protected from deletion (its metadata has "deletable": false), and editing it would replace it, so it was left unchanged. Ask the user to make the change or remove the protection.`
      : `Error: cell ${index} is protected from deletion (its metadata has "deletable": false), so it was not deleted. Ask the user to delete it or remove the protection.`;
  }
  return index;
}
