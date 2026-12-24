// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { CommandIDs } from '../../src/command-ids';
import {
  NOTEBOOK_TARGETED_COMMAND_IDS,
  RENAME_NOTEBOOK_SUCCESS,
  TaskNotebookTarget,
  injectTaskTargetNotebook,
  renamedNotebookPath
} from '../../src/task-target-notebook';

const RUN_CELL = CommandIDs.runCellAtIndex;
const NON_NOTEBOOK = CommandIDs.runCommandInTerminal;

describe('injectTaskTargetNotebook', () => {
  it('injects notebookPath when command is notebook-targeted and path is set', () => {
    const result = injectTaskTargetNotebook(
      RUN_CELL,
      { cellIndex: 3 },
      'project/foo.ipynb'
    );
    expect(result).toEqual({
      cellIndex: 3,
      notebookPath: 'project/foo.ipynb'
    });
  });

  it('returns args unchanged when no task-target path is set', () => {
    const args = { cellIndex: 1 };
    const result = injectTaskTargetNotebook(RUN_CELL, args, null);
    // Same reference: no unnecessary clone when nothing to inject.
    expect(result).toBe(args);
  });

  it('returns args unchanged when command is not notebook-targeted', () => {
    const args = { command: 'ls' };
    const result = injectTaskTargetNotebook(
      NON_NOTEBOOK,
      args,
      'project/foo.ipynb'
    );
    expect(result).toBe(args);
  });

  it('preserves caller-supplied notebookPath rather than overriding it', () => {
    // If the backend explicitly passes a notebook path the frontend
    // should defer to it. Otherwise tools that genuinely want to target
    // a non-active notebook can't.
    const args = { cellIndex: 0, notebookPath: 'other/bar.ipynb' };
    const result = injectTaskTargetNotebook(
      RUN_CELL,
      args,
      'project/foo.ipynb'
    );
    expect(result).toBe(args);
    expect((result as { notebookPath: string }).notebookPath).toBe(
      'other/bar.ipynb'
    );
  });

  it('handles undefined args by returning a fresh object with the path', () => {
    const result = injectTaskTargetNotebook(
      RUN_CELL,
      undefined,
      'project/foo.ipynb'
    );
    expect(result).toEqual({ notebookPath: 'project/foo.ipynb' });
  });

  it('does not mutate the input args', () => {
    const args = { cellIndex: 7 };
    injectTaskTargetNotebook(RUN_CELL, args, 'project/foo.ipynb');
    expect(args).toEqual({ cellIndex: 7 });
  });
});

describe('NOTEBOOK_TARGETED_COMMAND_IDS', () => {
  it('covers every cell-targeting RunUICommand in the backend toolset', () => {
    // The set is the single source of truth on the frontend for "this
    // command needs notebookPath injection". Each entry below has a
    // corresponding `await response.run_ui_command(...)` call in
    // notebook_intelligence/built_in_toolsets.py or claude.py — if a new
    // cell-targeting tool lands without an entry here, the agent's calls
    // will regress to currentWidget-based resolution and fail when the
    // user switches tabs (issue #252).
    expect(NOTEBOOK_TARGETED_COMMAND_IDS.has(CommandIDs.runCellAtIndex)).toBe(
      true
    );
    expect(
      NOTEBOOK_TARGETED_COMMAND_IDS.has(CommandIDs.addCodeCellToActiveNotebook)
    ).toBe(true);
    expect(
      NOTEBOOK_TARGETED_COMMAND_IDS.has(CommandIDs.setCellTypeAndSource)
    ).toBe(true);
    // Negative spot check — a non-notebook command must not be in the set
    // so we don't inject notebookPath where the command would treat it as
    // a stray arg.
    expect(
      NOTEBOOK_TARGETED_COMMAND_IDS.has(CommandIDs.runCommandInTerminal)
    ).toBe(false);
  });
});

