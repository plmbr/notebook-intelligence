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
  ModelPropertyField,
  SETTINGS_TABS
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
  function renderKey(onChange: (value: string) => void, value = SECRET_MASK) {
    const { container } = render(
      <ModelPropertyField
        property={{
          id: 'api_key',
          name: 'API key',
          description: 'API key',
          value,
          optional: true,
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

    expect(onChange).toHaveBeenCalledWith('abc');
  });

  it('keeps the mask when part of it is deleted', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: SECRET_MASK.slice(0, -1) } });

    expect(onChange).toHaveBeenCalledWith(SECRET_MASK);
  });

  it('clears the key when the whole field is emptied', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange);

    fireEvent.change(input, { target: { value: '' } });

    expect(onChange).toHaveBeenCalledWith('');
  });

  it('takes a key typed into an empty field as typed', () => {
    const onChange = jest.fn();
    const input = renderKey(onChange, '');

    fireEvent.change(input, { target: { value: 'sk-a*b' } });

    expect(onChange).toHaveBeenCalledWith('sk-a*b');
  });

  it('asks browsers and password managers to leave the field alone', () => {
    const input = renderKey(() => undefined);

    expect(input.type).toBe('password');
    expect(input.getAttribute('autocomplete')).toBe('new-password');
    expect(input.getAttribute('data-1p-ignore')).not.toBeNull();
    expect(input.getAttribute('data-lpignore')).toBe('true');
  });
});
