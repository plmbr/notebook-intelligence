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
  isMarkdownCell: (index: number) => boolean;
  editorHasFocus: () => boolean;
  isCurrentWidget: () => boolean;
  // Scrolls a cell into view, replacing any scroll still in progress.
  scrollToCell: (index: number) => void;
  focusedElement: () => TFocus;
  restoreFocus: (element: TFocus) => void;
  // Resolves once the run action's deferred scroll and focus handling has
  // finished.
  settled: () => Promise<void>;
}

/**
 * Start `run`, which makes the cell at `targetIndex` active and runs it, and
 * put a user who was typing in the notebook back where they were.
 *
 * JupyterLab's run actions switch to command mode before their first await,
 * then, without being awaited, scroll to the active cell and activate the
 * notebook if it had focus or is in edit mode. So the notebook goes to
 * command mode without focus first, which keeps the run from focusing a
 * cell. Right after the run starts, the user's cell is made active again and
 * scrolled to, which replaces the run's scroll to the agent's cell. Edit mode
 * comes back only when the editor had focus, so the run's activation cannot
 * pull focus into a notebook the user is not in. Once that activation has
 * happened, focus goes back to where it was if it moved.
 *
 * Nothing is restored when the agent runs the Markdown cell being edited
 * (running renders it), or when the notebook cannot change mode without
 * focusing.
 */
export async function runKeepingEditMode<T, TFocus>(
  notebook: IModalNotebook,
  targetIndex: number,
  run: () => Promise<T>,
  options: IKeepEditModeOptions<TFocus>
): Promise<T> {
  const { setMode } = options;
  const userIndex = notebook.activeCellIndex;
  if (
    !setMode ||
    notebook.mode !== 'edit' ||
    (targetIndex === userIndex && options.isMarkdownCell(targetIndex))
  ) {
    return run();
  }
  const editorHadFocus = options.editorHasFocus();
  const focused = options.focusedElement();
  setMode('command', false);
  let running: Promise<T>;
  try {
    running = run();
  } finally {
    notebook.activeCellIndex = userIndex;
    options.scrollToCell(userIndex);
    if (editorHadFocus && options.isCurrentWidget()) {
      setMode('edit', true);
    }
  }
  running.catch(() => undefined);
  await options.settled();
  if (editorHadFocus && options.focusedElement() !== focused) {
    options.restoreFocus(focused);
  }
  return running;
}
