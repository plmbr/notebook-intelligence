// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// Planning for the agent's `set-cell-type-and-source` edit, kept free of
// JupyterLab imports so the decisions can be tested on plain cell JSON.

export type EditableCellType = 'code' | 'markdown';

export interface ICellSnapshot {
  cell_type: string;
  attachments?: Record<string, unknown> | null;
  outputs?: unknown[] | null;
}

export type CellEditPlan =
  | { kind: 'invalid'; error: string }
  // Same type: update the source of the existing cell so its id,
  // attachments, outputs and execution count stay as they are.
  | { kind: 'set-source' }
  // Type change: replace the cell. `discards` names what the new type
  // cannot keep, so the caller can ask before dropping it.
  | { kind: 'change-type'; discards: Array<'attachments' | 'outputs'> };

export function planCellTypeAndSourceEdit(
  cellCount: number,
  cellIndex: unknown,
  cellType: unknown,
  source: unknown,
  getCell: (index: number) => ICellSnapshot
): CellEditPlan {
  if (
    typeof cellIndex !== 'number' ||
    !Number.isInteger(cellIndex) ||
    cellIndex < 0 ||
    cellIndex >= cellCount
  ) {
    return {
      kind: 'invalid',
      error: `Error: cell index ${String(cellIndex)} is out of range; the notebook has ${cellCount} cell(s).`
    };
  }
  if (cellType !== 'code' && cellType !== 'markdown') {
    return {
      kind: 'invalid',
      error: `Error: cell type must be "code" or "markdown", not ${JSON.stringify(cellType)}.`
    };
  }
  if (typeof source !== 'string') {
    return { kind: 'invalid', error: 'Error: source must be a string.' };
  }
  const cell = getCell(cellIndex);
  if (cell.cell_type === cellType) {
    return { kind: 'set-source' };
  }
  const discards: Array<'attachments' | 'outputs'> = [];
  if (
    cellType === 'code' &&
    cell.attachments &&
    Object.keys(cell.attachments).length > 0
  ) {
    discards.push('attachments');
  }
  if (cell.cell_type === 'code' && cell.outputs && cell.outputs.length > 0) {
    discards.push('outputs');
  }
  return { kind: 'change-type', discards };
}
