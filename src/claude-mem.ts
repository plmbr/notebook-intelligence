// Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

export const CLAUDE_MEM_LOCAL_MCP_COMMAND = 'npx';
export const CLAUDE_MEM_LOCAL_MCP_ARGS = [
  '-y',
  'claude-mem@17.18.1',
  'mcp'
] as const;
export const CLAUDE_MEM_LOCAL_MCP_INSTALL_COMMAND = 'npx claude-mem install';
export const CLAUDE_MEM_HOSTED_MCP_URL = 'https://cmem.ai/api/mcp';
export const CLAUDE_MEM_HOSTED_OAUTH_REGISTER_URL =
  'https://cmem.ai/oauth/register';

const MAX_SCRUB_PASSES = 8;
const MAX_SCRUB_INPUT_CHARS = 262144;
const MAX_SCRUB_STEPS_CAP = 524288;

export interface IClaudeMemMcpServerSnippet {
  enabled: boolean;
  transport: 'stdio' | 'streamable-http';
  command?: string;
  args?: string[];
  url?: string;
  auth?: string;
  oauthRegisterUrl?: string;
  requiresApiKey: boolean;
  setupCommand?: string;
}

export interface IClaudeMemMcpPresets {
  claudeMemLocal: IClaudeMemMcpServerSnippet;
  claudeMemHosted: IClaudeMemMcpServerSnippet;
}

export interface IScrubResult {
  text: string;
  ok: boolean;
  truncated: boolean;
  passExhausted: boolean;
}

export interface IStripPrivateOptions {
  maxSteps?: number;
  maxPasses?: number;
}

