// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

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

  it.each(['edit', 'delete'] as const)(
    '%s refuses an index that names no cell before reading the lock',
    action => {
      const cells = [UNDELETABLE, UNDELETABLE];
      for (const cellIndex of [-1, 2, 1.5, '-1', 'one', undefined]) {
        expect(resolveUnlockedCell(cells, cellIndex, action)).toBe(
          `Error: cell_index must be an integer from 0 to 1, not ${String(cellIndex)}.`
        );
      }
      expect(resolveUnlockedCell([], 0, action)).toBe(
        'Error: the notebook has no cells.'
      );
    }
  );

  it('refuses to edit a read-only cell', () => {
    expect(resolveUnlockedCell([UNLOCKED, READ_ONLY], 1, 'edit')).toBe(
      'Error: cell 1 is read-only (its metadata has "editable": false), so it was left unchanged. Ask the user to make it editable first.'
    );
  });

  it('refuses to edit an undeletable cell, since the edit replaces it', () => {
    expect(resolveUnlockedCell([UNDELETABLE], 0, 'edit')).toMatch(
      /^Error: cell 0 is protected from deletion .*editing it would replace it/
    );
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
