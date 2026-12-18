// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// The agent's `set-cell-type-and-source` edit, written against a minimal
// model interface so it can be tested without JupyterLab.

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
 * change replaces the cell but keeps its id and metadata. One that would
 * drop attachments or outputs is refused, so the agent has to confirm with
 * the user and then replace the cell explicitly.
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
    return `Error: cell_type must be "code" or "markdown", not ${JSON.stringify(cellType)}. The cell was left unchanged.`;
  }
  if (typeof source !== 'string') {
    return 'Error: source must be a string. The cell was left unchanged.';
  }

  const cell = model.cells[cellIndex];
  const raw = cell.toJSON();
  if (raw.cell_type === cellType) {
    cell.setSource(source);
    if (cellType === 'code' && raw.outputs && raw.outputs.length > 0) {
      return `Updated the source of cell ${cellIndex}. Its outputs are from before the edit until the cell is run again.`;
    }
    return `Updated the source of cell ${cellIndex}.`;
  }

  const discards: string[] = [];
  if (
    cellType === 'code' &&
    raw.attachments &&
    Object.keys(raw.attachments).length > 0
  ) {
    discards.push('attachments');
  }
  if (raw.cell_type === 'code' && raw.outputs && raw.outputs.length > 0) {
    discards.push('outputs');
  }
  if (discards.length > 0) {
    return `Error: changing cell ${cellIndex} to ${cellType} would remove its ${discards.join(' and ')}, so the cell was left unchanged. Confirm with the user first; to replace the cell anyway, delete it and insert a new one.`;
  }

  model.transact(() => {
    model.deleteCell(cellIndex);
    model.insertCell(cellIndex, buildReplacementCell(raw, cellType, source));
  });
  return `Changed cell ${cellIndex} to ${cellType} and updated its source.`;
}