const SECRET_PATTERNS: Array<[RegExp, string]> = [
  [
    /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----/gi,
    '[REDACTED_PEM]'
  ],
  [/-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*/gi, '[REDACTED_PEM]'],
  [/\bBearer\s+[A-Za-z0-9._~+/=-]{6,}/gi, '[REDACTED]'],
  [
    /(?<![A-Za-z0-9])sk-(?:proj-|ant-[a-z0-9]+-|live-|test-)?[A-Za-z0-9_-]{8,}(?![A-Za-z0-9])/gi,
    '[REDACTED]'
  ],
  [
    /(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{12,}(?![A-Za-z0-9])/gi,
    '[REDACTED]'
  ],
  [/(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9_]{8,}(?![A-Za-z0-9])/gi, '[REDACTED]'],
  [/(?<![A-Za-z0-9])AIza[A-Za-z0-9_-]{12,}(?![A-Za-z0-9])/gi, '[REDACTED]'],
  [/(?<![A-Za-z0-9])AKIA[A-Z0-9]{12,}(?![A-Za-z0-9])/gi, '[REDACTED]'],
  [/(?<![A-Za-z0-9])xox[bpas]-[A-Za-z0-9-]{8,}(?![A-Za-z0-9])/gi, '[REDACTED]']
];

export function getClaudeMemMcpPresets(enabled = false): IClaudeMemMcpPresets {
  return {
    claudeMemLocal: {
      enabled: Boolean(enabled),
      transport: 'stdio',
      command: CLAUDE_MEM_LOCAL_MCP_COMMAND,
      args: [...CLAUDE_MEM_LOCAL_MCP_ARGS],
      requiresApiKey: false,
      setupCommand: CLAUDE_MEM_LOCAL_MCP_INSTALL_COMMAND
    },
    claudeMemHosted: {
      enabled: Boolean(enabled),
      transport: 'streamable-http',
      url: CLAUDE_MEM_HOSTED_MCP_URL,
      auth: 'oauth2.1-pkce',
      oauthRegisterUrl: CLAUDE_MEM_HOSTED_OAUTH_REGISTER_URL,
      requiresApiKey: false
    }
  };
}

export function getClaudeMemPasteSnippet(
  transport: 'stdio' | 'http' = 'stdio'
): string {
  if (transport === 'http') {
    return JSON.stringify(
      {
        'claude-mem': {
          url: CLAUDE_MEM_HOSTED_MCP_URL,
          transport: 'http'
        }
      },
      null,
      2
    );
  }
  return JSON.stringify(
    {
      'claude-mem': {
        command: CLAUDE_MEM_LOCAL_MCP_COMMAND,
        args: [...CLAUDE_MEM_LOCAL_MCP_ARGS]
      }
    },
    null,
    2
  );
}

function isAsciiWhitespace(ch: string): boolean {
  return ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r' || ch === '\f';
}

function matchesAsciiCi(
  input: string,
  index: number,
  targetLower: string
): boolean {
  if (index + targetLower.length > input.length) {
    return false;
  }
  return (
    input.slice(index, index + targetLower.length).toLowerCase() === targetLower
  );
}

interface ITagScanResult {
  exceeded: boolean;
  closed: boolean;
  hitLt: boolean;
  pos: number;
  selfClosing: boolean;
}

function scanTagEnd(
  input: string,
  startPos: number,
  stepsRef: { count: number },
  maxSteps: number,
  allowSelfClosing: boolean
): ITagScanResult {
  let pos = startPos;
  let quote: string | null = null;
  let prevNonSpace = '';
  while (pos < input.length) {
    stepsRef.count += 1;
    if (stepsRef.count > maxSteps) {
      return {
        exceeded: true,
        closed: false,
        hitLt: false,
        pos,
        selfClosing: false
      };
    }
    const ch = input[pos];
    if (quote !== null) {
      if (ch === quote) {
        quote = null;
      }
      pos += 1;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      prevNonSpace = ch;
      pos += 1;
      continue;
    }
    if (ch === '>') {
      return {
        exceeded: false,
        closed: true,
        hitLt: false,
        pos: pos + 1,
        selfClosing: allowSelfClosing && prevNonSpace === '/'
      };
    }
    if (ch === '<') {
      return {
        exceeded: false,
        closed: false,
        hitLt: true,
        pos,
        selfClosing: false
      };
    }
    if (!isAsciiWhitespace(ch)) {
      prevNonSpace = ch;
    }
    pos += 1;
  }
  return {
    exceeded: false,
    closed: false,
    hitLt: false,
    pos,
    selfClosing: false
  };
}

function isReconstructedSpan(
  origIndex: number[],
  start: number,
  endExclusive: number
): boolean {
  if (endExclusive <= start) {
    return false;
  }
  return (
    origIndex[endExclusive - 1] - origIndex[start] !== endExclusive - 1 - start
  );
}

function appendRange(
  charsOut: string[],
  idxOut: number[],
  input: string,
  origIndex: number[],
  start: number,
  end: number
): void {
  if (start < 0 || end <= start) {
    return;
  }
  for (let i = start; i < end; i += 1) {
    charsOut.push(input[i]);
    idxOut.push(origIndex[i]);
  }
}

interface IScrubPassResult {
  ok: boolean;
  truncated: boolean;
  removedClosed: boolean;
  text: string;
  origIndex: number[];
}

function runPrivateScrubPass(
  input: string,
  origIndex: number[],
  stepsRef: { count: number },
  maxSteps: number
): IScrubPassResult {
  const charsOut: string[] = [];
  const idxOut: number[] = [];
  let keepStart = 0;
  const stack: boolean[] = [];
  let cursor = 0;
  let removedClosed = false;
  const len = input.length;

  while (cursor < len) {
    stepsRef.count += 1;
    if (stepsRef.count > maxSteps) {
      return {
        ok: false,
        truncated: true,
        removedClosed: false,
        text: '',
        origIndex: []
      };
    }
    const lt = input.indexOf('<', cursor);
    if (lt === -1) {
      break;
    }

    let handled = false;
    const nextCh = lt + 1 < len ? input[lt + 1] : '';
    if (nextCh === '/' && matchesAsciiCi(input, lt + 2, 'private')) {
      const after = lt + 9;
      const afterCh = after < len ? input[after] : '';
      if (afterCh === '>' || isAsciiWhitespace(afterCh)) {
        const tag = scanTagEnd(input, after, stepsRef, maxSteps, false);
        if (tag.exceeded) {
          return {
            ok: false,
            truncated: true,
            removedClosed: false,
            text: '',
            origIndex: []
          };
        }
        if (tag.closed) {
          if (stack.length === 0) {
            appendRange(charsOut, idxOut, input, origIndex, keepStart, lt);
            keepStart = tag.pos;
            removedClosed = true;
          } else {
            const closerReconstructed = isReconstructedSpan(
              origIndex,
              lt,
              tag.pos
            );
            const topReconstructed = stack[stack.length - 1];
            if (!(!topReconstructed && closerReconstructed)) {
              stack.pop();
              if (stack.length === 0) {
                keepStart = tag.pos;
                removedClosed = true;
              }
            }
          }
        }
        cursor = tag.pos;
        handled = true;
      }
    } else if (
      (nextCh === 'p' || nextCh === 'P') &&
      matchesAsciiCi(input, lt + 1, 'private')
    ) {
      const after = lt + 8;
      const afterCh = after < len ? input[after] : '';
      if (
        after === len ||
        afterCh === '>' ||
        afterCh === '/' ||
        isAsciiWhitespace(afterCh)
      ) {
        const tag = scanTagEnd(input, after, stepsRef, maxSteps, true);
        if (tag.exceeded) {
          return {
            ok: false,
            truncated: true,
            removedClosed: false,
            text: '',
            origIndex: []
          };
        }
        if (tag.closed) {
          if (stack.length === 0) {
            appendRange(charsOut, idxOut, input, origIndex, keepStart, lt);
          }
          if (!tag.selfClosing) {
            stack.push(isReconstructedSpan(origIndex, lt, tag.pos));
            keepStart = -1;
          } else if (stack.length === 0) {
            keepStart = tag.pos;
            removedClosed = true;
          }
          cursor = tag.pos;
        } else if (!tag.hitLt) {
          if (stack.length === 0) {
            appendRange(charsOut, idxOut, input, origIndex, keepStart, lt);
          }
          keepStart = -1;
          cursor = len;
        } else {
          cursor = tag.pos;
        }
        handled = true;
      }
    }

    if (!handled) {
      cursor = lt + 1;
    }
  }

  if (stack.length === 0 && keepStart !== -1 && keepStart < len) {
    appendRange(charsOut, idxOut, input, origIndex, keepStart, len);
  }

  return {
    ok: true,
    truncated: false,
    removedClosed,
    text: charsOut.join(''),
    origIndex: idxOut
  };
}

export function stripPrivateTags(
  input: string,
  options: IStripPrivateOptions = {}
): IScrubResult {
  if (typeof input !== 'string') {
    return { text: '', ok: false, truncated: false, passExhausted: false };
  }
  if (input.length === 0) {
    return { text: '', ok: true, truncated: false, passExhausted: false };
  }
  if (input.length > MAX_SCRUB_INPUT_CHARS) {
    return { text: '', ok: false, truncated: true, passExhausted: false };
  }
  const maxSteps = Math.min(
    options.maxSteps ?? input.length * 4 + 64,
    MAX_SCRUB_STEPS_CAP
  );
  const maxPasses = options.maxPasses ?? MAX_SCRUB_PASSES;
  const stepsRef = { count: 0 };
  let current = input;
  let origIndex: number[] = [];
  for (let i = 0; i < input.length; i += 1) {
    origIndex.push(i);
  }

  for (let pass = 0; pass < maxPasses; pass += 1) {
    const res = runPrivateScrubPass(current, origIndex, stepsRef, maxSteps);
    if (!res.ok) {
      return {
        text: '',
        ok: false,
        truncated: res.truncated,
        passExhausted: false
      };
    }
    current = res.text;
    origIndex = res.origIndex;
    if (!current || !res.removedClosed) {
      return {
        text: current,
        ok: true,
        truncated: false,
        passExhausted: false
      };
    }
  }

  const finalCheck = runPrivateScrubPass(
    current,
    origIndex,
    stepsRef,
    maxSteps
  );
  if (!finalCheck.ok) {
    return {
      text: '',
      ok: false,
      truncated: finalCheck.truncated,
      passExhausted: false
    };
  }
  if (finalCheck.removedClosed) {
    return { text: '', ok: false, truncated: false, passExhausted: true };
  }
  return {
    text: finalCheck.text,
    ok: true,
    truncated: false,
    passExhausted: false
  };
}

export function redactClaudeMemSecrets(text: string): string {
  let result = text;
  for (const [pattern, replacement] of SECRET_PATTERNS) {
    result = result.replace(pattern, replacement);
  }
  return result;
}