describe('TaskNotebookTarget (#555)', () => {
  const ADD_CODE = CommandIDs.addCodeCellToActiveNotebook;
  const CREATE = CommandIDs.createNewNotebook;
  const RENAME = CommandIDs.renameNotebook;
  const SAVE = CommandIDs.saveNotebook;

  const argsFor = (
    target: TaskNotebookTarget,
    commandId: string,
    args?: Record<string, unknown>
  ) => {
    const prepared = target.prepare(commandId, args);
    if ('error' in prepared) {
      throw new Error(prepared.error);
    }
    return prepared.args;
  };

  it('starts on the notebook active when the request was sent', () => {
    const target = new TaskNotebookTarget('a.ipynb');
    expect(argsFor(target, ADD_CODE, { source: 'x' })).toEqual({
      source: 'x',
      notebookPath: 'a.ipynb'
    });
  });

  it('ignores a non-notebook starting document', () => {
    const target = new TaskNotebookTarget('script.py');
    expect(target.path).toBeNull();
    expect(argsFor(target, ADD_CODE, { source: 'x' })).toEqual({
      source: 'x'
    });
  });

  it('sends cell edits to a notebook the request created', () => {
    const target = new TaskNotebookTarget('a.ipynb');
    const createArgs = argsFor(target, CREATE, { code: '' });
    // Creating is not notebook-targeted, so it does not carry A's path.
    expect(createArgs).toEqual({ code: '' });
    target.record(CREATE, createArgs, { path: 'Untitled1.ipynb' });

    expect(argsFor(target, ADD_CODE, { source: 'x' })).toEqual({
      source: 'x',
      notebookPath: 'Untitled1.ipynb'
    });
    expect(argsFor(target, SAVE, {})).toEqual({
      notebookPath: 'Untitled1.ipynb'
    });
  });

  it('follows the created notebook through a rename', () => {
    const target = new TaskNotebookTarget('a.ipynb');
    target.record(CREATE, {}, { path: 'work/Untitled1.ipynb' });
    const renameArgs = argsFor(target, RENAME, { newName: 'analysis' });
    expect(renameArgs).toEqual({
      newName: 'analysis',
      notebookPath: 'work/Untitled1.ipynb'
    });
    target.record(RENAME, renameArgs, RENAME_NOTEBOOK_SUCCESS);

    expect(target.path).toBe('work/analysis.ipynb');
  });

  it('keeps the path when a rename fails', () => {
    const target = new TaskNotebookTarget('b.ipynb');
    const renameArgs = argsFor(target, RENAME, { newName: '../x' });
    target.record(
      RENAME,
      renameArgs,
      'Failed to rename notebook. New path is outside the old parent directory'
    );
    expect(target.path).toBe('b.ipynb');
  });

  it.each([
    ['an error string', 'Error executing command: boom'],
    ['no result', 'void'],
    ['a result without a path', {}]
  ])('refuses notebook edits after creation returned %s', (_label, result) => {
    const target = new TaskNotebookTarget('a.ipynb');
    target.record(CREATE, {}, result);

    const prepared = target.prepare(ADD_CODE, { source: 'x' });
    expect(prepared).toEqual({
      error: expect.stringMatching(/not available/)
    });
    // Commands that do not edit a notebook still run.
    expect(target.prepare(CommandIDs.runCommandInTerminal, {})).toEqual({
      args: {}
    });
  });

  it('still honours an explicit notebookPath after a failed creation', () => {
    const target = new TaskNotebookTarget('a.ipynb');
    target.record(CREATE, {}, 'void');
    expect(
      argsFor(target, ADD_CODE, { source: 'x', notebookPath: 'c.ipynb' })
    ).toEqual({ source: 'x', notebookPath: 'c.ipynb' });
  });

  // #567: save and rename used to act on whichever notebook was in front,
  // so a tab switch mid-request saved or renamed the wrong notebook.
  it('saves and renames the notebook the request started in', () => {
    const target = new TaskNotebookTarget('a.ipynb');
    expect(argsFor(target, SAVE, {})).toEqual({ notebookPath: 'a.ipynb' });
    expect(argsFor(target, RENAME, { newName: 'x' })).toEqual({
      newName: 'x',
      notebookPath: 'a.ipynb'
    });
  });

  it('follows the starting notebook through a rename', () => {
    const target = new TaskNotebookTarget('work/a.ipynb');
    const renameArgs = argsFor(target, RENAME, { newName: 'analysis' });
    target.record(RENAME, renameArgs, RENAME_NOTEBOOK_SUCCESS);

    expect(target.path).toBe('work/analysis.ipynb');
    expect(argsFor(target, ADD_CODE, { source: 'x' })).toEqual({
      source: 'x',
      notebookPath: 'work/analysis.ipynb'
    });
    expect(argsFor(target, SAVE, {})).toEqual({
      notebookPath: 'work/analysis.ipynb'
    });
  });

  it('keeps the path when another notebook is renamed', () => {
    const target = new TaskNotebookTarget('a.ipynb');
    const renameArgs = argsFor(target, RENAME, {
      newName: 'x',
      notebookPath: 'other.ipynb'
    });
    target.record(RENAME, renameArgs, RENAME_NOTEBOOK_SUCCESS);
    expect(target.path).toBe('a.ipynb');
  });

  it('leaves save and rename alone when there is no request notebook', () => {
    const target = new TaskNotebookTarget(null);
    expect(argsFor(target, SAVE, {})).toEqual({});
    expect(argsFor(target, RENAME, { newName: 'x' })).toEqual({ newName: 'x' });
  });
});

