// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// The agent's cell tools honor the same per-cell locks as JupyterLab, kept
// free of JupyterLab imports so they can be tested without a notebook.
// JupyterLab treats a cell as read-only only when `editable` is exactly
// false, and as protected from deletion only when `deletable` is exactly
// false; a missing key means the cell is unlocked.

type CellMetadata = { readonly [key: string]: unknown } | undefined;

export function isCellEditable(metadata: CellMetadata): boolean {
  return metadata?.editable !== false;
}

export function isCellDeletable(metadata: CellMetadata): boolean {
  return metadata?.deletable !== false;
}

/**
 * The `Error: ...` text for the agent when `set-cell-type-and-source` must
 * leave the cell alone, or null when the edit may go ahead. A type change
 * replaces the cell, so it also needs the cell to be deletable.
 */
export function cellEditProtectionError(
  cellIndex: number,
  metadata: CellMetadata,
  changesType: boolean
): string | null {
  if (!isCellEditable(metadata)) {
    return `Error: cell ${cellIndex} is read-only (its metadata has "editable": false), so it was left unchanged. Ask the user to make it editable first.`;
  }
  if (changesType && !isCellDeletable(metadata)) {
    return `Error: cell ${cellIndex} is protected from deletion (its metadata has "deletable": false), and changing its type would replace it, so it was left unchanged. Ask the user to change the type or remove the protection.`;
  }
  return null;
}

/**
 * The `Error: ...` text for the agent when `delete-cell` must keep the
 * cell, or null when it may be deleted.
 */
export function cellDeleteProtectionError(
  cellIndex: number,
  metadata: CellMetadata
): string | null {
  if (!isCellDeletable(metadata)) {
    return `Error: cell ${cellIndex} is protected from deletion (its metadata has "deletable": false), so it was not deleted. Ask the user to delete it or remove the protection.`;
  }
  return null;
}
