// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

export const NO_KERNEL_ERROR =
  'Error: the notebook has no kernel, so the cell was not run. Ask the user to select a kernel.';

export const CELL_REMOVED_ERROR =
  'Error: the cell was deleted before it could run. No cell was run.';

export interface IKernelSession {
  readonly hasNoKernel: boolean;
  // Resolves once the session has checked the server for an existing
  // session and started its kernel, if it could.
  initialize(): Promise<unknown>;
  // Resolves to whether the user has to pick a kernel.
  startKernel(): Promise<boolean>;
}

export function runCellIndexError(
  cellIndex: unknown,
  cellCount: number
): string | null {
  if (
    typeof cellIndex === 'number' &&
    Number.isInteger(cellIndex) &&
    cellIndex >= 0 &&
    cellIndex < cellCount
  ) {
    return null;
  }
  if (cellCount === 0) {
    return 'Error: the notebook has no cells. No cell was run.';
  }
  return `Error: cell_index must be an integer from 0 to ${cellCount - 1}, not ${String(cellIndex)}. No cell was run.`;
}

const startingKernels = new WeakMap<IKernelSession, Promise<unknown>>();

/**
 * Run one cell for the agent, first starting the notebook's kernel if it
 * has none.
 *
 * JupyterLab's cell executor would otherwise either open a kernel picker,
 * which can outlive the agent's request, or, with no dialogs, clear the
 * cell and report success. The kernel is started as Shift+Enter would
 * start it, from the notebook's kernelspec or the default. When that is
 * not possible without asking the user, nothing is run and the agent is
 * told why. Parallel runs in the same notebook share one start, so one
 * cannot restart the kernel under another.
 *
 * Waiting for the kernel can take a while, so the cell is found again by
 * identity before it runs: an insert or delete in the meantime shifts the
 * indices.
 */
export async function runCellWithKernel<TCell, T>(
  session: IKernelSession,
  cells: () => readonly TCell[],
  cellIndex: unknown,
  isCodeCell: (cell: TCell) => boolean,
  run: (index: number) => Promise<T>
): Promise<T | string> {
  const indexError = runCellIndexError(cellIndex, cells().length);
  if (indexError) {
    return indexError;
  }
  const cell = cells()[cellIndex as number];
  if (isCodeCell(cell) && session.hasNoKernel) {
    // While the session is still looking for an existing one on the
    // server, it has no kernel yet, and starting one would replace it.
    await session.initialize();
    if (session.hasNoKernel) {
      let starting = startingKernels.get(session);
      if (!starting) {
        starting = session
          .startKernel()
          .catch(() => true)
          .finally(() => startingKernels.delete(session));
        startingKernels.set(session, starting);
      }
      await starting;
      if (session.hasNoKernel) {
        return NO_KERNEL_ERROR;
      }
    }
  }
  const index = cells().indexOf(cell);
  if (index === -1) {
    return CELL_REMOVED_ERROR;
  }
  return run(index);
}
