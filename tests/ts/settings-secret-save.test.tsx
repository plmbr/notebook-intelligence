// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

// The General tab auto-saves, and the server sends a stored key as a mask. A
// save has to carry the properties the capabilities hold, or the mask in the
// next save has no key to stand for.
import React from 'react';
import { act, fireEvent, render } from '@testing-library/react';

jest.mock('../../src/handler', () => ({
  requestAPI: jest.fn()
}));

import { NBIAPI } from '../../src/api';
import {
  commitPendingEdit,
  ModelPropertyField,
  SETTINGS_TABS,
  SettingsPanel
} from '../../src/components/settings-panel';
import { SECRET_MASK } from '../../src/secret-mask';

const OPENAI = 'openai-compatible';
const OPENAI_CHAT = 'openai-compatible-chat-model';
const OPENAI_INLINE = 'openai-compatible-inline-completion-model';

function properties() {
  return [
    {
      id: 'api_key',
      name: 'API key',
      description: 'API key',
      value: SECRET_MASK,
      optional: false,
      secret: true
    },
    {
      id: 'model_id',
      name: 'Model',
      description: 'Model',
      value: 'gpt',
      optional: false,
      secret: false
    }
  ];
}

function setCapabilities() {
  NBIAPI.config.capabilities = {
    nbi_user_config_dir: '/home/user/.jupyter/nbi',
    llm_providers: [{ id: OPENAI, name: 'OpenAI Compatible' }],
    chat_models: [
      {
        provider: OPENAI,
        id: OPENAI_CHAT,
        name: 'Chat',
        context_window: 0,
        properties: properties()
      }
    ],
    inline_completion_models: [
      {
        provider: OPENAI,
        id: OPENAI_INLINE,
        name: 'Inline',
        context_window: 0,
        properties: properties()
      }
    ],
    chat_model: {
      provider: OPENAI,
      model: OPENAI_CHAT,
      properties: [{ id: 'api_key', value: SECRET_MASK }]
    },
    inline_completion_model: {
      provider: OPENAI,
      model: OPENAI_INLINE,
      properties: [{ id: 'api_key', value: SECRET_MASK }]
    },
    default_chat_mode: 'ask',
    store_github_access_token: false,
    inline_completion_debouncer_delay: 200,
    feature_policies: {},
    setting_locks: {}
  };
}

// React warns about `selected` on an <option> once per module load, so this
// has to be the first test to render the tab.
describe('General tab selects', () => {
  it('shows the saved providers through the selects, not option flags', async () => {
    setCapabilities();
    const setConfig = jest
      .spyOn(NBIAPI, 'setConfig')
      .mockResolvedValue(undefined);
    const error = jest.spyOn(console, 'error').mockImplementation(() => {});
    const general = SETTINGS_TABS.find(tab => tab.id === 'general')!;

    let container!: HTMLElement;
    await act(async () => {
      ({ container } = render(general.render({ onSave: () => undefined })));
    });

    const values = Array.from(container.querySelectorAll('select')).map(
      select => select.value
    );
    expect(values).toEqual(['ask', OPENAI, OPENAI]);
    expect(
      error.mock.calls.filter(([message]) => /selected/.test(String(message)))
    ).toEqual([]);

    error.mockRestore();
    setConfig.mockRestore();
  });
});

describe('General tab auto-save', () => {
  let setConfig: jest.SpyInstance;

  beforeEach(() => {
    setCapabilities();
    setConfig = jest.spyOn(NBIAPI, 'setConfig').mockResolvedValue(undefined);
  });

  afterEach(() => {
    setConfig.mockRestore();
  });

  it('never saves its models before their properties have loaded', async () => {
    const general = SETTINGS_TABS.find(tab => tab.id === 'general')!;

    await act(async () => {
      render(general.render({ onSave: () => undefined }));
    });

    const saved = setConfig.mock.calls.map(([config]) => config);
    expect(saved.length).toBeGreaterThan(0);
    for (const config of saved) {
      expect(config.chat_model.properties).toEqual([
        { id: 'api_key', value: SECRET_MASK },
        { id: 'model_id', value: 'gpt' }
      ]);
      expect(config.inline_completion_model.properties).toEqual([
        { id: 'api_key', value: SECRET_MASK },
        { id: 'model_id', value: 'gpt' }
      ]);
    }
  });
});

