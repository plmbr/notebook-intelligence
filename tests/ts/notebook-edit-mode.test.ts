import { NotebookMode, runKeepingEditMode } from '../../src/notebook-edit-mode';

// A notebook modeled on JupyterLab 4.2's Notebook and NotebookActions.run:
// `focus` is what `document.activeElement` would be, and `view` is the cell
// scrolled into view.
class FakeNotebook {
  mode: NotebookMode;
  focus: string;
  view: number;
  markdown = new Set<number>();
  rendered = new Set<number>();
  private _active: number;
  private _scroll: { index: number; reject: (reason: string) => void } | null =
    null;

  constructor(mode: NotebookMode, active: number, focus: string) {
    this.mode = mode;
    this._active = active;
    this.view = active;
    this.focus = focus;
  }

  get activeCellIndex(): number {
    return this._active;
  }

  set activeCellIndex(index: number) {
    this._active = index;
    this.ensureFocus(false);
  }

  hasFocus(): boolean {
    return this.focus.startsWith('editor ') || this.focus.startsWith('cell ');
  }

  // Notebook.setMode.
  setMode(mode: NotebookMode, focus: boolean): void {
    if (mode !== this.mode) {
      this.mode = mode;
      if (mode === 'edit') {
        this.rendered.delete(this._active);
      } else if (focus) {
        this.focus = `cell ${this._active}`;
      }
    }
    if (focus) {
      this.ensureFocus(false);
    }
  }

  ensureFocus(force: boolean): void {
    if (this.mode === 'edit' && this.focus !== `editor ${this._active}`) {
      this.focus = `editor ${this._active}`;
    }
    if (force && !this.focus.endsWith(` ${this._active}`)) {
      this.focus = `cell ${this._active}`;
    }
  }

  // WindowedList.scrollToItem: a scroll to another cell rejects the one in
  // progress.
  scrollToItem(index: number): Promise<void> {
    if (this._scroll && this._scroll.index !== index) {
      this._scroll.reject('Scrolling to a new item is requested.');
    }
    this.view = index;
    return new Promise<void>((resolve, reject) => {
      const scroll = { index, reject };
      this._scroll = scroll;
      setTimeout(() => {
        if (this._scroll === scroll) {
          this._scroll = null;
        }
        resolve();
      }, 5);
    });
  }

  // NotebookActions.run for one cell: switch to command mode, start the
  // run, and handle the run state without awaiting it.
  runAction(target: number, finish: Promise<boolean>): Promise<boolean> {
    this.activeCellIndex = target;
    const wasFocused = this.hasFocus();
    this.setMode('command', true);
    if (this.markdown.has(target)) {
      this.rendered.add(target);
      if (this.focus === `editor ${target}`) {
        this.focus = 'body';
      }
    }
    void this.handleRunState(wasFocused);
    return finish;
  }

  private async handleRunState(wasFocused: boolean): Promise<void> {
    await this.scrollToItem(this._active).catch(() => undefined);
    if (wasFocused || this.mode === 'edit') {
      this.ensureFocus(true);
    }
  }
}

function options(
  notebook: FakeNotebook,
  overrides: { isCurrentWidget?: boolean; hasSetMode?: boolean } = {}
) {
  const setMode = jest.fn((mode: NotebookMode, focus: boolean) =>
    notebook.setMode(mode, focus)
  );
  return {
    setMode: overrides.hasSetMode === false ? undefined : setMode,
    setModeMock: setMode,
    isMarkdownCell: (index: number) => notebook.markdown.has(index),
    editorHasFocus: () =>
      notebook.focus === `editor ${notebook.activeCellIndex}`,
    isCurrentWidget: () => overrides.isCurrentWidget ?? true,
    scrollToCell: (index: number) => {
      notebook.scrollToItem(index).catch(() => undefined);
    },
    focusedElement: () => notebook.focus,
    restoreFocus: (focus: string) => {
      notebook.focus = focus;
    },
    settled: () => new Promise<void>(resolve => setTimeout(resolve, 0))
  };
}

