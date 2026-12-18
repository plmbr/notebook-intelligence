// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

export const NO_KERNEL_ERROR =
  'Error: the notebook has no kernel, so the cell was not run. Ask the user to select a kernel.';

export interface IKernelSession {
  readonly hasNoKernel: boolean;
  // Resolves to whether the user has to pick a kernel.
  startKernel(): Promise<boolean>;
}

const startingKernels = new WeakMap<IKernelSession, Promise<unknown>>();

/**
 * Run a cell for the agent, first starting the notebook's default kernel if
 * it has none.
 *
 * JupyterLab's cell executor would otherwise either open a kernel picker,
 * which can outlive the agent's request, or, with no dialogs, clear the
 * cell and report success. When no kernel can be started without asking
 * the user, nothing is run and the agent is told why. Parallel runs in the
 * same notebook share one start, so one cannot restart the kernel under
 * another.
 */
export async function runWithKernel<T>(
  session: IKernelSession,
  isCodeCell: boolean,
  run: () => Promise<T>
): Promise<T | string> {
  if (isCodeCell && session.hasNoKernel) {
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
  return run();
}