describe('General tab key edits', () => {
  let setConfig: jest.SpyInstance;

  beforeEach(() => {
    setCapabilities();
    setConfig = jest.spyOn(NBIAPI, 'setConfig').mockResolvedValue(undefined);
  });

  afterEach(() => {
    setConfig.mockRestore();
  });

  async function renderGeneral() {
    const general = SETTINGS_TABS.find(tab => tab.id === 'general')!;
    let container!: HTMLElement;
    await act(async () => {
      ({ container } = render(general.render({ onSave: () => undefined })));
    });
    setConfig.mockClear();
    return container.querySelector(
      'input[type="password"]'
    ) as HTMLInputElement;
  }

  const chatKeys = () =>
    setConfig.mock.calls.map(
      ([config]) =>
        config.chat_model.properties.find((p: any) => p.id === 'api_key').value
    );

  it('posts nothing while a key is being typed, and the new key on blur', async () => {
    const input = await renderGeneral();

    await act(async () => {
      fireEvent.change(input, { target: { value: 'sk-new' } });
    });
    expect(setConfig).not.toHaveBeenCalled();

    await act(async () => {
      fireEvent.blur(input);
    });
    expect(chatKeys()).toEqual(['sk-new']);
  });

  it('never posts a stray keystroke that was undone', async () => {
    const input = await renderGeneral();

    await act(async () => {
      fireEvent.change(input, { target: { value: 'x' } });
      fireEvent.change(input, { target: { value: SECRET_MASK } });
      fireEvent.blur(input);
    });

    expect(setConfig).not.toHaveBeenCalled();
  });
});

describe('Claude and ACP key edits', () => {
  const unlocked = { locked: false, value: '' };

  function setAgentCapabilities() {
    NBIAPI.config.capabilities = {
      nbi_user_config_dir: '/home/user/.jupyter/nbi',
      llm_providers: [],
      chat_models: [],
      inline_completion_models: [],
      claude_settings: {
        enabled: true,
        api_key: SECRET_MASK,
        base_url: '',
        chat_model: '',
        inline_completion_model: '',
        tools: [],
        setting_sources: []
      },
      acp_settings: {
        enabled: true,
        api_key: SECRET_MASK,
        base_url: '',
        agent: 'codex'
      },
      feature_policies: new Proxy(
        {},
        { get: () => ({ enabled: true, locked: false }) }
      ),
      setting_locks: new Proxy({}, { get: () => unlocked })
    };
  }

  it.each([
    ['claude', 'chat-model-id-input', 'claude_settings'],
    ['acp', 'acp-api-key-input', 'acp_settings']
  ])(
    'the %s key is posted when its field loses focus, not while typing',
    async (tabId, inputName, settingsKey) => {
      setAgentCapabilities();
      const setConfig = jest
        .spyOn(NBIAPI, 'setConfig')
        .mockResolvedValue(undefined);
      const tab = SETTINGS_TABS.find(candidate => candidate.id === tabId)!;
      let container!: HTMLElement;
      await act(async () => {
        ({ container } = render(
          tab.render({
            onSave: () => undefined,
            onEditMCPConfigClicked: () => undefined
          } as any)
        ));
      });
      const input = container.querySelector(
        `input[name="${inputName}"][type="password"]`
      ) as HTMLInputElement;
      setConfig.mockClear();

      await act(async () => {
        fireEvent.change(input, { target: { value: 'sk-new' } });
      });
      expect(setConfig).not.toHaveBeenCalled();

      await act(async () => {
        fireEvent.blur(input);
      });
      const keys = setConfig.mock.calls.map(
        ([config]) => config[settingsKey].api_key
      );
      expect(keys).toEqual(['sk-new']);
      setConfig.mockRestore();
    }
  );
});

