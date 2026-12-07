// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { nextSecretValue, SECRET_MASK } from '../../src/secret-mask';

describe('nextSecretValue', () => {
  it('passes an edit through when the field is not showing the mask', () => {
    expect(nextSecretValue('sk-abc', 'sk-abcd')).toBe('sk-abcd');
    expect(nextSecretValue('', 'sk-a')).toBe('sk-a');
    expect(nextSecretValue('sk-a*', 'sk-a')).toBe('sk-a');
  });

  it('replaces the mask with what is typed over the selected mask', () => {
    expect(nextSecretValue(SECRET_MASK, 's')).toBe('s');
    expect(nextSecretValue(SECRET_MASK, 'sk-a*b')).toBe('sk-a*b');
  });

  it('drops the mask from text typed before or after it', () => {
    expect(nextSecretValue(SECRET_MASK, `${SECRET_MASK}abc`)).toBe('abc');
    expect(nextSecretValue(SECRET_MASK, `abc${SECRET_MASK}`)).toBe('abc');
  });

  it('drops the mask from text typed into the middle of it', () => {
    expect(nextSecretValue(SECRET_MASK, '***x*****')).toBe('x');
    expect(nextSecretValue(SECRET_MASK, '*xyz*******')).toBe('xyz');
  });

  it('drops what is left of the mask when typing replaces part of it', () => {
    expect(nextSecretValue(SECRET_MASK, 'x*****')).toBe('x');
    expect(nextSecretValue(SECRET_MASK, '**x**')).toBe('x');
    expect(nextSecretValue(SECRET_MASK, '***sk-a*b**')).toBe('sk-a*b');
  });

  it('keeps the mask when only part of it is deleted', () => {
    expect(nextSecretValue(SECRET_MASK, SECRET_MASK.slice(1))).toBe(
      SECRET_MASK
    );
    expect(nextSecretValue(SECRET_MASK, '*')).toBe(SECRET_MASK);
  });

  it('clears the field when everything is deleted', () => {
    expect(nextSecretValue(SECRET_MASK, '')).toBe('');
  });
});
