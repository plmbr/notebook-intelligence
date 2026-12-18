// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { runCellIndexError, runSingleCell } from '../../src/run-cell';

type FakeCell = { id: string };

function fakeNotebook(count: number, activeCellIndex = 0) {
  return {
    widgets: Array.from({ length: count }, (_, i) => ({ id: `c${i}` })),
    activeCellIndex,
    deselectAll: jest.fn()
  };
}

describe('runCellIndexError', () => {
  it('accepts every index inside the notebook, including 0', () => {
    expect(runCellIndexError(0, 2)).toBeNull();
    expect(runCellIndexError(1, 2)).toBeNull();
  });

  it.each([[2], [9], [-1], [0.5], [null], [undefined], ['1'], [NaN]])(
    'rejects %p in a two-cell notebook (#556)',
    cellIndex => {
      expect(runCellIndexError(cellIndex, 2)).toMatch(/No cell was run/);
    }
  );
});

describe('runSingleCell', () => {
  it('passes only the requested cell to runCells', async () => {
    const notebook = fakeNotebook(2, 0);
    const runCells = jest.fn().mockResolvedValue(true);
    const run = jest.fn();

    const result = await runSingleCell<typeof notebook, FakeCell>(notebook, 0, {
      runCells,
      run
    });

    expect(runCells).toHaveBeenCalledWith(notebook, [notebook.widgets[0]]);
    expect(run).not.toHaveBeenCalled();
    expect(notebook.deselectAll).not.toHaveBeenCalled();
    expect(result).toEqual({ cellIndex: 0, status: 'ok' });
  });

  it('clears the selection before the run() fallback', async () => {
    const notebook = fakeNotebook(2, 0);
    const order: string[] = [];
    notebook.deselectAll.mockImplementation(() => order.push('deselect'));
    const run = jest.fn().mockImplementation(async () => {
      order.push(`run@${notebook.activeCellIndex}`);
      return true;
    });

    await runSingleCell<typeof notebook, FakeCell>(notebook, 1, { run });

    expect(order).toEqual(['deselect', 'run@1']);
  });

  it('reports a failed run as an error status', async () => {
    const notebook = fakeNotebook(1);
    const result = await runSingleCell<typeof notebook, FakeCell>(notebook, 0, {
      runCells: jest.fn().mockResolvedValue(false),
      run: jest.fn()
    });
    expect(result).toEqual({ cellIndex: 0, status: 'error' });
  });
});
