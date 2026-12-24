import {
  CELL_REMOVED_ERROR,
  NO_KERNEL_ERROR,
  runCellIndexError,
  runCellWithKernel
} from '../../src/run-cell-kernel';

interface IFakeCell {
  id: string;
  type: 'code' | 'markdown';
}

// Modeled on SessionContext in @jupyterlab/apputils 4.3.5: startKernel
// never rejects, and resolves true when it could not start a kernel.
function fakeSession(hasNoKernel: boolean, startSucceeds: boolean) {
  const session = {
    hasNoKernel,
    initialize: jest.fn(() => Promise.resolve(false)),
    startKernel: jest.fn(async () => {
      await Promise.resolve();
      if (startSucceeds) {
        session.hasNoKernel = false;
      }
      return !startSucceeds;
    })
  };
  return session;
}

function cellsOf(...types: Array<'code' | 'markdown'>): IFakeCell[] {
  return types.map((type, i) => ({ id: `c${i}`, type }));
}

const isCode = (cell: IFakeCell) => cell.type === 'code';

describe('runCellWithKernel', () => {
  it('runs a code cell in a notebook that has a kernel', async () => {
    const session = fakeSession(false, true);
    const cells = cellsOf('code', 'code');
    const run = jest.fn(async (_index: number) => true);

    await expect(
      runCellWithKernel(session, () => cells, 1, isCode, run)
    ).resolves.toBe(true);
    expect(session.startKernel).not.toHaveBeenCalled();
    expect(run).toHaveBeenCalledWith(1);
  });

  it('starts the kernel without a dialog, then runs', async () => {
    const session = fakeSession(true, true);
    const cells = cellsOf('code');
    const run = jest.fn(async (_index: number) => true);

    await expect(
      runCellWithKernel(session, () => cells, 0, isCode, run)
    ).resolves.toBe(true);
    expect(session.startKernel).toHaveBeenCalledTimes(1);
    expect(run).toHaveBeenCalledWith(0);
  });

  it('refuses without running when a kernel has to be picked', async () => {
    const session = fakeSession(true, false);
    const cells = cellsOf('code');
    const run = jest.fn(async (_index: number) => true);

    await expect(
      runCellWithKernel(session, () => cells, 0, isCode, run)
    ).resolves.toBe(NO_KERNEL_ERROR);
    expect(run).not.toHaveBeenCalled();
  });

  it('refuses if startKernel rejects (defensive: 4.3.5 never rejects)', async () => {
    const session = {
      hasNoKernel: true,
      initialize: () => Promise.resolve(false),
      startKernel: jest.fn(() => Promise.reject(new Error('no spec')))
    };
    const cells = cellsOf('code');
    const run = jest.fn(async (_index: number) => true);

    await expect(
      runCellWithKernel(session, () => cells, 0, isCode, run)
    ).resolves.toBe(NO_KERNEL_ERROR);
    expect(run).not.toHaveBeenCalled();
  });

  it('runs a markdown cell without a kernel', async () => {
    const session = fakeSession(true, false);
    const cells = cellsOf('markdown');
    const run = jest.fn(async (_index: number) => true);

    await expect(
      runCellWithKernel(session, () => cells, 0, isCode, run)
    ).resolves.toBe(true);
    expect(session.startKernel).not.toHaveBeenCalled();
  });

  it('starts one kernel for parallel runs in the same notebook', async () => {
    const session = fakeSession(true, true);
    const cells = cellsOf('code', 'code');
    const run = jest.fn(async (_index: number) => true);

    await Promise.all([
      runCellWithKernel(session, () => cells, 0, isCode, run),
      runCellWithKernel(session, () => cells, 1, isCode, run)
    ]);
    expect(session.startKernel).toHaveBeenCalledTimes(1);
    expect(run).toHaveBeenCalledTimes(2);
  });

  it('does not report a cell whose kernel stops during the run', async () => {
    const session = fakeSession(false, true);
    const cells = cellsOf('code');
    const run = jest.fn(async (_index: number) => {
      session.hasNoKernel = true;
      return true;
    });

    await expect(
      runCellWithKernel(session, () => cells, 0, isCode, run)
    ).resolves.toBe(true);
  });

  it('waits for the session to finish initializing before starting a kernel', async () => {
    let finishInit!: () => void;
    const session = {
      hasNoKernel: true,
      initialize: jest.fn(
        () =>
          new Promise<boolean>(resolve => {
            finishInit = () => {
              // The server already had a session for this notebook.
              session.hasNoKernel = false;
              resolve(false);
            };
          })
      ),
      startKernel: jest.fn(async () => false)
    };
    const cells = cellsOf('code');
    const run = jest.fn(async (_index: number) => true);

    const result = runCellWithKernel(session, () => cells, 0, isCode, run);
    await Promise.resolve();
    expect(run).not.toHaveBeenCalled();
    finishInit();

    await expect(result).resolves.toBe(true);
    expect(session.startKernel).not.toHaveBeenCalled();
    expect(run).toHaveBeenCalledWith(0);
  });

  it('runs the same cell when a cell is inserted above it during the kernel start', async () => {
    const cells = cellsOf('code', 'code');
    const target = cells[1];
    const session = fakeSession(true, true);
    session.startKernel.mockImplementation(async () => {
      cells.unshift({ id: 'new', type: 'code' });
      session.hasNoKernel = false;
      return false;
    });
    const run = jest.fn(async (index: number) => cells[index]);

    await expect(
      runCellWithKernel(session, () => cells, 1, isCode, run)
    ).resolves.toBe(target);
    expect(run).toHaveBeenCalledWith(2);
  });

  it('refuses when the cell is deleted during the kernel start', async () => {
    const cells = cellsOf('code', 'code');
    const session = fakeSession(true, true);
    session.startKernel.mockImplementation(async () => {
      cells.splice(1, 1);
      session.hasNoKernel = false;
      return false;
    });
    const run = jest.fn(async (_index: number) => true);

    await expect(
      runCellWithKernel(session, () => cells, 1, isCode, run)
    ).resolves.toBe(CELL_REMOVED_ERROR);
    expect(run).not.toHaveBeenCalled();
  });

  it.each([-1, 2, 1.5, undefined, '1'])(
    'refuses index %p without running',
    async cellIndex => {
      const session = fakeSession(true, true);
      const cells = cellsOf('code', 'code');
      const run = jest.fn(async (_index: number) => true);

      const result = await runCellWithKernel(
        session,
        () => cells,
        cellIndex,
        isCode,
        run
      );
      expect(result).toBe(
        `Error: cell_index must be an integer from 0 to 1, not ${String(cellIndex)}. No cell was run.`
      );
      expect(run).not.toHaveBeenCalled();
      expect(session.startKernel).not.toHaveBeenCalled();
    }
  );
});

describe('runCellIndexError', () => {
  it('reports an empty notebook', () => {
    expect(runCellIndexError(0, 0)).toBe(
      'Error: the notebook has no cells. No cell was run.'
    );
  });

  it('accepts an index in range', () => {
    expect(runCellIndexError(0, 1)).toBeNull();
  });
});
