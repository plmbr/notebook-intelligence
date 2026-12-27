import { nullTranslator } from '@jupyterlab/translation';
import {
  CLAUDE_MEM_HOSTED_MCP_URL,
  CLAUDE_MEM_HOSTED_OAUTH_REGISTER_URL,
  CLAUDE_MEM_LOCAL_MCP_ARGS,
  CLAUDE_MEM_LOCAL_MCP_COMMAND,
  getClaudeMemMcpPresets,
  getClaudeMemPasteSnippet,
  redactClaudeMemSecrets,
  stripPrivateTags
} from '../../src/claude-mem';
import {
  configToInput,
  parseMcpJsonEntry
} from '../../src/components/claude-mcp-paste';

const english = nullTranslator.load('notebook_intelligence');

describe('claude-mem helpers', () => {
  it('exposes pinned disabled-by-default MCP presets compatible with paste parser', () => {
    const presets = getClaudeMemMcpPresets();
    expect(presets.claudeMemLocal.enabled).toBe(false);
    expect(presets.claudeMemLocal.command).toBe(CLAUDE_MEM_LOCAL_MCP_COMMAND);
    expect(presets.claudeMemLocal.args).toEqual([...CLAUDE_MEM_LOCAL_MCP_ARGS]);
    expect(presets.claudeMemLocal.requiresApiKey).toBe(false);

    expect(presets.claudeMemHosted.enabled).toBe(false);
    expect(presets.claudeMemHosted.url).toBe(CLAUDE_MEM_HOSTED_MCP_URL);
    expect(presets.claudeMemHosted.oauthRegisterUrl).toBe(
      CLAUDE_MEM_HOSTED_OAUTH_REGISTER_URL
    );

    const stdioParsed = parseMcpJsonEntry(
      english,
      getClaudeMemPasteSnippet('stdio')
    );
    const stdioInput = configToInput(
      english,
      stdioParsed.name,
      stdioParsed.config,
      'user'
    );
    expect(stdioInput.transport).toBe('stdio');
    expect(stdioInput.commandOrUrl).toBe('npx');
    expect(stdioInput.args).toEqual(['-y', 'claude-mem@17.18.1', 'mcp']);

    const httpParsed = parseMcpJsonEntry(
      english,
      getClaudeMemPasteSnippet('http')
    );
    const httpInput = configToInput(
      english,
      httpParsed.name,
      httpParsed.config,
      'user'
    );
    expect(httpInput.transport).toBe('http');
    expect(httpInput.commandOrUrl).toBe('https://cmem.ai/api/mcp');
  });

  it('scrubs private tags with reconstructed closer guard, scan cap, and secret redaction', () => {
    const tricky =
      '<private>outer</priv<private>inner</private>ate>STILL_SECRET</private>VISIBLE';
    const res = stripPrivateTags(tricky);
    expect(res.ok).toBe(true);
    expect(res.text).toBe('VISIBLE');

    const quoted = "<private attr='a>b<c'>hidden</private>public";
    expect(stripPrivateTags(quoted).text).toBe('public');

    const defaultOversized = stripPrivateTags('A'.repeat(600000));
    expect(defaultOversized.ok).toBe(false);
    expect(defaultOversized.truncated).toBe(true);

    const defaultOversizedTagged = stripPrivateTags(
      '<private>' + 'A'.repeat(600000) + '</private>keep'
    );
    expect(defaultOversizedTagged.ok).toBe(false);
    expect(defaultOversizedTagged.truncated).toBe(true);

    const trunc = stripPrivateTags(
      '<private attr="' + 'a'.repeat(50) + '">keep',
      { maxSteps: 5 }
    );
    expect(trunc.ok).toBe(false);
    expect(trunc.truncated).toBe(true);

    const passPayload =
      '<p<private>x</private>rivate>a</p<private>y</private>rivate>';
    const passRes = stripPrivateTags(passPayload, { maxPasses: 1 });
    expect(passRes.ok).toBe(false);
    expect(passRes.passExhausted).toBe(true);

    const redacted = redactClaudeMemSecrets(
      'Bearer token123456 sk-test12345678 ghp_1234567890'
    );
    expect(redacted).not.toContain('token123456');
    expect(redacted).not.toContain('sk-test12345678');
    expect(redacted).not.toContain('ghp_1234567890');
  });
});
