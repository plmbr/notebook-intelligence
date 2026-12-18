// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// Keeps an agent-initiated cell run from disturbing a user who is typing in
// the same notebook. Free of JupyterLab imports so it can be tested without
// a notebook.

type NotebookMode = 'command' | 'edit';

interface IModalNotebook {
  readonly mode: NotebookMode;
  activeCellIndex: number;
}

/**
 * Start `run` and, if the notebook was in edit mode, put the user back in
 * edit mode on the cell they were editing.
 *
 * JupyterLab's run actions switch the notebook to command mode before their
 * first await, so the restore happens as soon as `run` has started rather
 * than after the kernel answers; otherwise the user's keystrokes would be
 * read as notebook shortcuts for as long as the cell runs. The notebook is
 * moved to command mode first, without focus, so that the run action's own
 * mode change and any move of the active cell do not focus another cell.
 * The editor gets focus back only if it had it and the notebook is still
 * the current widget.
 */
export async function runKeepingEditMode<T>(
  notebook: IModalNotebook,
  run: () => Promise<T>,
  options: {
    setMode: (mode: NotebookMode, focus: boolean) => void;
    editorHasFocus: () => boolean;
    isCurrentWidget: () => boolean;
  }
): Promise<T> {
  const wasEditing = notebook.mode === 'edit';
  const activeCellIndex = notebook.activeCellIndex;
  const editorHadFocus = wasEditing && options.editorHasFocus();
  if (wasEditing) {
    options.setMode('command', false);
  }
  let running: Promise<T>;
  try {
    running = run();
  } finally {
    if (wasEditing) {
      notebook.activeCellIndex = activeCellIndex;
      options.setMode('edit', editorHadFocus && options.isCurrentWidget());
    }
  }
  return running;
}
