// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// The agent's `set-cell-type-and-source` edit, written against a minimal
// model interface so it can be tested without JupyterLab.

import {
  isCellDeletable,
  isCellEditable,
  readOnlyCellError,
  undeletableTypeChangeError
} from './cell-protection';

export interface ICellJSON {
  id?: string;
  cell_type: string;
  metadata?: Record<string, unknown>;
  attachments?: Record<string, unknown> | null;
  outputs?: unknown[] | null;
}

export interface IEditableCell {
  readonly cell_type: string;
  setSource(source: string): void;
  toJSON(): ICellJSON;
}

export interface IEditableNotebookModel {
  readonly cells: readonly IEditableCell[];
  // True when the cell's input box is open; replacing it then would leave
  // the kernel waiting on stdin.
  isPendingInput?: (index: number) => boolean;
  transact(fn: () => void): void;
  deleteCell(index: number): void;
  insertCell(index: number, cell: Record<string, unknown>): unknown;
}

const EDITABLE_TYPES = ['code', 'markdown', 'raw'];

/** The cell that replaces `raw` when its type changes. */
export function buildReplacementCell(
  raw: ICellJSON,
  cellType: string,
  source: string
): Record<string, unknown> {
  const metadata: Record<string, unknown> = { ...(raw.metadata ?? {}) };
  // Mirrors JupyterLab's change-type action: `trusted` only means
  // something on a code cell, and the new code cell has no outputs.
  if (cellType === 'code') {
    metadata.trusted = true;
  } else {
    delete metadata.trusted;
  }
  const cell: Record<string, unknown> = {
    id: raw.id,
    cell_type: cellType,
    metadata,
    source
  };
  if (cellType !== 'code' && raw.attachments) {
    cell.attachments = raw.attachments;
  }
  return cell;
}

/**
 * Apply the edit and return the text for the agent. Messages starting with
 * `Error:` mean the cell was left unchanged.
 *
 * A same-type edit updates the existing cell, so its id, attachments,
 * outputs and execution count stay, as with a manual edit (#557). A type
 * change replaces the cell but keeps its id and metadata, and drops
 * outputs as JupyterLab's own change does. A change to code, which would
 * drop attachments that cannot be regenerated, is refused.
 *
 * A cell with `"editable": false` is never changed. A same-type edit of a
 * `"deletable": false` cell is allowed, as nbgrader answer cells need, but
 * a type change, which replaces the cell, is refused (#566).
 */
export function applyCellTypeAndSourceEdit(
  model: IEditableNotebookModel,
  cellIndex: unknown,
  cellType: unknown,
  source: unknown
): string {
  const cellCount = model.cells.length;
  if (
    typeof cellIndex !== 'number' ||
    !Number.isInteger(cellIndex) ||
    cellIndex < 0 ||
    cellIndex >= cellCount
  ) {
    return `Error: cell_index must be an integer from 0 to ${cellCount - 1}, not ${String(cellIndex)}. The cell was left unchanged.`;
  }
  if (typeof cellType !== 'string' || !EDITABLE_TYPES.includes(cellType)) {
    return `Error: cell_type must be "code", "markdown" or "raw", not ${JSON.stringify(cellType)}. The cell was left unchanged.`;
  }
  if (typeof source !== 'string') {
    return 'Error: source must be a string. The cell was left unchanged.';
  }

  const cell = model.cells[cellIndex];
  const raw = cell.toJSON();
  // The same locks JupyterLab honors (#566).
  if (!isCellEditable(raw.metadata)) {
    return readOnlyCellError(cellIndex);
  }
  if (raw.cell_type === cellType) {
    cell.setSource(source);
    if (cellType === 'code' && raw.outputs && raw.outputs.length > 0) {
      return `Updated the source of cell ${cellIndex}. Its outputs are from before the edit until the cell is run again.`;
    }
    return `Updated the source of cell ${cellIndex}.`;
  }

  if (!isCellDeletable(raw.metadata)) {
    return undeletableTypeChangeError(cellIndex);
  }
  if (
    cellType === 'code' &&
    raw.attachments &&
    Object.keys(raw.attachments).length > 0
  ) {
    return `Error: changing cell ${cellIndex} to code would remove its attachments (embedded images), which cannot be recovered, so the cell was left unchanged. Ask the user how they want to handle them.`;
  }
  if (model.isPendingInput?.(cellIndex)) {
    return `Error: cell ${cellIndex} is waiting for input, so its type was left unchanged.`;
  }

  model.transact(() => {
    model.deleteCell(cellIndex);
    model.insertCell(cellIndex, buildReplacementCell(raw, cellType, source));
  });
  const droppedOutputs =
    raw.cell_type === 'code' && raw.outputs && raw.outputs.length > 0;
  return droppedOutputs
    ? `Changed cell ${cellIndex} to ${cellType} and updated its source. Its outputs were removed.`
    : `Changed cell ${cellIndex} to ${cellType} and updated its source.`;
}
