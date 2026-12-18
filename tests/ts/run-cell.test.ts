// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { runCellIndexError, runSingleCell } from '../../src/run-cell';

type FakeCell = { id: string; type: 'code' | 'markdown' };

// Models the JupyterLab behavior behind #556: run() executes every
// selected cell plus the active one, and setting activeCellIndex to the
// cell that is already active keeps the selection.
class FakeNotebook {
  widgets: FakeCell[];
  selected = new Set<number>();
  private _active = 0;
  executed: string[] = [];
  private _listeners: Array<(cell: FakeCell) => void> = [];

  constructor(types: Array<'code' | 'markdown'>, active = 0) {
    this.widgets = types.map((type, i) => ({ id: `c${i}`, type }));
    this._active = active;
  }
  get activeCellIndex(): number {
    return this._active;
  }
  set activeCellIndex(index: number) {
    if (index !== this._active) {
      this.selected.clear();
    }
    this._active = Math.min(index, this.widgets.length - 1);
  }
  deselectAll(): void {
    this.selected.clear();
  }
  execute(cells: readonly FakeCell[], kernelRuns = true): boolean {
    for (const cell of cells) {
      if (cell.type === 'code' && kernelRuns) {
        this._listeners.forEach(listener => listener(cell));
      }
      this.executed.push(cell.id);
    }
    return true;
  }
  run(): Promise<boolean> {
    const cells = this.widgets.filter(
      (_, i) => i === this._active || this.selected.has(i)
    );
    return Promise.resolve(this.execute(cells));
  }
  onExecutionScheduled = (listener: (cell: FakeCell) => void) => {
    this._listeners.push(listener);
    return () => {
      this._listeners = this._listeners.filter(l => l !== listener);
    };
  };
}

const actionsFor = (
  nb: FakeNotebook,
  runCells?: (cells: readonly FakeCell[]) => Promise<boolean>
) => ({
  runCells: runCells
    ? (_nb: FakeNotebook, cells: readonly FakeCell[]) => runCells(cells)
    : undefined,
  run: () => nb.run(),
  isCodeCell: (cell: FakeCell) => cell.type === 'code',
  onExecutionScheduled: nb.onExecutionScheduled
});

describe('runCellIndexError', () => {
  it('accepts every index inside the notebook, including 0', () => {
    expect(runCellIndexError(0, 2)).toBeNull();
    expect(runCellIndexError(1, 2)).toBeNull();
  });

  it.each([[2], [9], [-1], [0.5], [null], [undefined], ['1'], [NaN]])(
    'rejects %p in a two-cell notebook (#556)',
    cellIndex => {
      expect(runCellIndexError(cellIndex, 2)).toBe(
        `Error: cell_index must be an integer from 0 to 1, not ${String(cellIndex)}. No cell was run.`
      );
    }
  );
});

describe('runSingleCell', () => {
  it('passes only the requested cell to runCells', async () => {
    const nb = new FakeNotebook(['code', 'code']);
    nb.selected = new Set([0, 1]);

    const result = await runSingleCell<FakeNotebook, FakeCell>(
      nb,
      0,
      actionsFor(nb, cells => Promise.resolve(nb.execute(cells)))
    );

    expect(nb.executed).toEqual(['c0']);
    expect(nb.selected).toEqual(new Set([0, 1]));
    expect(result).toEqual({ cellIndex: 0, status: 'ok' });
  });

  it('runs only the active cell through run() when both are selected', async () => {
    // Without deselecting, run() would execute c0 and c1 here.
    const nb = new FakeNotebook(['code', 'code'], 0);
    nb.selected = new Set([0, 1]);

    await runSingleCell<FakeNotebook, FakeCell>(nb, 0, actionsFor(nb));

    expect(nb.executed).toEqual(['c0']);
  });

  it('reports a code cell the kernel never received as not run', async () => {
    const nb = new FakeNotebook(['code']);
    const result = await runSingleCell<FakeNotebook, FakeCell>(
      nb,
      0,
      actionsFor(nb, cells => Promise.resolve(nb.execute(cells, false)))
    );
    expect(result).toEqual({ cellIndex: 0, status: 'not-run' });
  });

  it('reports a cell that ran and raised as an error', async () => {
    const nb = new FakeNotebook(['code']);
    const result = await runSingleCell<FakeNotebook, FakeCell>(
      nb,
      0,
      actionsFor(nb, cells => {
        nb.execute(cells);
        return Promise.resolve(false);
      })
    );
    expect(result).toEqual({ cellIndex: 0, status: 'error' });
  });

  it('treats a rendered markdown cell as run', async () => {
    const nb = new FakeNotebook(['markdown']);
    const result = await runSingleCell<FakeNotebook, FakeCell>(
      nb,
      0,
      actionsFor(nb)
    );
    expect(result).toEqual({ cellIndex: 0, status: 'ok' });
  });
});
