// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { applyCellTypeAndSourceEdit } from '../../src/cell-edit';
import { resolveCellIndex } from '../../src/cell-index';
import {
  isCellDeletable,
  isCellEditable,
  resolveUnlockedCell
} from '../../src/cell-protection';

describe('isCellEditable / isCellDeletable', () => {
  it('treats a missing key or missing metadata as unlocked', () => {
    expect(isCellEditable({})).toBe(true);
    expect(isCellEditable(undefined)).toBe(true);
    expect(isCellDeletable({})).toBe(true);
    expect(isCellDeletable(undefined)).toBe(true);
  });

  it('locks only on exactly false, as JupyterLab does', () => {
    expect(isCellEditable({ editable: false })).toBe(false);
    expect(isCellDeletable({ deletable: false })).toBe(false);
    expect(isCellEditable({ editable: true })).toBe(true);
    expect(isCellDeletable({ deletable: true })).toBe(true);
    expect(isCellEditable({ editable: 'false' })).toBe(true);
    expect(isCellDeletable({ deletable: 0 })).toBe(true);
  });
});

const READ_ONLY = { metadata: { editable: false } };
const UNDELETABLE = { metadata: { deletable: false } };
const UNLOCKED = { metadata: {} };

describe('resolveUnlockedCell', () => {
  it.each(['edit', 'delete'] as const)(
    '%s returns an unlocked cell',
    action => {
      expect(resolveUnlockedCell([UNLOCKED, {}], 1, action)).toBe(1);
      expect(resolveUnlockedCell([UNLOCKED, {}], '1', action)).toBe(1);
    }
  );

  it.each([
    ['edit', 'The cell was left unchanged.'],
    ['delete', 'No cell was deleted.']
  ] as const)(
    '%s refuses an index that names no cell before reading the lock',
    (action, outcome) => {
      const cells = [UNDELETABLE, UNDELETABLE, READ_ONLY];
      for (const cellIndex of [-1, 3, 1.5, '-1', 'one', undefined]) {
        // The same check and wording as the other index-based tools (#561).
        expect(resolveUnlockedCell(cells, cellIndex, action)).toBe(
          resolveCellIndex(cellIndex, 3, { outcome })
        );
      }
      expect(resolveUnlockedCell(cells, -1, action)).toBe(
        `Error: cell_index must be an integer from 0 to 2, not -1. ${outcome}`
      );
      expect(resolveUnlockedCell([], 0, action)).toBe(
        `Error: the notebook has no cells. ${outcome}`
      );
    }
  );

  it('refuses to edit a read-only cell', () => {
    expect(resolveUnlockedCell([UNLOCKED, READ_ONLY], 1, 'edit')).toBe(
      'Error: cell 1 is read-only (its metadata has "editable": false), so it was left unchanged. Ask the user to make it editable first.'
    );
  });

  it('allows editing an undeletable cell', () => {
    expect(resolveUnlockedCell([UNDELETABLE], 0, 'edit')).toBe(0);
  });

  it('allows deleting a cell that is only read-only', () => {
    expect(resolveUnlockedCell([READ_ONLY], 0, 'delete')).toBe(0);
  });

  it('refuses to delete an undeletable cell', () => {
    expect(resolveUnlockedCell([UNLOCKED, UNDELETABLE], 1, 'delete')).toBe(
      'Error: cell 1 is protected from deletion (its metadata has "deletable": false), so it was not deleted. Ask the user to delete it or remove the protection.'
    );
  });
});

describe('applyCellTypeAndSourceEdit on locked cells', () => {
  function makeCell(cellType: string, metadata: Record<string, unknown>) {
    const cell = {
      id: `${cellType}-cell`,
      cell_type: cellType,
      metadata,
      source: 'old',
      setSource(source: string) {
        cell.source = source;
      },
      toJSON() {
        return {
          id: cell.id,
          cell_type: cell.cell_type,
          metadata: cell.metadata
        };
      }
    };
    return cell;
  }

  function makeModel(cell: ReturnType<typeof makeCell>) {
    const cells: Array<Record<string, unknown>> = [cell];
    return {
      cells: cells as unknown as ReturnType<typeof makeCell>[],
      transact: jest.fn((fn: () => void) => fn()),
      deleteCell: jest.fn((index: number) => {
        cells.splice(index, 1);
      }),
      insertCell: jest.fn((index: number, value: Record<string, unknown>) => {
        cells.splice(index, 0, value);
      })
    };
  }

  // nbgrader's LockCells marks solution cells this way.
  const SOLUTION = { deletable: false, nbgrader: { solution: true } };

  it('edits a same-type undeletable cell in place', () => {
    const cell = makeCell('code', SOLUTION);
    const model = makeModel(cell);
    expect(applyCellTypeAndSourceEdit(model, 0, 'code', 'answer')).toBe(
      'Updated the source of cell 0.'
    );
    expect(model.cells[0]).toBe(cell);
    expect(cell.id).toBe('code-cell');
    expect(cell.source).toBe('answer');
    expect(cell.metadata).toBe(SOLUTION);
    expect(model.deleteCell).not.toHaveBeenCalled();
    expect(model.insertCell).not.toHaveBeenCalled();
  });

  it('refuses a type change of an undeletable cell', () => {
    const cell = makeCell('code', SOLUTION);
    const model = makeModel(cell);
    expect(applyCellTypeAndSourceEdit(model, 0, 'markdown', 'x')).toMatch(
      /^Error: cell 0 is protected from deletion .*changing its type would replace it/
    );
    expect(model.cells[0]).toBe(cell);
    expect(cell.source).toBe('old');
    expect(model.deleteCell).not.toHaveBeenCalled();
  });

  it.each(['code', 'markdown'])(
    'refuses a read-only cell (new type %s)',
    cellType => {
      const cell = makeCell('code', { editable: false });
      const model = makeModel(cell);
      expect(applyCellTypeAndSourceEdit(model, 0, cellType, 'x')).toBe(
        'Error: cell 0 is read-only (its metadata has "editable": false), so it was left unchanged. Ask the user to make it editable first.'
      );
      expect(cell.source).toBe('old');
      expect(model.deleteCell).not.toHaveBeenCalled();
    }
  );

  it('replaces an unlocked cell on a type change, keeping its metadata', () => {
    const metadata = { tags: ['a'] };
    const model = makeModel(makeCell('code', metadata));
    expect(applyCellTypeAndSourceEdit(model, 0, 'markdown', 'x')).toBe(
      'Changed cell 0 to markdown and updated its source.'
    );
    expect(model.deleteCell).toHaveBeenCalledWith(0);
    expect(model.insertCell).toHaveBeenCalledWith(0, {
      id: 'code-cell',
      cell_type: 'markdown',
      metadata,
      source: 'x'
    });
  });

  it('refuses an index that names no cell without touching a locked model', () => {
    const model = makeModel(makeCell('code', { editable: false }));
    expect(applyCellTypeAndSourceEdit(model, -1, 'code', 'x')).toMatch(
      /^Error: cell_index must be an integer from 0 to 0, not -1\./
    );
    expect(model.deleteCell).not.toHaveBeenCalled();
  });
});
