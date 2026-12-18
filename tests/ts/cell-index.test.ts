// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { cellIndexError } from '../../src/cell-index';

describe('cellIndexError', () => {
  it('accepts every existing cell', () => {
    expect(cellIndexError(0, 2)).toBeNull();
    expect(cellIndexError(1, 2)).toBeNull();
  });

  it.each([2, 9, -1, 1.5, NaN, '1', null, undefined])(
    'rejects %p for a 2-cell notebook',
    cellIndex => {
      expect(cellIndexError(cellIndex, 2)).toBe(
        `Error: cell_index must be an integer from 0 to 1, not ${String(cellIndex)}.`
      );
    }
  );

  it('says when the notebook has no cells', () => {
    expect(cellIndexError(0, 0)).toBe('Error: the notebook has no cells.');
  });

  it('appends the outcome', () => {
    expect(cellIndexError(5, 2, { outcome: 'No cell was deleted.' })).toBe(
      'Error: cell_index must be an integer from 0 to 1, not 5. No cell was deleted.'
    );
  });

  describe('forInsert', () => {
    it('accepts 0 through the cell count', () => {
      expect(cellIndexError(0, 2, { forInsert: true })).toBeNull();
      expect(cellIndexError(2, 2, { forInsert: true })).toBeNull();
      expect(cellIndexError(0, 0, { forInsert: true })).toBeNull();
    });

    it('rejects an index past the end', () => {
      expect(
        cellIndexError(3, 2, {
          forInsert: true,
          outcome: 'No cell was inserted.'
        })
      ).toBe(
        'Error: cell_index must be an integer from 0 to 2, not 3. No cell was inserted.'
      );
      expect(cellIndexError(-1, 0, { forInsert: true })).toBe(
        'Error: cell_index must be an integer from 0 to 0, not -1.'
      );
    });
  });
});