describe('Base URL changes', () => {
  const unlocked = { locked: false, value: '' };

  function setAgentCapabilities() {
    NBIAPI.config.capabilities = {
      nbi_user_config_dir: '/home/user/.jupyter/nbi',
      llm_providers: [],
      chat_models: [],
      inline_completion_models: [],
      claude_settings: {
        enabled: true,
        api_key: SECRET_MASK,
        base_url: 'https://old.example',
        chat_model: '',
        inline_completion_model: '',
        tools: [],
        setting_sources: []
      },
      acp_settings: {
        enabled: true,
        api_key: SECRET_MASK,
        base_url: 'https://old.example',
        agent: 'codex'
      },
      feature_policies: new Proxy(
        {},
        { get: () => ({ enabled: true, locked: false }) }
      ),
      setting_locks: new Proxy({}, { get: () => unlocked })
    };
  }

  const cases = [
    ['claude', 'chat-model-id-input', 'claude_settings'],
    ['acp', 'acp-base-url-input', 'acp_settings']
  ];

  async function renderAgent(tabId: string, baseUrlName: string) {
    setAgentCapabilities();
    const setConfig = jest
      .spyOn(NBIAPI, 'setConfig')
      .mockResolvedValue(undefined);
    const tab = SETTINGS_TABS.find(candidate => candidate.id === tabId)!;
    let container!: HTMLElement;
    await act(async () => {
      ({ container } = render(
        tab.render({
          onSave: () => undefined,
          onEditMCPConfigClicked: () => undefined
        } as any)
      ));
    });
    const baseUrl = container.querySelector(
      `input[name="${baseUrlName}"][type="text"]`
    ) as HTMLInputElement;
    const key = container.querySelector(
      'input[type="password"]'
    ) as HTMLInputElement;
    setConfig.mockClear();
    return { setConfig, baseUrl, key };
  }

  it.each(cases)(
    'the %s key is cleared with a changed Base URL, once it is committed',
    async (tabId, baseUrlName, settingsKey) => {
      const { setConfig, baseUrl, key } = await renderAgent(tabId, baseUrlName);

      await act(async () => {
        fireEvent.change(baseUrl, { target: { value: 'https://new.example' } });
      });
      expect(setConfig).not.toHaveBeenCalled();
      expect(key.value).toBe(SECRET_MASK);

      await act(async () => {
        fireEvent.blur(baseUrl);
      });
      const saved = setConfig.mock.calls.map(([config]) => config[settingsKey]);
      expect(saved.length).toBeGreaterThan(0);
      for (const settings of saved) {
        expect(settings.base_url).toBe('https://new.example');
        expect(settings.api_key).toBe('');
      }
      expect(key.value).toBe('');
      setConfig.mockRestore();
    }
  );

  it.each(cases)(
    'the %s key is kept when the Base URL is edited back to what it was',
    async (tabId, baseUrlName) => {
      const { setConfig, baseUrl, key } = await renderAgent(tabId, baseUrlName);

      await act(async () => {
        fireEvent.change(baseUrl, { target: { value: 'https://new.example' } });
        fireEvent.change(baseUrl, { target: { value: 'https://old.example' } });
        fireEvent.blur(baseUrl);
      });

      expect(setConfig).not.toHaveBeenCalled();
      expect(key.value).toBe(SECRET_MASK);
      setConfig.mockRestore();
    }
  );

  it.each(cases)(
    'the %s key is kept when a typed key goes with a new Base URL',
    async (tabId, baseUrlName, settingsKey) => {
      const { setConfig, baseUrl, key } = await renderAgent(tabId, baseUrlName);

      await act(async () => {
        fireEvent.change(key, { target: { value: 'sk-typed' } });
        fireEvent.blur(key);
      });
      await act(async () => {
        fireEvent.change(baseUrl, { target: { value: 'https://new.example' } });
        fireEvent.blur(baseUrl);
      });

      const last = setConfig.mock.calls[setConfig.mock.calls.length - 1][0];
      expect(last[settingsKey].api_key).toBe('sk-typed');
      expect(last[settingsKey].base_url).toBe('https://new.example');
      setConfig.mockRestore();
    }
  );
});

describe('General tab Base URL', () => {
  let setConfig: jest.SpyInstance;

  beforeEach(() => {
    setCapabilities();
    for (const list of [
      NBIAPI.config.capabilities.chat_models,
      NBIAPI.config.capabilities.inline_completion_models
    ]) {
      for (const model of list) {
        model.properties.push({
          id: 'base_url',
          name: 'Base URL',
          description: 'Base URL',
          value: 'https://old.example',
          optional: true,
          secret: false
        });
      }
    }
    setConfig = jest.spyOn(NBIAPI, 'setConfig').mockResolvedValue(undefined);
  });

  afterEach(() => {
    setConfig.mockRestore();
  });

  async function renderGeneral() {
    const general = SETTINGS_TABS.find(tab => tab.id === 'general')!;
    let container!: HTMLElement;
    await act(async () => {
      ({ container } = render(general.render({ onSave: () => undefined })));
    });
    setConfig.mockClear();
    const inputs = Array.from(container.querySelectorAll('input'));
    return {
      key: container.querySelector(
        'input[type="password"]'
      ) as HTMLInputElement,
      baseUrl: inputs.find(
        input => input.value === 'https://old.example'
      ) as HTMLInputElement
    };
  }

  const chatProps = () =>
    setConfig.mock.calls.map(([config]) => config.chat_model.properties);

  it('holds a changed Base URL back until the field loses focus', async () => {
    const { baseUrl } = await renderGeneral();

    await act(async () => {
      fireEvent.change(baseUrl, { target: { value: 'https://new.example' } });
    });
    expect(setConfig).not.toHaveBeenCalled();
  });

  it('clears the masked key together with a committed Base URL change', async () => {
    const { baseUrl, key } = await renderGeneral();

    await act(async () => {
      fireEvent.change(baseUrl, { target: { value: 'https://new.example' } });
      fireEvent.blur(baseUrl);
    });

    const saved = chatProps();
    expect(saved.length).toBeGreaterThan(0);
    for (const properties of saved) {
      expect(properties).toEqual([
        { id: 'api_key', value: '' },
        { id: 'model_id', value: 'gpt' },
        { id: 'base_url', value: 'https://new.example' }
      ]);
    }
    expect(key.value).toBe('');
  });

  it('keeps the masked key when the Base URL is committed unchanged', async () => {
    const { baseUrl, key } = await renderGeneral();

    await act(async () => {
      fireEvent.change(baseUrl, { target: { value: 'https://new.example' } });
      fireEvent.change(baseUrl, { target: { value: 'https://old.example' } });
      fireEvent.blur(baseUrl);
    });

    expect(setConfig).not.toHaveBeenCalled();
    expect(key.value).toBe(SECRET_MASK);
  });
});

