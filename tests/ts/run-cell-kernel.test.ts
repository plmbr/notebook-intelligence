import { NO_KERNEL_ERROR, runWithKernel } from '../../src/run-cell-kernel';

function fakeSession(hasNoKernel: boolean, startSucceeds: boolean) {
  const session = {
    hasNoKernel,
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

describe('runWithKernel', () => {
  it('runs a code cell in a notebook that has a kernel', async () => {
    const session = fakeSession(false, true);
    const run = jest.fn(async () => true);

    await expect(runWithKernel(session, true, run)).resolves.toBe(true);
    expect(session.startKernel).not.toHaveBeenCalled();
    expect(run).toHaveBeenCalledTimes(1);
  });

  it('starts the default kernel without a dialog, then runs', async () => {
    const session = fakeSession(true, true);
    const run = jest.fn(async () => true);

    await expect(runWithKernel(session, true, run)).resolves.toBe(true);
    expect(session.startKernel).toHaveBeenCalledTimes(1);
    expect(run).toHaveBeenCalledTimes(1);
  });

  it('refuses without running when a kernel has to be picked', async () => {
    const session = fakeSession(true, false);
    const run = jest.fn(async () => true);

    await expect(runWithKernel(session, true, run)).resolves.toBe(
      NO_KERNEL_ERROR
    );
    expect(run).not.toHaveBeenCalled();
  });

  it('refuses without running when starting the kernel fails', async () => {
    const session = {
      hasNoKernel: true,
      startKernel: jest.fn(() => Promise.reject(new Error('no spec')))
    };
    const run = jest.fn(async () => true);

    await expect(runWithKernel(session, true, run)).resolves.toBe(
      NO_KERNEL_ERROR
    );
    expect(run).not.toHaveBeenCalled();
  });

  it('runs a markdown cell without a kernel', async () => {
    const session = fakeSession(true, false);
    const run = jest.fn(async () => true);

    await expect(runWithKernel(session, false, run)).resolves.toBe(true);
    expect(session.startKernel).not.toHaveBeenCalled();
  });

  it('starts one kernel for parallel runs in the same notebook', async () => {
    const session = fakeSession(true, true);
    const run = jest.fn(async () => true);

    await Promise.all([
      runWithKernel(session, true, run),
      runWithKernel(session, true, run)
    ]);
    expect(session.startKernel).toHaveBeenCalledTimes(1);
    expect(run).toHaveBeenCalledTimes(2);
  });

  it('does not report a cell whose kernel stops during the run', async () => {
    const session = fakeSession(false, true);
    const run = jest.fn(async () => {
      session.hasNoKernel = true;
      return true;
    });

    await expect(runWithKernel(session, true, run)).resolves.toBe(true);
  });
});