describe('renamedNotebookPath', () => {
  it('keeps the parent directory and adds the extension', () => {
    expect(renamedNotebookPath('work/Untitled.ipynb', 'analysis')).toBe(
      'work/analysis.ipynb'
    );
    expect(renamedNotebookPath('Untitled.ipynb', 'x.ipynb')).toBe('x.ipynb');
  });
});

describe('TaskNotebookTarget.run (#555)', () => {
  const ADD_CODE = CommandIDs.addCodeCellToActiveNotebook;
  const CREATE = CommandIDs.createNewNotebook;

  it('waits for a pending create before preparing the next edit', async () => {
    const target = new TaskNotebookTarget('a.ipynb');
    let finishCreate: (value: unknown) => void = () => undefined;
    const calls: Array<[string, unknown]> = [];
    const execute = jest.fn((commandId: string, args: unknown) => {
      calls.push([commandId, args]);
      if (commandId === CREATE) {
        return new Promise(resolve => {
          finishCreate = resolve;
        });
      }
      return Promise.resolve({ cellIndex: 0 });
    });

    // Sent together, as parallel tool calls would be.
    const create = target.run(CREATE, {}, execute);
    const add = target.run(ADD_CODE, { source: 'x' }, execute);
    await Promise.resolve();
    expect(calls).toEqual([[CREATE, {}]]);

    finishCreate({ path: 'b.ipynb' });
    await expect(create).resolves.toEqual({ path: 'b.ipynb' });
    await expect(add).resolves.toEqual({ cellIndex: 0 });
    expect(calls[1]).toEqual([
      ADD_CODE,
      { source: 'x', notebookPath: 'b.ipynb' }
    ]);
  });

  it('does not execute a refused command', async () => {
    const target = new TaskNotebookTarget('a.ipynb');
    const execute = jest.fn().mockRejectedValueOnce(new Error('no kernel'));

    await expect(target.run(CREATE, {}, execute)).resolves.toBe(
      'Error executing command: Error: no kernel'
    );
    const result = await target.run(ADD_CODE, { source: 'x' }, execute);

    expect(result).toMatch(/^Error: the notebook this request tried to create/);
    expect(execute).toHaveBeenCalledTimes(1);
  });

  it('keeps running after a command throws', async () => {
    const target = new TaskNotebookTarget('a.ipynb');
    const execute = jest
      .fn()
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValueOnce({ cellIndex: 1 });

    await target.run(ADD_CODE, { source: 'x' }, execute);
    await expect(
      target.run(ADD_CODE, { source: 'y' }, execute)
    ).resolves.toEqual({ cellIndex: 1 });
  });

  it('does not hold other commands behind a slow one', async () => {
    const target = new TaskNotebookTarget('a.ipynb');
    const execute = jest.fn((commandId: string) =>
      commandId === CommandIDs.runCellAtIndex
        ? new Promise(() => undefined)
        : Promise.resolve({ cellIndex: 0 })
    );

    void target.run(CommandIDs.runCellAtIndex, { cellIndex: 0 }, execute);
    await expect(
      target.run(ADD_CODE, { source: 'x' }, execute)
    ).resolves.toEqual({ cellIndex: 0 });
  });

  it('waits for a pending rename before the next edit', async () => {
    const target = new TaskNotebookTarget('a.ipynb');
    target.record(CREATE, {}, { path: 'b.ipynb' });
    let finishRename: (value: unknown) => void = () => undefined;
    const execute = jest.fn((commandId: string) =>
      commandId === CommandIDs.renameNotebook
        ? new Promise(resolve => {
            finishRename = resolve;
          })
        : Promise.resolve({ cellIndex: 0 })
    );

    void target.run(CommandIDs.renameNotebook, { newName: 'final' }, execute);
    const add = target.run(ADD_CODE, { source: 'x' }, execute);
    await Promise.resolve();
    expect(execute).toHaveBeenCalledTimes(1);

    finishRename(RENAME_NOTEBOOK_SUCCESS);
    await add;
    expect(execute).toHaveBeenLastCalledWith(ADD_CODE, {
      source: 'x',
      notebookPath: 'final.ipynb'
    });
  });
});
