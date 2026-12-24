// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

export interface IRunUICommandResponseData {
  callback_id: string;
  result: unknown;
}

/**
 * The payload the chat sidebar sends back for a backend `RunUICommand`.
 *
 * Only `undefined` and `null` become `'void'`. `0`, `''` and `false` are
 * real answers (no cells, no output, notebook not found), so they reach the
 * backend unchanged (#562).
 */
export function runUICommandResponseData(
  callbackId: string,
  result: unknown
): IRunUICommandResponseData {
  const data: IRunUICommandResponseData = {
    callback_id: callbackId,
    result: result === undefined || result === null ? 'void' : result
  };

  try {
    JSON.stringify(data);
  } catch (error) {
    data.result = 'Could not serialize the result';
  }

  return data;
}