describe('General tab model change', () => {
  const EXT = 'ext-provider';

  function extModel(id: string, extra: string) {
    return {
      provider: EXT,
      id,
      name: id,
      context_window: 0,
      properties: [
        {
          id: 'api_key',
          name: 'API key',
          description: 'API key',
          value: SECRET_MASK,
          optional: false,
          secret: true
        },
        {
          id: 'extra',
          name: 'Extra',
          description: 'Extra',
          value: extra,
          optional: true,
          secret: false
        }
      ]
    };
  }

  function setExtensionCapabilities() {
    setCapabilities();
    const caps = NBIAPI.config.capabilities;
    caps.llm_providers = [{ id: EXT, name: 'Extension' }];
    caps.chat_models = [extModel('m1', 'one'), extModel('m2', 'two')];
    caps.inline_completion_models = [extModel('i1', 'inline-one')];
    caps.chat_model = {
      provider: EXT,
      model: 'm1',
      properties: [{ id: 'api_key', value: SECRET_MASK }]
    };
    caps.inline_completion_model = {
      provider: EXT,
      model: 'i1',
      properties: [{ id: 'api_key', value: SECRET_MASK }]
    };
  }

  it('posts the chosen model its own properties, not the previous ones', async () => {
    setExtensionCapabilities();
    const setConfig = jest
      .spyOn(NBIAPI, 'setConfig')
      .mockResolvedValue(undefined);
    const general = SETTINGS_TABS.find(tab => tab.id === 'general')!;

    let container!: HTMLElement;
    await act(async () => {
      ({ container } = render(general.render({ onSave: () => undefined })));
    });
    setConfig.mockClear();

    const select = Array.from(container.querySelectorAll('select')).find(
      candidate => candidate.value === 'm1'
    )!;
    await act(async () => {
      fireEvent.change(select, { target: { value: 'm2' } });
    });

    const saved = setConfig.mock.calls.map(([config]) => config);
    const last = saved[saved.length - 1];
    expect(last.chat_model.model).toBe('m2');
    expect(last.chat_model.properties).toEqual([
      { id: 'api_key', value: SECRET_MASK },
      { id: 'extra', value: 'two' }
    ]);
    // Every save of the new model carries its properties; none pairs the
    // previous model's list with the new id.
    for (const config of saved.filter(c => c.chat_model.model === 'm2')) {
      expect(config.chat_model.properties).toEqual(last.chat_model.properties);
    }
    setConfig.mockRestore();
  });
});

