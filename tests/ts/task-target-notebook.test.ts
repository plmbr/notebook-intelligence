// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { CommandIDs } from '../../src/command-ids';
import {
  NOTEBOOK_TARGETED_COMMAND_IDS,
  RENAME_NOTEBOOK_SUCCESS,
  injectTaskTargetNotebook,
  renamedNotebookPath,
  taskTargetPathAfterCommand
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

describe('save and rename follow the task target (#567)', () => {
  const RENAME = CommandIDs.renameNotebook;
  const SAVE = CommandIDs.saveNotebook;

  it('targets save and rename at the notebook the request started in', () => {
    expect(injectTaskTargetNotebook(SAVE, {}, 'a.ipynb')).toEqual({
      notebookPath: 'a.ipynb'
    });
    expect(
      injectTaskTargetNotebook(RENAME, { newName: 'x' }, 'a.ipynb')
    ).toEqual({ newName: 'x', notebookPath: 'a.ipynb' });
  });

  it('moves the target when its notebook is renamed', () => {
    const args = injectTaskTargetNotebook(
      RENAME,
      { newName: 'analysis' },
      'work/a.ipynb'
    );
    expect(
      taskTargetPathAfterCommand(
        RENAME,
        args,
        RENAME_NOTEBOOK_SUCCESS,
        'work/a.ipynb'
      )
    ).toBe('work/analysis.ipynb');
  });

  it('keeps the target when the rename fails', () => {
    const args = { newName: '../x', notebookPath: 'a.ipynb' };
    expect(
      taskTargetPathAfterCommand(
        RENAME,
        args,
        'Failed to rename notebook. New path is outside the old parent directory',
        'a.ipynb'
      )
    ).toBe('a.ipynb');
  });

  it('keeps the target when another notebook is renamed', () => {
    const args = { newName: 'x', notebookPath: 'other.ipynb' };
    expect(
      taskTargetPathAfterCommand(
        RENAME,
        args,
        RENAME_NOTEBOOK_SUCCESS,
        'a.ipynb'
      )
    ).toBe('a.ipynb');
  });

  // Before #567, save and rename hit the front tab, which a created notebook
  // opens in; the target has to follow the creation to keep that working.
  const CREATE = CommandIDs.createNewNotebook;

  it('saves a notebook the request created, not the one it started in', () => {
    const target = taskTargetPathAfterCommand(
      CREATE,
      {},
      { path: 'work/Untitled1.ipynb' },
      'a.ipynb'
    );
    expect(target).toBe('work/Untitled1.ipynb');
    expect(injectTaskTargetNotebook(SAVE, {}, target)).toEqual({
      notebookPath: 'work/Untitled1.ipynb'
    });
  });

  it('renames a notebook the request created, then follows the rename', () => {
    let target = taskTargetPathAfterCommand(
      CREATE,
      {},
      { path: 'work/Untitled1.ipynb' },
      'a.ipynb'
    );
    const renameArgs = injectTaskTargetNotebook(
      RENAME,
      { newName: 'analysis' },
      target
    );
    expect(renameArgs).toEqual({
      newName: 'analysis',
      notebookPath: 'work/Untitled1.ipynb'
    });
    target = taskTargetPathAfterCommand(
      RENAME,
      renameArgs,
      RENAME_NOTEBOOK_SUCCESS,
      target
    );
    expect(target).toBe('work/analysis.ipynb');
    expect(injectTaskTargetNotebook(SAVE, {}, target)).toEqual({
      notebookPath: 'work/analysis.ipynb'
    });
  });

  it.each([
    ['an error string', 'Error executing command: boom'],
    ['no result', 'void'],
    ['a result without a path', {}]
  ])('keeps the target when creation returned %s', (_label, result) => {
    expect(taskTargetPathAfterCommand(CREATE, {}, result, 'a.ipynb')).toBe(
      'a.ipynb'
    );
  });

  it('keeps the target for other commands and when there is none', () => {
    const args = { newName: 'x', notebookPath: 'a.ipynb' };
    expect(
      taskTargetPathAfterCommand(SAVE, args, 'Saved the notebook', 'a.ipynb')
    ).toBe('a.ipynb');
    expect(
      taskTargetPathAfterCommand(
        RENAME,
        { newName: 'x' },
        RENAME_NOTEBOOK_SUCCESS,
        null
      )
    ).toBeNull();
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
