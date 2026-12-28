// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { ClaudeApiKeyField } from '../../src/components/settings-panel';

describe('ClaudeApiKeyField', () => {
  it('masks the key by default and toggles visibility without changing it', () => {
    const onChange = jest.fn();
    render(
      <ClaudeApiKeyField value="test-key" locked={false} onChange={onChange} />
    );

    const input = screen.getByLabelText('API Key (optional)');
    expect(input).toHaveAttribute('type', 'password');
    expect(input).toHaveValue('test-key');

    fireEvent.click(screen.getByRole('button', { name: 'Show API key' }));
    expect(input).toHaveAttribute('type', 'text');
    expect(input).toHaveValue('test-key');

    fireEvent.click(screen.getByRole('button', { name: 'Hide API key' }));
    expect(input).toHaveAttribute('type', 'password');
    expect(input).toHaveValue('test-key');
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: 'edited-key' } });
    expect(onChange).toHaveBeenCalledWith('edited-key');
  });

  it('keeps an environment-locked key blank with no reveal button', () => {
    render(<ClaudeApiKeyField value="test-key" locked onChange={jest.fn()} />);

    const input = screen.getByLabelText('API Key (optional)');
    expect(input).toBeDisabled();
    expect(input).toHaveValue('');
    expect(input).toHaveAttribute('placeholder', 'Locked by ANTHROPIC_API_KEY');
    expect(screen.queryByRole('button')).toBeNull();
  });
});