describe('ModelPropertyField key edits', () => {
  function renderKey(
    onChange: (value: string) => void,
    value = SECRET_MASK,
    optional = true
  ) {
    const { container } = render(
      <ModelPropertyField
        property={{
          id: 'api_key',
          name: 'API key',
          description: 'API key',
          value,
          optional,
          secret: true
        }}
        inputName="chat-model-id-input"
        onChange={onChange}
      />
    );
    return container.querySelector('input') as HTMLInputElement;
  }

  it('drops the mask from text typed after it', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: `${SECRET_MASK}abc` } });
    fireEvent.blur(input);

    expect(onChange).toHaveBeenCalledWith('abc');
  });

  it('keeps the mask when part of it is deleted', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: SECRET_MASK.slice(0, -1) } });
    expect(input.value).toBe(SECRET_MASK);
    fireEvent.blur(input);

    expect(onChange).not.toHaveBeenCalled();
  });

  it('clears the key when the whole field is emptied', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: '' } });
    fireEvent.blur(input);

    expect(onChange).toHaveBeenCalledWith('');
  });

  it('takes a key typed into an empty field as typed', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange, '');

    fireEvent.change(input, { target: { value: 'sk-a*b' } });
    fireEvent.blur(input);

    expect(onChange).toHaveBeenCalledWith('sk-a*b');
  });

  it('holds an edit back until the field loses focus', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: 'x' } });

    expect(input.value).toBe('x');
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.blur(input);

    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith('x');
  });

  it('saves on Enter', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: 'x' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    expect(onChange).toHaveBeenCalledWith('x');
  });

  it('leaves the stored key alone when an accidental keystroke is undone', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: 'x' } });
    // Ctrl+Z puts the mask back in the field.
    fireEvent.change(input, { target: { value: SECRET_MASK } });
    fireEvent.blur(input);

    expect(input.value).toBe(SECRET_MASK);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('does not save on the Enter that confirms an IME composition', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: 'x' } });
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true });

    expect(onChange).not.toHaveBeenCalled();
  });

  it('restores the saved key on Escape', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: 'x' } });
    fireEvent.keyDown(input, { key: 'Escape' });
    fireEvent.blur(input);

    expect(input.value).toBe(SECRET_MASK);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('shows the required error once the key is handed over, not while typing', () => {
    const input = renderKey(jest.fn(), '', false);
    const row = input.parentElement!;

    fireEvent.change(input, { target: { value: 'a' } });
    expect(row.textContent).not.toContain('API key is required.');

    fireEvent.change(input, { target: { value: '' } });
    fireEvent.blur(input);
    expect(row.textContent).toContain('API key is required.');
  });

  it('asks browsers and password managers to leave the field alone', () => {
    const input = renderKey(() => undefined);

    expect(input.type).toBe('password');
    expect(input.getAttribute('autocomplete')).toBe('new-password');
    expect(input.getAttribute('data-1p-ignore')).not.toBeNull();
    expect(input.getAttribute('data-lpignore')).toBe('true');
  });
});

describe('A key edit when the panel goes away', () => {
  let setConfig: jest.SpyInstance;

  beforeEach(() => {
    setCapabilities();
    setConfig = jest.spyOn(NBIAPI, 'setConfig').mockResolvedValue(undefined);
  });

  afterEach(() => {
    setConfig.mockRestore();
    document.body.innerHTML = '';
  });

  // The panel widget around the General tab, with the cursor in the key field
  // and a key pasted that has not been handed over yet. Lumino is not loaded
  // in these tests, so the widget's hooks are called as it would call them.
  async function pastedKey() {
    const panel = new SettingsPanel({
      onSave: () => undefined,
      onEditMCPConfigClicked: () => undefined
    });
    document.body.appendChild(panel.node);
    const general = SETTINGS_TABS.find(tab => tab.id === 'general')!;
    let unmount: () => void = () => undefined;
    await act(async () => {
      ({ unmount } = render(general.render({ onSave: () => undefined }), {
        container: panel.node
      }));
    });
    panel.reactUnmount = unmount;
    setConfig.mockClear();
    const input = panel.node.querySelector(
      'input[type="password"]'
    ) as HTMLInputElement;
    await act(async () => {
      input.focus();
      fireEvent.change(input, { target: { value: 'sk-pasted' } });
    });
    expect(setConfig).not.toHaveBeenCalled();
    return { panel: panel as any, input };
  }

  const chatKeys = () =>
    setConfig.mock.calls.map(
      ([config]) =>
        config.chat_model.properties.find((p: any) => p.id === 'api_key').value
    );

  it('saves the pasted key before the panel is detached', async () => {
    const { panel } = await pastedKey();

    await act(async () => {
      panel.onBeforeDetach({ type: 'before-detach' });
    });

    expect(chatKeys()).toEqual(['sk-pasted']);
  });

  it('saves the pasted key before the panel is hidden', async () => {
    const { panel } = await pastedKey();

    await act(async () => {
      panel.onBeforeHide({ type: 'before-hide' });
    });

    expect(chatKeys()).toEqual(['sk-pasted']);
  });

  it('saves nothing on close when the edit was undone', async () => {
    const { panel, input } = await pastedKey();

    await act(async () => {
      fireEvent.change(input, { target: { value: SECRET_MASK } });
      panel.onBeforeDetach({ type: 'before-detach' });
    });

    expect(setConfig).not.toHaveBeenCalled();
  });

  it('leaves focus outside the panel alone', () => {
    const outside = document.createElement('input');
    const root = document.createElement('div');
    document.body.append(root, outside);
    outside.focus();
    const blur = jest.spyOn(outside, 'blur');

    commitPendingEdit(root);

    expect(blur).not.toHaveBeenCalled();
  });
});
