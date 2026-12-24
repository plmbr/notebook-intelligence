// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

/**
 * Checks `condition` immediately, then every `intervalMs`, until it returns true
 * (resolves true) or `timeoutMs` elapses (resolves false). A check that throws
 * counts as false. The condition is checked once more at the timeout, and no
 * further checks run once the promise settles.
 */
export function pollUntil(
  condition: () => boolean,
  intervalMs: number,
  timeoutMs: number
): Promise<boolean> {
  return new Promise<boolean>(resolve => {
    let pollTimer: ReturnType<typeof setTimeout> | undefined;

    const finish = (result: boolean) => {
      clearTimeout(pollTimer);
      clearTimeout(timeoutTimer);
      resolve(result);
    };

    const holds = () => {
      try {
        return condition();
      } catch {
        return false;
      }
    };

    const check = () => {
      if (holds()) {
        finish(true);
      } else {
        pollTimer = setTimeout(check, intervalMs);
      }
    };

    const timeoutTimer = setTimeout(() => finish(holds()), timeoutMs);
    check();
  });
}
