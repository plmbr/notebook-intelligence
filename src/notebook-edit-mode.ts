// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// Keeps an agent-initiated cell run from disturbing a user who is typing in
// the same notebook. Free of JupyterLab imports so it can be tested without
// a notebook.

export type NotebookMode = 'command' | 'edit';

interface IModalNotebook {
  readonly mode: NotebookMode;
  activeCellIndex: number;
}

export interface IKeepEditModeOptions<TFocus> {
  // Changes the mode without side effects beyond focusing the editor when
  // `focus` is true. Undefined when the notebook cannot do that.
  setMode?: (mode: NotebookMode, focus: boolean) => void;
  cellCount: () => number;
  isMarkdownCell: (index: number) => boolean;
  editorHasFocus: () => boolean;
  isCurrentWidget: () => boolean;
  scrollOffset: () => number;
  // Scrolls back to `offset`, then scrolls the cell at `index` into view,
  // which replaces a scroll still in progress. Resolves once scrolling has
  // settled and the run action has handled it.
  restoreView: (offset: number, index: number) => Promise<void>;
  focusedElement: () => TFocus;
  restoreFocus: (element: TFocus) => void;
}

/**
 * Start `run`, which makes the cell at `targetIndex` active and runs it, and
 * put a user who was typing in the notebook back where they were.
 *
 * JupyterLab's run actions switch to command mode before their first await,
 * then, without being awaited, scroll to the active cell and activate the
 * notebook if it had focus or is in edit mode. So the notebook goes to
 * command mode without focus first, which keeps the run from focusing a
 * cell. Right after the run starts, the user's cell is made active again
 * and the view goes back to where it was; scrolling to the user's cell from
 * there leaves it in place and replaces the run's scroll to the agent's
 * cell. Edit mode comes back only when the editor had focus, so the run's
 * activation cannot pull focus into a notebook the user is not in. Once the
 * run has handled its scroll, focus goes back to where it was if it moved.
 *
 * Nothing is restored when the agent runs the Markdown cell being edited
 * (running renders it), or when the notebook cannot change mode without
 * focusing.
 *
 * `run` is told whether the user's view is being kept, so it can leave
 * out a scroll of its own to the agent's cell.
 */
export async function runKeepingEditMode<T, TFocus>(
  notebook: IModalNotebook,
  targetIndex: number,
  run: (keepingUserView: boolean) => Promise<T>,
  options: IKeepEditModeOptions<TFocus>
): Promise<T> {
  const { setMode } = options;
  const userIndex = notebook.activeCellIndex;
  // The run selects the cell through the clamping activeCellIndex setter.
  const runIndex = Math.max(0, Math.min(targetIndex, options.cellCount() - 1));
  if (
    !setMode ||
    notebook.mode !== 'edit' ||
    (runIndex === userIndex && options.isMarkdownCell(runIndex))
  ) {
    return run(false);
  }
  const editorHadFocus = options.editorHasFocus();
  const focused = options.focusedElement();
  const offset = options.scrollOffset();
  setMode('command', false);
  let running: Promise<T>;
  let viewRestored: Promise<void>;
  try {
    running = run(true);
  } finally {
    notebook.activeCellIndex = userIndex;
    viewRestored = options.restoreView(offset, userIndex);
    if (editorHadFocus) {
      // Never leave command mode with the caret in the editor.
      setMode('edit', options.editorHasFocus() || options.isCurrentWidget());
    }
  }
  running.catch(() => undefined);
  await viewRestored.catch(() => undefined);
  if (editorHadFocus && options.focusedElement() !== focused) {
    options.restoreFocus(focused);
  }
  return running;
}
