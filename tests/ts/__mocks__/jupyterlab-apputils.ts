// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// Stub for @jupyterlab/apputils. The real package is ESM and pulls in
// @jupyterlab/ui-components, which jest's CommonJS pipeline can't load.
// Mock only the surface the modules under test touch: Notification for
// terminal-drag.ts, and ReactWidget / Dialog so settings-panel.tsx can be
// imported for its pure helpers and presentational components.

export const Notification = {
  error: jest.fn(),
  warning: jest.fn(),
  info: jest.fn(),
  success: jest.fn()
};

// A node and the lifecycle hooks a subclass calls `super` on, so a widget's
// own overrides can be driven without Lumino.
export class ReactWidget {
  node = document.createElement('div');
  // Mimics ReactWidget tearing down the tree after detach hooks run.
  reactUnmount: (() => void) | null = null;
  protected onBeforeHide(_msg: unknown): void {}
  protected onBeforeDetach(_msg: unknown): void {
    this.reactUnmount?.();
    this.reactUnmount = null;
  }
}

// Dialog.Renderer is what src/i18n.ts extends for right-to-left dialogs;
// each part renders as a bare element.
export class Dialog {
  static Renderer = class {
    createHeader() {
      return { node: document.createElement('div') };
    }
    createBody() {
      return { node: document.createElement('div') };
    }
    createFooter() {
      return { node: document.createElement('div') };
    }
  };
}

export const showDialog = jest.fn();
