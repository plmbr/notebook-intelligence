// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import * as path from 'path';

import { CommandIDs } from './command-ids';

// Cell-targeting commands accept an optional `notebookPath` to bypass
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
 * The notebook one chat request edits.
 *
 * Starts at the notebook that was active when the request was sent, so a
 * tab switch mid-run does not redirect edits (#252). When the request
 * creates a notebook, later edits follow the new notebook instead of the
 * one the request started in, and follow it through a rename (#555). If
 * creating it failed, notebook edits are refused rather than falling back
 * to the original notebook.
 *
 * Notebooks the agent opens with `docmanager:open` become the target too.
 *
 * One instance per request, so concurrent requests (the sidebar and the
 * notebook toolbar) cannot retarget each other. `run` executes the
 * request's commands one at a time, so a cell edit sent alongside a
 * create waits for the new notebook instead of landing in the old one.
 */
export class TaskNotebookTarget {
  private _path: string | null;
  private _unavailable = false;
  private _queue: Promise<unknown> = Promise.resolve();

  constructor(activeFilePath: string | null | undefined) {
    this._path = activeFilePath?.endsWith('.ipynb') ? activeFilePath : null;
  }

  get path(): string | null {
    return this._path;
  }

  /**
   * Run one UI command for this request: wait for the request's earlier
   * commands, then prepare, execute and record it. Returns the command's
   * result, or the refusal text when it was not run.
   */
  run(
    commandId: string,
    args: Record<string, unknown> | undefined,
    execute: (
      commandId: string,
      args: Record<string, unknown> | undefined
    ) => Promise<unknown>
  ): Promise<unknown> {
    const result = this._queue.then(async () => {
      const prepared = this.prepare(commandId, args);
      if ('error' in prepared) {
        return prepared.error;
      }
      let value: unknown;
      try {
        value = await execute(commandId, prepared.args);
      } catch (error) {
        value = `Error executing command: ${error}`;
      }
      this.record(commandId, prepared.args, value);
      return value;
    });
    this._queue = result.catch(() => undefined);
    return result;
  }

  /**
   * Args to run `commandId` with, or an error to answer with instead of
   * running it.
   */
  prepare(
    commandId: string,
    args: Record<string, unknown> | undefined
  ): { args: Record<string, unknown> | undefined } | { error: string } {
    if (
      this._unavailable &&
      NOTEBOOK_TARGETED_COMMAND_IDS.has(commandId) &&
      !args?.notebookPath
    ) {
      return {
        error:
          'Error: the notebook this request tried to create is not available, so no notebook was changed. Create it again, or open the notebook to edit.'
      };
    }
    return { args: injectTaskTargetNotebook(commandId, args, this._path) };
  }

  /** Update the target from the result of a command that just ran. */
  record(
    commandId: string,
    args: Record<string, unknown> | undefined,
    result: unknown
  ): void {
    if (commandId === CommandIDs.createNewNotebook) {
      const createdPath = (result as { path?: unknown } | null | undefined)
        ?.path;
      if (typeof createdPath === 'string' && createdPath.endsWith('.ipynb')) {
        this._path = createdPath;
        this._unavailable = false;
      } else {
        this._path = null;
        this._unavailable = true;
      }
      return;
    }
    if (
      commandId === 'docmanager:open' &&
      typeof args?.path === 'string' &&
      args.path.endsWith('.ipynb') &&
      result !== undefined &&
      result !== null &&
      !(typeof result === 'string' && result.startsWith('Error'))
    ) {
      this._path = args.path;
      this._unavailable = false;
      return;
    }
    if (
      commandId === CommandIDs.renameNotebook &&
      result === RENAME_NOTEBOOK_SUCCESS &&
      typeof args?.notebookPath === 'string' &&
      args.notebookPath === this._path &&
      typeof args.newName === 'string'
    ) {
      this._path = renamedNotebookPath(this._path, args.newName);
    }
  }
}
