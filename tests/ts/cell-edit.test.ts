// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import {
  ICellJSON,
  IEditableCell,
  IEditableNotebookModel,
  applyCellTypeAndSourceEdit,
  buildReplacementCell
} from '../../src/cell-edit';

class FakeCell implements IEditableCell {
  constructor(public json: ICellJSON & { source?: string }) {}
  get cell_type(): string {
    return this.json.cell_type;
  }
  setSource(source: string): void {
    this.json = { ...this.json, source };
  }
  toJSON(): ICellJSON {
    return JSON.parse(JSON.stringify(this.json));
  }
}

class FakeNotebook implements IEditableNotebookModel {
  cells: FakeCell[];
  transactions = 0;
  inTransaction = false;
  isPendingInput?: (index: number) => boolean;
  constructor(cells: Array<ICellJSON & { source?: string }>) {
    this.cells = cells.map(c => new FakeCell(c));
  }
  transact(fn: () => void): void {
    this.transactions += 1;
    this.inTransaction = true;
    try {
      fn();
    } finally {
      this.inTransaction = false;
    }
  }
  deleteCell(index: number): void {
    expect(this.inTransaction).toBe(true);
    this.cells.splice(index, 1);
  }
  insertCell(index: number, cell: Record<string, unknown>): void {
    expect(this.inTransaction).toBe(true);
    this.cells.splice(index, 0, new FakeCell(cell as unknown as ICellJSON));
  }
}

const imageCell = () => ({
  id: 'cell-a',
  cell_type: 'markdown',
  source: '![Original caption](attachment:plot.png)',
  metadata: { tags: ['figure'] },
  attachments: { 'plot.png': { 'image/png': 'iVBORw0KGgo=' } }
});
const codeWithOutput = () => ({
  id: 'cell-b',
  cell_type: 'code',
  source: 'print(1)',
  metadata: { trusted: true },
  outputs: [{ output_type: 'stream', name: 'stdout', text: '1\n' }]
});

describe('applyCellTypeAndSourceEdit', () => {
  it('keeps the cell, its id and its attachments on a caption edit (#557)', () => {
    const nb = new FakeNotebook([imageCell()]);
    const original = nb.cells[0];

    const result = applyCellTypeAndSourceEdit(
      nb,
      0,
      'markdown',
      '![New caption](attachment:plot.png)'
    );

    expect(result).toBe('Updated the source of cell 0.');
    expect(nb.cells[0]).toBe(original);
    expect(nb.cells[0].json).toEqual({
      ...imageCell(),
      source: '![New caption](attachment:plot.png)'
    });
    expect(nb.transactions).toBe(0);
  });

  it('keeps outputs on a code edit and says they are stale', () => {
    const nb = new FakeNotebook([codeWithOutput()]);

    const result = applyCellTypeAndSourceEdit(nb, 0, 'code', 'print(2)');

    expect(result).toMatch(/outputs are from before the edit/);
    expect(nb.cells[0].json.outputs).toEqual(codeWithOutput().outputs);
    expect(nb.cells[0].json.id).toBe('cell-b');
  });

  it('edits a raw cell in place', () => {
    const nb = new FakeNotebook([{ id: 'r', cell_type: 'raw', source: 'x' }]);
    expect(applyCellTypeAndSourceEdit(nb, 0, 'raw', 'y')).toBe(
      'Updated the source of cell 0.'
    );
  });

  it('refuses to turn a cell with attachments into code', () => {
    const nb = new FakeNotebook([imageCell()]);
    const before = JSON.parse(JSON.stringify(nb.cells[0].json));

    const result = applyCellTypeAndSourceEdit(nb, 0, 'code', 'x = 1');

    expect(result).toMatch(
      /^Error: changing cell 0 to code would remove its attachments/
    );
    expect(nb.cells[0].json).toEqual(before);
  });

  it('drops outputs on a change to markdown and says so', () => {
    const nb = new FakeNotebook([codeWithOutput()]);

    const result = applyCellTypeAndSourceEdit(nb, 0, 'markdown', '# Notes');

    expect(result).toBe(
      'Changed cell 0 to markdown and updated its source. Its outputs were removed.'
    );
    expect(nb.cells[0].json).toEqual({
      id: 'cell-b',
      cell_type: 'markdown',
      metadata: {},
      source: '# Notes'
    });
  });

  it('refuses a type change while the cell waits for input', () => {
    const nb = new FakeNotebook([codeWithOutput()]);
    nb.isPendingInput = () => true;

    expect(applyCellTypeAndSourceEdit(nb, 0, 'markdown', '# x')).toMatch(
      /^Error: cell 0 is waiting for input/
    );
    expect(nb.cells[0].json.cell_type).toBe('code');
    // A same-type edit does not replace the cell, so it is still allowed.
    expect(applyCellTypeAndSourceEdit(nb, 0, 'code', 'y')).toMatch(
      /^Updated the source/
    );
  });

  it('validates arguments before the pending-input check', () => {
    const nb = new FakeNotebook([codeWithOutput()]);
    nb.isPendingInput = () => true;
    expect(applyCellTypeAndSourceEdit(nb, 0, 'Markdown', 'x')).toMatch(
      /^Error: cell_type/
    );
  });

  it('changes type in one transaction, keeping id and metadata', () => {
    const nb = new FakeNotebook([
      {
        id: 'cell-c',
        cell_type: 'code',
        source: 'x = 1',
        metadata: { trusted: true, tags: ['setup'] },
        outputs: []
      }
    ]);

    const result = applyCellTypeAndSourceEdit(nb, 0, 'markdown', '# Setup');

    expect(result).toBe('Changed cell 0 to markdown and updated its source.');
    expect(nb.transactions).toBe(1);
    expect(nb.cells[0].json).toEqual({
      id: 'cell-c',
      cell_type: 'markdown',
      source: '# Setup',
      metadata: { tags: ['setup'] }
    });
  });

  it.each([[-1], [1], [0.5], [null], [undefined], ['0']])(
    'leaves the notebook alone for cell index %p',
    cellIndex => {
      const nb = new FakeNotebook([codeWithOutput()]);
      const result = applyCellTypeAndSourceEdit(nb, cellIndex, 'code', 'y');
      expect(result).toMatch(
        /^Error: cell_index must be an integer from 0 to 0/
      );
      expect(nb.cells[0].json.source).toBe('print(1)');
    }
  );

  it('rejects an unknown cell type or a non-string source', () => {
    const nb = new FakeNotebook([codeWithOutput()]);
    expect(applyCellTypeAndSourceEdit(nb, 0, 'heading', 'y')).toMatch(
      /^Error: cell_type/
    );
    expect(applyCellTypeAndSourceEdit(nb, 0, 'code', 42)).toMatch(
      /^Error: source/
    );
    expect(nb.cells[0].json.source).toBe('print(1)');
  });
});

describe('buildReplacementCell', () => {
  it('carries attachments to a raw or markdown cell and marks code trusted', () => {
    const raw = imageCell();
    expect(buildReplacementCell(raw, 'raw', 's')).toEqual({
      id: 'cell-a',
      cell_type: 'raw',
      metadata: { tags: ['figure'] },
      source: 's',
      attachments: raw.attachments
    });
    expect(
      buildReplacementCell({ id: 'r', cell_type: 'raw' }, 'code', 's')
    ).toEqual({
      id: 'r',
      cell_type: 'code',
      metadata: { trusted: true },
      source: 's'
    });
  });
});
