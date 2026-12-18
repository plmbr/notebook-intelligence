// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

import { pollUntil } from '../../src/poll-until';

describe('pollUntil', () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('resolves true immediately when the condition already holds', async () => {
    const condition = jest.fn(() => true);
    await expect(pollUntil(condition, 200, 10000)).resolves.toBe(true);
    expect(condition).toHaveBeenCalledTimes(1);
    expect(jest.getTimerCount()).toBe(0);
  });

  it('resolves true once the condition passes and stops polling', async () => {
    let calls = 0;
    const condition = jest.fn(() => ++calls === 3);
    const result = pollUntil(condition, 200, 10000);

    jest.advanceTimersByTime(400);
    await expect(result).resolves.toBe(true);
    expect(condition).toHaveBeenCalledTimes(3);
    expect(jest.getTimerCount()).toBe(0);

    jest.advanceTimersByTime(20000);
    expect(condition).toHaveBeenCalledTimes(3);
  });

  it('resolves false at the timeout and stops polling', async () => {
    const condition = jest.fn(() => false);
    let settled: boolean | undefined;
    const result = pollUntil(condition, 200, 10000).then(value => {
      settled = value;
      return value;
    });

    jest.advanceTimersByTime(9999);
    await Promise.resolve();
    expect(settled).toBeUndefined();

    jest.advanceTimersByTime(1);
    await expect(result).resolves.toBe(false);
    expect(jest.getTimerCount()).toBe(0);

    const callsAtTimeout = condition.mock.calls.length;
    jest.advanceTimersByTime(60000);
    expect(condition).toHaveBeenCalledTimes(callsAtTimeout);
  });

  it('keeps polling when the condition throws', async () => {
    let calls = 0;
    const condition = jest.fn(() => {
      calls++;
      if (calls < 3) {
        throw new Error('not ready');
      }
      return true;
    });
    const result = pollUntil(condition, 200, 10000);

    jest.advanceTimersByTime(400);
    await expect(result).resolves.toBe(true);
    expect(condition).toHaveBeenCalledTimes(3);
    expect(jest.getTimerCount()).toBe(0);
  });

  it('checks the condition once more when the timeout fires', async () => {
    const deadline = Date.now() + 10000;
    const condition = jest.fn(() => Date.now() >= deadline);
    const result = pollUntil(condition, 200, 10000);

    jest.advanceTimersByTime(10000);
    await expect(result).resolves.toBe(true);
    expect(jest.getTimerCount()).toBe(0);
  });
});
