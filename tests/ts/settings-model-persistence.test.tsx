// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

jest.mock('../../src/components/readiness-card', () => ({
  ReadinessCard: () => null
}));
jest.mock('../../src/notebook-kernels', () => ({
  sharedKernelSpecManager: () => ({ ready: Promise.resolve() }),
  listChatbookBackendProfiles: () => [],
  resolveChatbookBackendProfile: () => ({
    kernelName: 'python3',
    displayName: 'Python 3',
    language: 'python'
  })
}));

import { NBIAPI } from '../../src/api';
import { SettingsPanel } from '../../src/components/settings-panel';

function properties(prefix: string) {
  return [
    { id: 'model_id', name: 'Model ID', value: `${prefix}-model` },
    { id: 'base_url', name: 'URL', value: `https://${prefix}.example.test/v1` },
    { id: 'api_key', name: 'Token', value: `${prefix}-test-token` }
  ].map(property => ({ ...property, description: `${prefix}-${property.id}` }));
}

function expectModelValues(prefix: string) {
  for (const property of properties(prefix)) {
    expect(screen.getByPlaceholderText(property.description)).toHaveValue(
      property.value
    );
  }
}

describe('General model settings across tab switches', () => {
  let save: jest.SpyInstance;
  let onSave: jest.Mock;

  beforeEach(() => {
    onSave = jest.fn();
    save = jest.spyOn(NBIAPI, 'setConfig').mockImplementation(async config => {
      // Model a completed save and capabilities refresh, including the
      // provider catalog values the next General mount reads.
      Object.assign(NBIAPI.config.capabilities, config);
      for (const [key, catalog] of [
        ['chat_model', 'chat_models'],
        ['inline_completion_model', 'inline_completion_models']
      ]) {
        if (!config[key]) {
          continue;
        }
        for (const model of NBIAPI.config.capabilities[catalog]) {
          if (
            model.provider === config[key].provider &&
            model.id === config[key].model
          ) {
            model.properties = model.properties.map((property: any) => ({
              ...property,
              value:
                config[key].properties.find(
                  (saved: any) => saved.id === property.id
                )?.value ?? ''
            }));
          }
        }
      }
      NBIAPI.configChanged.emit();
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  function openSettings(provider: string) {
    const chat = {
      provider,
      model: `${provider}-chat-model`,
      properties: properties('chat')
    };
    const inline = {
      provider,
      model: `${provider}-inline-completion-model`,
      properties: properties('inline')
    };
    NBIAPI.config.capabilities = {
      nbi_user_config_dir: '/tmp/nbi-test-config',
      default_chat_mode: 'ask',
      llm_providers: [{ id: provider, name: provider }],
      chat_model: chat,
      inline_completion_model: inline,
      chat_models: [{ ...chat, id: chat.model, name: 'Chat' }],
      inline_completion_models: [
        { ...inline, id: inline.model, name: 'Inline' }
      ]
    };
    const panel = new SettingsPanel({
      onSave,
      onEditMCPConfigClicked: jest.fn()
    });
    return render(<React.StrictMode>{panel.render()}</React.StrictMode>);
  }

  it.each(['openai-compatible', 'litellm-compatible'])(
    'keeps %s values without saving when opening or returning from Chatbook',
    async provider => {
      openSettings(provider);
      expectModelValues('chat');
      expectModelValues('inline');
      expect(save).not.toHaveBeenCalled();

      for (let i = 0; i < 2; i++) {
        fireEvent.click(screen.getByRole('tab', { name: 'Chatbook' }));
        await screen.findByText('Backend kernel');
        fireEvent.click(screen.getByRole('tab', { name: 'General' }));
        expectModelValues('chat');
        expectModelValues('inline');
      }
      expect(save).not.toHaveBeenCalled();
      expect(onSave).not.toHaveBeenCalled();
    }
  );

  it.each(['chat', 'inline'])(
    'saves edited %s properties and keeps them after returning from Chatbook',
    async prefix => {
      openSettings('openai-compatible');
      for (const property of properties(prefix)) {
        fireEvent.change(screen.getByPlaceholderText(property.description), {
          target: { value: `${property.value}-edited` }
        });
      }
      await waitFor(() => expect(onSave).toHaveBeenCalledTimes(3));
      expect(save).toHaveBeenCalledTimes(3);
      const key = prefix === 'chat' ? 'chat_model' : 'inline_completion_model';
      expect(save.mock.calls[2][0][key].properties).toEqual(
        properties(prefix).map(({ id, value }) => ({
          id,
          value: `${value}-edited`
        }))
      );

      fireEvent.click(screen.getByRole('tab', { name: 'Chatbook' }));
      await screen.findByText('Backend kernel');
      fireEvent.click(screen.getByRole('tab', { name: 'General' }));
      for (const property of properties(prefix)) {
        expect(screen.getByPlaceholderText(property.description)).toHaveValue(
          `${property.value}-edited`
        );
      }
      expectModelValues(prefix === 'chat' ? 'inline' : 'chat');
      expect(save).toHaveBeenCalledTimes(3);
    }
  );

  it('still saves an intentional provider change to None', async () => {
    const { container } = openSettings('openai-compatible');
    const providerSelect = container.querySelector(
      'option[value="openai-compatible"]'
    )!.parentElement!;
    fireEvent.change(providerSelect, { target: { value: 'none' } });

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0].chat_model).toMatchObject({
      provider: 'none',
      properties: []
    });
    expectModelValues('inline');
  });
});
