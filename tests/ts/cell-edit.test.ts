// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { ICellSnapshot, planCellTypeAndSourceEdit } from '../../src/cell-edit';

const markdownWithImage: ICellSnapshot = {
  cell_type: 'markdown',
  attachments: { 'plot.png': { 'image/png': 'iVBORw0KGgo=' } }
};
const codeWithOutput: ICellSnapshot = {
  cell_type: 'code',
  outputs: [{ output_type: 'stream', name: 'stdout', text: 'hi\n' }]
};

const plan = (
  cells: ICellSnapshot[],
  cellIndex: unknown,
  cellType: unknown,
  source: unknown = 'new'
) =>
  planCellTypeAndSourceEdit(
    cells.length,
    cellIndex,
    cellType,
    source,
    index => cells[index]
  );

describe('planCellTypeAndSourceEdit', () => {
  it('edits the source in place when the type is unchanged (#557)', () => {
    expect(plan([markdownWithImage], 0, 'markdown')).toEqual({
      kind: 'set-source'
    });
    expect(plan([codeWithOutput], 0, 'code')).toEqual({ kind: 'set-source' });
  });

  it('flags attachments dropped by a change to code', () => {
    expect(plan([markdownWithImage], 0, 'code')).toEqual({
      kind: 'change-type',
      discards: ['attachments']
    });
  });

  it('flags outputs dropped by a change to markdown', () => {
    expect(plan([codeWithOutput], 0, 'markdown')).toEqual({
      kind: 'change-type',
      discards: ['outputs']
    });
  });

  it('changes type without a prompt when nothing would be lost', () => {
    expect(plan([{ cell_type: 'code', outputs: [] }], 0, 'markdown')).toEqual({
      kind: 'change-type',
      discards: []
    });
    expect(
      plan([{ cell_type: 'markdown', attachments: {} }], 0, 'code')
    ).toEqual({ kind: 'change-type', discards: [] });
  });

  it.each([[-1], [1], [0.5], [null], [undefined], ['0']])(
    'rejects cell index %p without reading the cell',
    cellIndex => {
      const getCell = jest.fn();
      const result = planCellTypeAndSourceEdit(
        1,
        cellIndex,
        'code',
        'x',
        getCell
      );
      expect(result.kind).toBe('invalid');
      expect(getCell).not.toHaveBeenCalled();
    }
  );

  it('rejects an unknown cell type or a non-string source', () => {
    expect(plan([codeWithOutput], 0, 'raw').kind).toBe('invalid');
    expect(plan([codeWithOutput], 0, 'code', 42).kind).toBe('invalid');
  });
});
