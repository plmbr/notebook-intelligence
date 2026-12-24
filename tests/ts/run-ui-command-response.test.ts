// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { runUICommandResponseData } from '../../src/run-ui-command-response';

describe('runUICommandResponseData', () => {
  it.each([
    ['undefined', undefined],
    ['null', null]
  ])('sends void for %s', (_label, result) => {
    expect(runUICommandResponseData('cb-1', result)).toEqual({
      callback_id: 'cb-1',
      result: 'void'
    });
  });

  it.each([
    ['zero cells', 0],
    ['empty cell output', ''],
    ['notebook not found', false]
  ])('passes falsy %s through unchanged', (_label, result) => {
    expect(runUICommandResponseData('cb-1', result).result).toBe(result);
  });

  it('passes other results through unchanged', () => {
    const value = { cellIndex: 3 };
    expect(runUICommandResponseData('cb-1', value).result).toBe(value);
    expect(runUICommandResponseData('cb-1', 'out').result).toBe('out');
    expect(runUICommandResponseData('cb-1', true).result).toBe(true);
  });

  it('replaces a result that cannot be serialized', () => {
    const cyclic: Record<string, unknown> = {};
    cyclic.self = cyclic;
    expect(runUICommandResponseData('cb-1', cyclic).result).toBe(
      'Could not serialize the result'
    );
  });
});
