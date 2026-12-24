// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// The agent's cell tools honor the same per-cell locks as JupyterLab, kept
// free of JupyterLab imports so they can be tested without a notebook.
// JupyterLab treats a cell as read-only only when `editable` is exactly
// false, and as protected from deletion only when `deletable` is exactly
// false; a missing key means the cell is unlocked.

import { resolveCellIndex } from './cell-index';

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

export function readOnlyCellError(index: number): string {
  return `Error: cell ${index} is read-only (its metadata has "editable": false), so it was left unchanged. Ask the user to make it editable first.`;
}

export function undeletableTypeChangeError(index: number): string {
  return `Error: cell ${index} is protected from deletion (its metadata has "deletable": false), and changing its type would replace it, so it was left unchanged. Ask the user to change the type or remove the protection.`;
}

/**
 * Resolve the cell the agent wants to edit or delete (`delete-cell`).
 * Returns its index, or an `Error: ...` message for the agent when the
 * index names no cell or the cell is locked.
 *
 * The index is checked first, with the shared `resolveCellIndex`, because
 * the shared model's `deleteCell` accepts a negative index and removes a
 * cell counted from the start, which would get past the lock check.
 * `set-cell-type-and-source` makes the same checks in
 * `applyCellTypeAndSourceEdit`.
 */
export function resolveUnlockedCell(
  cells: readonly ICellWithMetadata[],
  cellIndex: unknown,
  action: 'edit' | 'delete'
): number | string {
  const index = resolveCellIndex(cellIndex, cells.length, {
    outcome:
      action === 'delete'
        ? 'No cell was deleted.'
        : 'The cell was left unchanged.'
  });
  if (typeof index === 'string') {
    return index;
  }
  const metadata = cells[index].metadata;
  if (action === 'edit' && !isCellEditable(metadata)) {
    return readOnlyCellError(index);
  }
  if (action === 'delete' && !isCellDeletable(metadata)) {
    return `Error: cell ${index} is protected from deletion (its metadata has "deletable": false), so it was not deleted. Ask the user to delete it or remove the protection.`;
  }
  return index;
}
