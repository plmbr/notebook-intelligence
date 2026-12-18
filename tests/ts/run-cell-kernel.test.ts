import { runCellKernelError } from '../../src/run-cell-kernel';

describe('runCellKernelError', () => {
  it('reports a code cell left without a kernel', () => {
    expect(runCellKernelError({ isCodeCell: true, hasNoKernel: true })).toBe(
      'Error: the notebook has no kernel; ask the user to select one.'
    );
  });

  it('accepts a code cell that has a kernel', () => {
    expect(
      runCellKernelError({ isCodeCell: true, hasNoKernel: false })
    ).toBeNull();
  });

  it('accepts a markdown cell, which needs no kernel', () => {
    expect(
      runCellKernelError({ isCodeCell: false, hasNoKernel: true })
    ).toBeNull();
  });
});
