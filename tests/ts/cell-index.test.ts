// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { resolveCellIndex } from '../../src/cell-index';

describe('resolveCellIndex', () => {
  it('returns every existing cell index', () => {
    expect(resolveCellIndex(0, 2)).toBe(0);
    expect(resolveCellIndex(1, 2)).toBe(1);
  });

  it('accepts an integral float and a decimal string', () => {
    expect(resolveCellIndex(1.0, 2)).toBe(1);
    expect(resolveCellIndex('1', 2)).toBe(1);
    expect(resolveCellIndex(' 0 ', 2)).toBe(0);
  });

  it.each([
    [2, '2'],
    [9, '9'],
    [-1, '-1'],
    [1.5, '1.5'],
    [NaN, 'NaN'],
    [null, 'null'],
    [undefined, 'undefined'],
    ['2', '"2"'],
    ['-1', '"-1"'],
    ['1.0', '"1.0"'],
    ['1e0', '"1e0"'],
    ['', '""'],
    ['one', '"one"'],
    [true, 'true'],
    [[1], '[1]']
  ])('rejects %p for a 2-cell notebook', (cellIndex, shown) => {
    expect(resolveCellIndex(cellIndex, 2)).toBe(
      `Error: cell_index must be an integer from 0 to 1, not ${shown}.`
    );
  });

  it('says when the notebook has no cells', () => {
    expect(resolveCellIndex(0, 0)).toBe('Error: the notebook has no cells.');
  });

  it('appends the outcome', () => {
    expect(resolveCellIndex(5, 2, { outcome: 'No cell was deleted.' })).toBe(
      'Error: cell_index must be an integer from 0 to 1, not 5. No cell was deleted.'
    );
  });

  describe('forInsert', () => {
    it('accepts 0 through the cell count', () => {
      expect(resolveCellIndex(0, 2, { forInsert: true })).toBe(0);
      expect(resolveCellIndex(2, 2, { forInsert: true })).toBe(2);
      expect(resolveCellIndex('2', 2, { forInsert: true })).toBe(2);
      expect(resolveCellIndex(0, 0, { forInsert: true })).toBe(0);
    });

    it('rejects an index past the end', () => {
      expect(
        resolveCellIndex(3, 2, {
          forInsert: true,
          outcome: 'No cell was inserted.'
        })
      ).toBe(
        'Error: cell_index must be an integer from 0 to 2, not 3. No cell was inserted.'
      );
      expect(resolveCellIndex(-1, 0, { forInsert: true })).toBe(
        'Error: cell_index must be an integer from 0 to 0, not -1.'
      );
    });
  });
});
