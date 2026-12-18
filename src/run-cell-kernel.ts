// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// When a notebook has no kernel and none was chosen, JupyterLab's cell
// executor clears the cell and reports success, so the agent's run-cell
// would claim the cell ran. Tell the agent why it did not instead.
export function runCellKernelError(cell: {
  isCodeCell: boolean;
  hasNoKernel: boolean;
}): string | null {
  if (cell.isCodeCell && cell.hasNoKernel) {
    return 'Error: the notebook has no kernel; ask the user to select one.';
  }
  return null;
}
