// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import {
  cellDeleteProtectionError,
  cellEditProtectionError,
  isCellDeletable,
  isCellEditable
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

describe('cellEditProtectionError', () => {
  it('allows editing an unlocked cell', () => {
    expect(cellEditProtectionError(0, {}, false)).toBeNull();
    expect(cellEditProtectionError(0, {}, true)).toBeNull();
  });

  it.each([false, true])(
    'refuses a read-only cell (type change: %p)',
    changesType => {
      expect(cellEditProtectionError(2, { editable: false }, changesType)).toBe(
        'Error: cell 2 is read-only (its metadata has "editable": false), so it was left unchanged. Ask the user to make it editable first.'
      );
    }
  );

  it('allows a same-type edit of an undeletable cell', () => {
    expect(cellEditProtectionError(1, { deletable: false }, false)).toBeNull();
  });

  it('refuses a type change of an undeletable cell', () => {
    expect(cellEditProtectionError(1, { deletable: false }, true)).toMatch(
      /^Error: cell 1 is protected from deletion .*changing its type would replace it/
    );
  });
});

describe('cellDeleteProtectionError', () => {
  it('allows deleting an unlocked or merely read-only cell', () => {
    expect(cellDeleteProtectionError(0, {})).toBeNull();
    expect(cellDeleteProtectionError(0, { editable: false })).toBeNull();
  });

  it('refuses an undeletable cell', () => {
    expect(cellDeleteProtectionError(3, { deletable: false })).toBe(
      'Error: cell 3 is protected from deletion (its metadata has "deletable": false), so it was not deleted. Ask the user to delete it or remove the protection.'
    );
  });
});
