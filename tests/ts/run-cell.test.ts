// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { runSingleCell } from '../../src/run-cell';
import { runCellIndexError } from '../../src/run-cell-kernel';

type FakeCell = {
  id: string;
  type: 'code' | 'markdown';
  executionCount: number | null;
};

// Models the JupyterLab behavior behind #556: run() executes every
// selected cell plus the active one, and the activeCellIndex setter clamps
// the index but never clears the selection.
class FakeNotebook {
  widgets: FakeCell[];
  selected = new Set<number>();
  private _active = 0;
  executed: string[] = [];
  private _listeners: Array<(cell: FakeCell) => void> = [];

  constructor(types: Array<'code' | 'markdown'>, active = 0) {
    this.widgets = types.map((type, i) => ({
      id: `c${i}`,
      type,
      executionCount: null
    }));
    this._active = active;
  }
  get activeCellIndex(): number {
    return this._active;
  }
  set activeCellIndex(index: number) {
    this._active = Math.max(0, Math.min(index, this.widgets.length - 1));
  }
  deselectAll(): void {
    this.selected.clear();
  }
  execute(cells: readonly FakeCell[], kernelRuns = true): boolean {
    for (const cell of cells) {
      if (cell.type === 'code' && kernelRuns) {
        this._listeners.forEach(listener => listener(cell));
        cell.executionCount = (cell.executionCount ?? 0) + 1;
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
  executionCount: (cell: FakeCell) => cell.executionCount,
  onExecutionScheduled: nb.onExecutionScheduled
});

describe('runCellIndexError', () => {
  it('accepts every index inside the notebook, including 0', () => {
    expect(runCellIndexError(0, 2)).toBeNull();
    expect(runCellIndexError(1, 2)).toBeNull();
  });

  it('says so when the notebook has no cells', () => {
    expect(runCellIndexError(0, 0)).toBe(
      'Error: the notebook has no cells. No cell was run.'
    );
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

  it.each([
    ['the active cell', 0],
    ['another cell', 2]
  ])(
    'runs only %s through run() while others are selected',
    async (_label, cellIndex) => {
      // Without deselecting, run() would execute every selected cell too.
      const nb = new FakeNotebook(['code', 'code', 'code'], 0);
      nb.selected = new Set([0, 1]);

      await runSingleCell<FakeNotebook, FakeCell>(
        nb,
        cellIndex,
        actionsFor(nb)
      );

      expect(nb.executed).toEqual([`c${cellIndex}`]);
    }
  );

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

  it('counts a new execution count as a run when scheduling is not reported', async () => {
    // A cell executor from another extension may skip executionScheduled.
    const nb = new FakeNotebook(['code']);
    const result = await runSingleCell<FakeNotebook, FakeCell>(
      nb,
      0,
      actionsFor(nb, cells => {
        cells[0].executionCount = 7;
        return Promise.resolve(true);
      })
    );
    expect(result).toEqual({ cellIndex: 0, status: 'ok' });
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
