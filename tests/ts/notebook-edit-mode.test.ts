import { NotebookMode, runKeepingEditMode } from '../../src/notebook-edit-mode';

const SETTLE_MS = 20;
const VIEWPORT = 500;

// A notebook modeled on JupyterLab 4.2's Notebook, WindowedList and
// NotebookActions.run. `focus` is what `document.activeElement` would be,
// and `offset` is the scroll position.
class FakeNotebook {
  mode: NotebookMode;
  focus: string;
  offset = 0;
  heights: number[];
  markdown = new Set<number>();
  rendered = new Set<number>();
  // Lets a test make the run's deferred activation move focus.
  activateMovesFocusTo: string | null = null;
  private _active: number;
  private _scroll: {
    index: number;
    promise: Promise<void>;
    resolve: () => void;
    reject: (reason: string) => void;
    timer?: ReturnType<typeof setTimeout>;
  } | null = null;

  constructor(
    mode: NotebookMode,
    active: number,
    focus: string,
    heights: number[] = new Array(40).fill(100)
  ) {
    this.mode = mode;
    this._active = active;
    this.focus = focus;
    this.heights = heights;
  }

  get activeCellIndex(): number {
    return this._active;
  }

  set activeCellIndex(index: number) {
    this._active = Math.max(0, Math.min(index, this.heights.length - 1));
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

  top(index: number): number {
    return this.heights.slice(0, index).reduce((a, b) => a + b, 0);
  }

  // WindowedList.scrollTo.
  scrollTo(offset: number): void {
    this.offset = offset;
  }

  // WindowedList.scrollToItem with 'smart': a cell partly in view stays
  // put, one further away is centered. A scroll to another cell rejects the
  // one in progress, a scroll to the same cell shares it, and the promise
  // resolves once scrolling has been quiet for a while.
  scrollToItem(index: number): Promise<void> {
    if (this._scroll && this._scroll.index !== index) {
      clearTimeout(this._scroll.timer);
      this._scroll.reject('Scrolling to a new item is requested.');
      this._scroll = null;
    }
    if (!this._scroll) {
      let resolve!: () => void;
      let reject!: (reason: string) => void;
      const promise = new Promise<void>((res, rej) => {
        resolve = res;
        reject = rej;
      });
      promise.catch(() => undefined);
      this._scroll = { index, promise, resolve, reject };
    }
    const top = this.top(index);
    const bottom = top + this.heights[index];
    if (bottom <= this.offset || top >= this.offset + VIEWPORT) {
      this.offset = Math.max(0, top + this.heights[index] / 2 - VIEWPORT / 2);
    }
    const scroll = this._scroll;
    clearTimeout(scroll.timer);
    scroll.timer = setTimeout(() => {
      if (this._scroll === scroll) {
        this._scroll = null;
      }
      scroll.resolve();
    }, SETTLE_MS);
    return scroll.promise;
  }

  // NotebookActions.run for one cell: select it, switch to command mode,
  // start the run, and handle the run state without awaiting it.
  runAction(target: number, finish: Promise<boolean>): Promise<boolean> {
    this.activeCellIndex = target;
    const wasFocused = this.hasFocus();
    this.setMode('command', true);
    if (this.markdown.has(this._active)) {
      this.rendered.add(this._active);
      if (this.focus === `editor ${this._active}`) {
        this.focus = 'body';
      }
    }
    void this.handleRunState(wasFocused);
    return finish;
  }

  // NotebookActions.runCells for one cell (#556): the same, except that the
  // active cell, and so the cell handleRunState scrolls to, stays put.
  runCellsAction(target: number, finish: Promise<boolean>): Promise<boolean> {
    const wasFocused = this.hasFocus();
    this.setMode('command', true);
    if (this.markdown.has(target)) {
      this.rendered.add(target);
    }
    void this.handleRunState(wasFocused);
    return finish;
  }

  private async handleRunState(wasFocused: boolean): Promise<void> {
    await this.scrollToItem(this._active).catch(() => undefined);
    if (wasFocused || this.mode === 'edit') {
      this.ensureFocus(true);
      if (this.activateMovesFocusTo) {
        this.focus = this.activateMovesFocusTo;
      }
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
    cellCount: () => notebook.heights.length,
    isMarkdownCell: (index: number) => notebook.markdown.has(index),
    editorHasFocus: () =>
      notebook.focus === `editor ${notebook.activeCellIndex}`,
    isCurrentWidget: () => overrides.isCurrentWidget ?? true,
    scrollOffset: () => notebook.offset,
    restoreView: async (offset: number, index: number) => {
      notebook.scrollTo(offset);
      await notebook.scrollToItem(index).catch(() => undefined);
      await new Promise(resolve => setTimeout(resolve, 0));
    },
    focusedElement: () => notebook.focus,
    restoreFocus: (focus: string) => {
      notebook.focus = focus;
    }
  };
}

const allTimers = () => new Promise(resolve => setTimeout(resolve, 60));

describe('runKeepingEditMode', () => {
  it('keeps a user typing in cell 30 in edit mode, focused and in place while cell 2 runs', async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');
    notebook.offset = 2800;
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
    expect(notebook.offset).toBe(2800);
    expect(notebook.mode).toBe('edit');
    expect(notebook.focus).toBe('editor 30');

    finish(true);
    await expect(result).resolves.toBe(true);
    expect(notebook.activeCellIndex).toBe(30);
  });

  it('keeps the exact scroll position inside a tall cell', async () => {
    const heights = new Array(40).fill(100);
    heights[30] = 4000;
    const notebook = new FakeNotebook('edit', 30, 'editor 30', heights);
    // The caret is near the bottom of cell 30, whose top is far above.
    notebook.offset = 6500;

    await runKeepingEditMode(
      notebook,
      2,
      () => notebook.runAction(2, Promise.resolve(true)),
      options(notebook)
    );
    await allTimers();

    expect(notebook.offset).toBe(6500);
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

  it('restores edit mode when the editor has focus but the notebook is not the current widget', async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');

    await runKeepingEditMode(
      notebook,
      2,
      () => notebook.runAction(2, Promise.resolve(true)),
      options(notebook, { isCurrentWidget: false })
    );
    await allTimers();

    expect(notebook.mode).toBe('edit');
    expect(notebook.focus).toBe('editor 30');
  });

  it('restores edit mode without focusing when the editor lost focus and the notebook is not current', async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');
    const opts = options(notebook, { isCurrentWidget: false });

    await runKeepingEditMode(
      notebook,
      2,
      () => {
        const running = notebook.runAction(2, Promise.resolve(true));
        notebook.focus = 'other window';
        return running;
      },
      opts
    );

    expect(opts.setModeMock).toHaveBeenCalledWith('edit', false);
    expect(notebook.mode).toBe('edit');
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

  it("waits for the run's own scroll and activation when the agent runs the user's code cell", async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');
    notebook.activateMovesFocusTo = 'cell 30';

    await runKeepingEditMode(
      notebook,
      30,
      () => notebook.runAction(30, Promise.resolve(true)),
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

  it('treats an index past the end as the last cell, as the run does', async () => {
    const notebook = new FakeNotebook('edit', 39, 'editor 39');
    notebook.markdown.add(39);
    const opts = options(notebook);

    await runKeepingEditMode(
      notebook,
      99,
      () => notebook.runAction(99, Promise.resolve(true)),
      opts
    );
    await allTimers();

    expect(notebook.rendered.has(39)).toBe(true);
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

  it('keeps the user in place when the run leaves the active cell alone, as runCells does', async () => {
    const notebook = new FakeNotebook('edit', 30, 'editor 30');
    notebook.offset = 2800;

    await runKeepingEditMode(
      notebook,
      2,
      () => notebook.runCellsAction(2, Promise.resolve(true)),
      options(notebook)
    );
    await allTimers();

    expect(notebook.mode).toBe('edit');
    expect(notebook.focus).toBe('editor 30');
    expect(notebook.activeCellIndex).toBe(30);
    expect(notebook.offset).toBe(2800);
  });

  it("tells the run whether the user's view is being kept", async () => {
    const editing = new FakeNotebook('edit', 30, 'editor 30');
    const keptRun = jest.fn(() =>
      editing.runCellsAction(2, Promise.resolve(true))
    );
    await runKeepingEditMode(editing, 2, keptRun, options(editing));
    expect(keptRun).toHaveBeenCalledWith(true);

    const browsing = new FakeNotebook('command', 30, 'cell 30');
    const plainRun = jest.fn(() =>
      browsing.runCellsAction(2, Promise.resolve(true))
    );
    await runKeepingEditMode(browsing, 2, plainRun, options(browsing));
    expect(plainRun).toHaveBeenCalledWith(false);

    const old = new FakeNotebook('edit', 30, 'editor 30');
    const oldRun = jest.fn(() => old.runAction(2, Promise.resolve(true)));
    await runKeepingEditMode(
      old,
      2,
      oldRun,
      options(old, { hasSetMode: false })
    );
    expect(oldRun).toHaveBeenCalledWith(false);
    await allTimers();
  });
});