const allTimers = () => new Promise(resolve => setTimeout(resolve, 20));

describe('runKeepingEditMode', () => {
  it('keeps a user typing in cell 30 in edit mode, focused and in view while cell 2 runs', async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');
    let finish!: (ok: boolean) => void;
    const finished = new Promise<boolean>(resolve => (finish = resolve));

    const result = runKeepingEditMode(
      notebook,
      2,
      () => notebook.runAction(2, finished),
      options(notebook)
    );

    expect(notebook.mode).toBe('edit');
    expect(notebook.activeCellIndex).toBe(30);
    expect(notebook.focus).toBe('editor 30');

    await allTimers();
    expect(notebook.view).toBe(30);
    expect(notebook.mode).toBe('edit');
    expect(notebook.focus).toBe('editor 30');

    finish(true);
    await expect(result).resolves.toBe(true);
    expect(notebook.activeCellIndex).toBe(30);
  });

  it('does not pull focus into a notebook left in edit mode without focus', async () => {
    const notebook = new FakeNotebook('edit', 30, 'chat input');

    await runKeepingEditMode(
      notebook,
      2,
      () => notebook.runAction(2, Promise.resolve(true)),
      options(notebook)
    );
    await allTimers();

    expect(notebook.focus).toBe('chat input');
    expect(notebook.mode).toBe('command');
    expect(notebook.activeCellIndex).toBe(30);
  });

  it('does not restore edit mode in a notebook that is not the current widget', async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');
    const opts = options(notebook, { isCurrentWidget: false });

    await runKeepingEditMode(
      notebook,
      2,
      () => notebook.runAction(2, Promise.resolve(true)),
      opts
    );

    expect(opts.setModeMock).not.toHaveBeenCalledWith('edit', true);
    expect(opts.setModeMock).not.toHaveBeenCalledWith('edit', false);
  });

  it('puts focus back if something moved it during the run', async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');

    await runKeepingEditMode(
      notebook,
      2,
      () => {
        const running = notebook.runAction(2, Promise.resolve(true));
        notebook.focus = 'cell 2';
        return running;
      },
      options(notebook)
    );
    await allTimers();

    expect(notebook.focus).toBe('editor 30');
  });

  it('leaves the Markdown cell being edited rendered when the agent runs it', async () => {
    const notebook = new FakeNotebook('edit', 4, 'editor 4');
    notebook.markdown.add(4);
    const opts = options(notebook);

    await runKeepingEditMode(
      notebook,
      4,
      () => notebook.runAction(4, Promise.resolve(true)),
      opts
    );
    await allTimers();

    expect(notebook.rendered.has(4)).toBe(true);
    expect(notebook.mode).toBe('command');
    expect(opts.setModeMock).not.toHaveBeenCalled();
  });

  it('does nothing when the notebook cannot change mode without focusing', async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');
    const run = jest.fn(() => notebook.runAction(2, Promise.resolve(true)));

    await runKeepingEditMode(
      notebook,
      2,
      run,
      options(notebook, { hasSetMode: false })
    );

    expect(run).toHaveBeenCalledTimes(1);
    expect(notebook.activeCellIndex).toBe(2);
  });

  it('leaves a notebook in command mode as the run action left it', async () => {
    const notebook = new FakeNotebook('command', 30, 'cell 30');
    const opts = options(notebook);

    await runKeepingEditMode(
      notebook,
      2,
      () => notebook.runAction(2, Promise.resolve(true)),
      opts
    );

    expect(opts.setModeMock).not.toHaveBeenCalled();
    expect(notebook.activeCellIndex).toBe(2);
  });

  it('restores the active cell when the run throws before its first await', async () => {
    const notebook = new FakeNotebook('edit', 3, 'editor 3');

    await expect(
      runKeepingEditMode(
        notebook,
        0,
        () => {
          notebook.activeCellIndex = 0;
          throw new Error('boom');
        },
        options(notebook)
      )
    ).rejects.toThrow('boom');

    expect(notebook.mode).toBe('edit');
    expect(notebook.activeCellIndex).toBe(3);
  });
});
