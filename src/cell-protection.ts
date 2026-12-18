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
  if (action === 'delete' && !isCellDeletable(metadata)) {
    return `Error: cell ${index} is protected from deletion (its metadata has "deletable": false), so it was not deleted. Ask the user to delete it or remove the protection.`;
  }
  return index;
}

interface ISourceCell extends ICellWithMetadata {
  readonly cell_type: string;
  setSource(source: string): void;
}

export interface ICellNotebookModel {
  readonly cells: readonly ISourceCell[];
  deleteCell(index: number): void;
  insertCell(index: number, cell: Record<string, unknown>): unknown;
}

/**
 * The agent's `set-cell-type-and-source` edit. Returns true when the cell
 * was changed, or an `Error: ...` message when it was left alone.
 *
 * A same-type edit updates the existing cell's source, so it keeps its
 * id, metadata, outputs and attachments and needs only `editable`, like a
 * manual edit (nbgrader solution cells are `deletable: false` but
 * editable). A type change replaces the cell, so it also needs the cell
 * to be deletable.
 */
export function setUnlockedCellTypeAndSource(
  model: ICellNotebookModel,
  cellIndex: unknown,
  cellType: string,
  source: string
): true | string {
  const index = resolveUnlockedCell(model.cells, cellIndex, 'edit');
  if (typeof index === 'string') {
    return index;
  }
  const cell = model.cells[index];
  if (cell.cell_type === cellType) {
    cell.setSource(source);
    return true;
  }
  if (!isCellDeletable(cell.metadata)) {
    return `Error: cell ${index} is protected from deletion (its metadata has "deletable": false), and changing its type would replace it, so it was left unchanged. Ask the user to change the type or remove the protection.`;
  }
  const metadata = cell.metadata;
  model.deleteCell(index);
  model.insertCell(index, { cell_type: cellType, metadata, source });
  return true;
}
