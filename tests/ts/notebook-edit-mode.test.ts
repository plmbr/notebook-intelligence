import { runKeepingEditMode } from '../../src/notebook-edit-mode';

type Mode = 'command' | 'edit';

function fakeNotebook(mode: Mode, activeCellIndex: number) {
  const events: string[] = [];
  const notebook = {
    mode,
    _active: activeCellIndex,
    get activeCellIndex() {
      return this._active;
    },
    set activeCellIndex(index: number) {
      events.push(`active ${index}`);
      this._active = index;
    }
  };
  const setMode = (next: Mode, focus: boolean) => {
    events.push(`mode ${next} focus=${focus}`);
    notebook.mode = next;
  };
  // Stands in for NotebookActions.run: moves the active cell to the agent's
  // cell and switches to command mode before its first await.
  const run = (target: number, finish: Promise<boolean>) => async () => {
    notebook.activeCellIndex = target;
    notebook.mode = 'command';
    events.push('run started');
    const ok = await finish;
    events.push('run finished');
    return ok;
  };
  return { notebook, events, setMode, run };
}

describe('runKeepingEditMode', () => {
  it('puts a user who was typing back in edit mode on their cell while the cell still runs', async () => {
    const { notebook, events, setMode, run } = fakeNotebook('edit', 5);
    let finish!: (ok: boolean) => void;
    const finished = new Promise<boolean>(resolve => (finish = resolve));

    const result = runKeepingEditMode(notebook, run(0, finished), {
      setMode,
      editorHasFocus: () => true,
      isCurrentWidget: () => true
    });

    expect(notebook.mode).toBe('edit');
    expect(notebook.activeCellIndex).toBe(5);
    expect(events).toEqual([
      'mode command focus=false',
      'active 0',
      'run started',
      'active 5',
      'mode edit focus=true'
    ]);

    finish(true);
    await expect(result).resolves.toBe(true);
    expect(notebook.mode).toBe('edit');
    expect(notebook.activeCellIndex).toBe(5);
  });

  it('does not focus the editor when it did not have focus', async () => {
    const { notebook, events, setMode, run } = fakeNotebook('edit', 2);

    await runKeepingEditMode(notebook, run(0, Promise.resolve(true)), {
      setMode,
      editorHasFocus: () => false,
      isCurrentWidget: () => true
    });

    expect(events).toContain('mode edit focus=false');
    expect(notebook.mode).toBe('edit');
  });

  it('does not focus the editor of a notebook that is no longer the current widget', async () => {
    const { notebook, events, setMode, run } = fakeNotebook('edit', 2);

    await runKeepingEditMode(notebook, run(0, Promise.resolve(true)), {
      setMode,
      editorHasFocus: () => true,
      isCurrentWidget: () => false
    });

    expect(events).toContain('mode edit focus=false');
  });

  it('leaves a notebook in command mode as the run action left it', async () => {
    const { notebook, events, setMode, run } = fakeNotebook('command', 2);
    const editorHasFocus = jest.fn(() => true);

    await runKeepingEditMode(notebook, run(0, Promise.resolve(true)), {
      setMode,
      editorHasFocus,
      isCurrentWidget: () => true
    });

    expect(events).toEqual(['active 0', 'run started', 'run finished']);
    expect(notebook.mode).toBe('command');
    expect(notebook.activeCellIndex).toBe(0);
    expect(editorHasFocus).not.toHaveBeenCalled();
  });

  it('restores edit mode when the run throws before its first await', async () => {
    const { notebook, setMode } = fakeNotebook('edit', 3);

    await expect(
      runKeepingEditMode(
        notebook,
        () => {
          notebook.activeCellIndex = 0;
          throw new Error('boom');
        },
        { setMode, editorHasFocus: () => true, isCurrentWidget: () => true }
      )
    ).rejects.toThrow('boom');

    expect(notebook.mode).toBe('edit');
    expect(notebook.activeCellIndex).toBe(3);
  });
});
