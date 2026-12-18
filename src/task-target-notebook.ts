// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import * as path from 'path';

import { CommandIDs } from './command-ids';

// Cell, save and rename commands accept an optional `notebookPath` to bypass
// `app.shell.currentWidget`. When the agent runs a task and the user
// switches tabs mid-run, the previously-active notebook is no longer the
// focused widget; the chat sidebar injects the captured task-target path
// into args for these command IDs so cell ops resolve against the right
// notebook (issue #252). Built from `CommandIDs` so a rename on either
// side is caught at compile time.
export const NOTEBOOK_TARGETED_COMMAND_IDS: ReadonlySet<string> = new Set([
  CommandIDs.addMarkdownCellToActiveNotebook,
  CommandIDs.addCodeCellToActiveNotebook,
  CommandIDs.getCellTypeAndSource,
  CommandIDs.setCellTypeAndSource,
  CommandIDs.getNumberOfCells,
  CommandIDs.getCellOutput,
  CommandIDs.insertCellAtIndex,
  CommandIDs.deleteCellAtIndex,
  CommandIDs.runCellAtIndex,
  CommandIDs.renameNotebook,
  CommandIDs.saveNotebook
]);

export function injectTaskTargetNotebook(
  commandId: string,
  args: Record<string, unknown> | undefined,
  taskTargetPath: string | null
): Record<string, unknown> | undefined {
  if (
    !taskTargetPath ||
    !NOTEBOOK_TARGETED_COMMAND_IDS.has(commandId) ||
    (args && args.notebookPath)
  ) {
    return args;
  }
  return { ...(args ?? {}), notebookPath: taskTargetPath };
}

export const RENAME_NOTEBOOK_SUCCESS = 'Successfully renamed notebook';

// Shared with the rename command so the tracked target follows the file to
// exactly the path the command renamed it to.
export function renamedNotebookPath(oldPath: string, newName: string): string {
  let newPath = path.join(path.dirname(oldPath), newName);
  if (path.extname(newPath) !== '.ipynb') {
    newPath += '.ipynb';
  }
  return newPath;
}

/**
 * The task-target path after `commandId` ran with `args` and answered
 * `result`. A notebook the request created becomes the target for every
 * later notebook tool in the request (cell edits, run, save, rename), as
 * the create tool's result tells the model. A successful rename of the
 * target moves it to the new name, so later edits keep finding it.
 */
export function taskTargetPathAfterCommand(
  commandId: string,
  args: Record<string, unknown> | undefined,
  result: unknown,
  taskTargetPath: string | null
): string | null {
  if (commandId === CommandIDs.createNewNotebook) {
    const createdPath = (result as { path?: unknown } | null | undefined)?.path;
    if (typeof createdPath === 'string' && createdPath.endsWith('.ipynb')) {
      return createdPath;
    }
    return taskTargetPath;
  }
  if (
    commandId === CommandIDs.renameNotebook &&
    result === RENAME_NOTEBOOK_SUCCESS &&
    taskTargetPath &&
    args?.notebookPath === taskTargetPath &&
    typeof args.newName === 'string'
  ) {
    return renamedNotebookPath(taskTargetPath, args.newName);
  }
  return taskTargetPath;
}
