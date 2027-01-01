/** Checks the shared adapters register the policies and answer with their decisions. */

import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { processEvent } from '../guards/event_guard.mjs';
import { postBash, preBash, resetBlocker } from '../guards/freehand_guard.mjs';
import { HostGuard, translateCall } from '../guards/host_guard.js';
import { BlockerGate } from '../policies/blocker_gate.js';
import { heavyLists } from '../policies/deep_scan.js';
import { DENY_REASON } from '../policies/retrieval_gate.js';
import { canonicalTool } from '../policies/support/tool_vocabulary.js';
import { POWERSHELL_COMMAND_TOOL, POWERSHELL_TOOL } from '../windows/tool_names.js';
import * as autoRag from '../auto-rag/index.js';
import commandcodeGuards from '../commandcode/guards/index.js';
import * as deepScan from '../guard-deep-scan/index.js';
import * as launcher from '../guard-launcher-scripts/index.js';

// - the adapters derive the checkout from their own file location, so these fixtures do the same rather
//   than spelling this machine's path; `outside` is a sibling of the checkout, whatever the host path is
const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const OUTSIDE = join(WORKSPACE, '..', 'scratch', 'start.py');
const HEAVY = heavyLists(WORKSPACE);

/** A Command Code context stand-in that records hooks and returns the guard function. */
function fakeContext() {
  const handlers = new Map();
  let guarded;
  const tools = {
    guard: (callback) => {
      guarded = callback;
      return callback;
    },
    definitions: () => [{ name: 'cbm_search' }],
  };
  const ctx = {
    effect: (fn) => fn(),
    on: (name, handler) => handlers.set(name, handler),
    tools,
  };
  return { ctx, handlers, guard: (exec) => guarded(exec) };
}

test('the deep-scan adapter refuses a recursive scan of an ignored tree', () => {
  const { ctx, guard } = fakeContext();
  deepScan.apply(ctx);
  assert.match(
    guard({ name: POWERSHELL_TOOL, arguments: { command: 'Get-ChildItem data -Recurse' } }),
    /Scan of a local heavy tree/,
  );
  assert.equal(
    guard({ name: POWERSHELL_TOOL, arguments: { command: 'Get-ChildItem scripts -Filter *.py' } }),
    undefined,
  );
  assert.match(
    guard({ name: 'grep', arguments: { pattern: 'x', path: join(WORKSPACE, 'data') } }),
    /Scan of a local heavy tree/,
  );
  assert.match(
    guard({ name: POWERSHELL_TOOL, arguments: { command: `graphify label ${WORKSPACE} | Select-Object -Last 20` } }),
    /Progress-hiding pipe/,
  );
  assert.equal(
    guard({ name: POWERSHELL_TOOL, arguments: { command: 'git log --oneline -3 | Select-Object -Last 2' } }),
    undefined,
  );
});

test('the launcher adapter refuses an ad-hoc stack script', () => {
  const { ctx, guard } = fakeContext();
  launcher.apply(ctx);
  const adhoc = { name: 'write', arguments: { path: OUTSIDE, content: 'import launch_module' } };
  assert.match(guard(adhoc), /Ad-hoc stack script refused/);
  const scratch = {
    name: 'write',
    arguments: { path: join(WORKSPACE, 'runs', 'state', 'temp', 'probe.py'), content: 'import resolve_env' },
  };
  assert.match(guard(scratch), /Ad-hoc stack script refused/);
  const owned = {
    name: 'write',
    arguments: { path: join(WORKSPACE, 'scripts', 'tests', 'probe.py'), content: 'import launch_module' },
  };
  assert.equal(guard(owned), undefined);
});

test('the retrieval adapter denies ordinary searches until a lookup succeeds', async () => {
  const { ctx, handlers } = fakeContext();
  autoRag.apply(ctx);
  const agent = {};
  const step = (text) =>
    handlers.get('agent/pre-step')(
      {
        agent,
        messages: [{ source: { kind: 'user' }, content: [{ type: 'text', text }] }],
      },
      () => 'next',
    );
  const call = (name) => handlers.get('tools/pre-execute')({ agent, name, arguments: {} }, () => 'next');

  await step('where is the caller of launch_module');
  assert.equal(await call('read'), 'next');
  assert.deepEqual(await call('glob'), { kind: 'deny', reason: DENY_REASON });
  assert.equal(await call('web_search_exa'), 'next');
  assert.equal(await call('write'), 'next');

  await handlers.get('tools/post-execute')(
    { agent, name: 'cbm_search', arguments: {} },
    { isError: false, content: ['hit'] },
    () => 'next',
  );
  assert.equal(await call('glob'), 'next');

  await step('plain chat');
  assert.equal(await call('glob'), 'next');
});

test('a direct answer is steered back to the index at most twice', async () => {
  const { ctx, handlers } = fakeContext();
  autoRag.apply(ctx);
  const steered = [];
  const agent = { steer: (message) => steered.push(message) };
  await handlers.get('agent/pre-step')(
    {
      agent,
      messages: [{ source: { kind: 'user' }, content: [{ type: 'text', text: 'explain the architecture' }] }],
    },
    () => 'next',
  );
  const stop = () => handlers.get('agent/turn-stopping')({ agent });
  await stop();
  await stop();
  await stop();
  assert.equal(steered.length, 2);
  assert.match(steered[0].content[0].text, /Retrieval gate/);
});

/** A Command Code mod host stand-in that records the hooks and reports one index tool. */
function fakeCommandCode() {
  const hooks = {};
  const cmd = {
    hooks: (registered) => Object.assign(hooks, registered),
    getAllTools: () => ['graphify_query', 'read_file'],
  };
  return { cmd, hooks };
}

test('the Command Code adapter refuses, gates and steers through its mod hooks', () => {
  const { cmd, hooks } = fakeCommandCode();
  commandcodeGuards(cmd);
  const before = (toolName, input) => hooks.beforeToolCall({ toolName, input });

  assert.match(
    before(POWERSHELL_COMMAND_TOOL, { command: 'Get-ChildItem data -Recurse' }).additionalContext,
    /Scan of a local heavy tree/,
  );
  assert.equal(before(POWERSHELL_COMMAND_TOOL, { command: 'Get-ChildItem scripts -Filter *.py' }), undefined);
  assert.match(
    before('grep', { pattern: 'x', path: join(WORKSPACE, 'data') }).additionalContext,
    /Scan of a local heavy tree/,
  );
  // - a shell call keeps its flags in `args`, so a recursive flag there is read like one in the command
  assert.match(
    before('shell_command', { command: 'Get-ChildItem', args: ['data', '-Recurse'] }).additionalContext,
    /Scan of a local heavy tree/,
  );
  assert.match(
    before('shell_command', { command: 'Remove-Item notes/TODO.md' }).additionalContext,
    /File deletion refused/,
  );

  assert.match(
    before('write_file', { file_path: OUTSIDE, content: 'import launch_module' }).additionalContext,
    /Ad-hoc stack script refused/,
  );
  assert.match(
    before('write_file', { file_path: join(WORKSPACE, 'frameworks', 'llama', 'source', 'x.cpp') }).additionalContext,
    /Ignored third-party tree write refused/,
  );
  assert.match(
    before('shell_command', { command: `graphify label ${WORKSPACE} | Select-Object -Last 20` }).additionalContext,
    /Progress-hiding pipe/,
  );

  // - a typed code question arms the gate and a search is refused until the index is consulted
  hooks.transformInput({ text: 'where is the caller of launch_module' });
  assert.equal(before('read_file', { file_path: 'README.md' }), undefined);
  assert.equal(before('grep', { pattern: 'x', path: 'scripts' }).additionalContext, DENY_REASON);
  assert.equal(before('web_search', { query: 'launch_module' }), undefined);
  assert.equal(before('write_file', { file_path: 'README.md', content: 'x' }), undefined);

  hooks.afterToolCall({
    toolName: 'graphify_query',
    input: {},
    result: [{ type: 'text', text: 'hit' }],
    isError: false,
  });
  assert.equal(before('grep', { pattern: 'x', path: 'scripts' }), undefined);

  // - a headless run never reaches transformInput, so its first turn arms the gate from the message it carries
  const state = { messages: [{ role: 'user', content: [{ type: 'text', text: 'where is launch_module used' }] }] };
  assert.equal(hooks.onTurnStart({ state, turnNumber: 1 }), state);
  assert.equal(before('read_file', { file_path: 'README.md' }), undefined);
  assert.equal(before('grep', { pattern: 'x', path: 'scripts' }).additionalContext, DENY_REASON);
  hooks.afterToolCall({
    toolName: 'graphify_query',
    input: {},
    result: [{ type: 'text', text: 'hit' }],
    isError: false,
  });

  // - a direct answer is steered back to the index twice, then the cap lets the run end
  hooks.transformInput({ text: 'explain the architecture' });
  assert.match(hooks.onStop().reason, /Retrieval gate/);
  assert.match(hooks.onStop().reason, /Retrieval gate/);
  assert.equal(hooks.onStop(), undefined);
});

test('FreeHand pre_bash hooks refuse through the shared refusal chain', () => {
  assert.match(
    preBash({ event: 'pre_bash', session: 'f1', cwd: WORKSPACE, command: 'Get-ChildItem data -Recurse' }),
    /Scan of a local heavy tree/,
  );
  assert.match(
    preBash({ event: 'pre_bash', session: 'f1', cwd: WORKSPACE, command: 'Remove-Item notes/TODO.md' }),
    /File deletion refused/,
  );
  assert.match(
    preBash({ event: 'pre_bash', session: 'f1', cwd: WORKSPACE, command: 'python -m scripts.review --all' }),
    /hook-only/,
  );
  assert.match(
    preBash({ event: 'pre_bash', session: 'f1', cwd: WORKSPACE, command: 'git commit -m x && pytest tests.py' }),
    /chained/,
  );
  assert.equal(preBash({ event: 'pre_bash', session: 'f1', cwd: WORKSPACE, command: 'git status' }), '');
  assert.equal(
    preBash({ event: 'post_bash', session: 'f1', cwd: WORKSPACE, command: 'Remove-Item notes/TODO.md' }),
    '',
  );
  const script = fileURLToPath(new URL('../guards/freehand_guard.mjs', import.meta.url));
  const refused = spawnSync(process.execPath, [script], {
    input: JSON.stringify({ event: 'pre_bash', session: 'f1', cwd: WORKSPACE, command: 'Remove-Item notes/TODO.md' }),
    encoding: 'utf8',
  });
  assert.equal(refused.status, 1);
  assert.equal(refused.stdout, '');
  assert.match(refused.stderr, /File deletion refused/);
  const allowed = spawnSync(process.execPath, [script], {
    input: JSON.stringify({ event: 'pre_bash', session: 'f1', cwd: WORKSPACE, command: 'git status' }),
    encoding: 'utf8',
  });
  assert.equal(allowed.status, 0);
  assert.equal(allowed.stderr, '');
  const prompted = spawnSync(process.execPath, [script], {
    input: JSON.stringify({ event: 'prompt', session: 'f1', cwd: WORKSPACE, prompt: 'hello' }),
    encoding: 'utf8',
  });
  assert.equal(prompted.status, 0);
  assert.match(prompted.stdout, /Response self-check/);
  assert.match(prompted.stdout, /FAILURES\.md` in the private local overlay/);
});

test('FreeHand post_bash latches repeated user-fixable blockers and prompt clears it', () => {
  const workspace = mkdtempSync(join(tmpdir(), 'freehand-blocker-'));
  try {
    const event = {
      event: 'post_bash',
      session: 'b1',
      cwd: workspace,
      command: 'schtasks /change /tn AI Workbench',
      exit_code: 1,
      output_tail: 'ERROR: Access is denied.',
    };
    postBash(event, workspace);
    assert.equal(preBash({ event: 'pre_bash', session: 'b1', cwd: workspace, command: 'git status' }, workspace), '');
    postBash(event, workspace);
    assert.equal(preBash({ event: 'pre_bash', session: 'b1', cwd: workspace, command: 'git status' }, workspace), '');
    postBash(event, workspace);
    assert.match(
      preBash({ event: 'pre_bash', session: 'b1', cwd: workspace, command: 'git status' }, workspace),
      /Blocker gate latched/,
    );
    resetBlocker({ event: 'prompt', session: 'b1', cwd: workspace }, workspace);
    assert.equal(preBash({ event: 'pre_bash', session: 'b1', cwd: workspace, command: 'git status' }, workspace), '');
    const silent = { event: 'post_bash', session: 'b2', cwd: workspace, command: 'git commit -m x', exit_code: 1 };
    postBash(silent, workspace);
    postBash(silent, workspace);
    assert.equal(preBash({ event: 'pre_bash', session: 'b2', cwd: workspace, command: 'git status' }, workspace), '');
  } finally {
    rmSync(workspace, { recursive: true, force: true });
  }
});

test('the blocker gate latches repeated user-fixable failures and clears on a new prompt', () => {
  const gate = new BlockerGate();
  gate.arm('fix the task');
  const call = { tool: 'shell', input: { command: 'schtasks /change /tn AI Workbench' } };
  assert.equal(gate.observe(call, { isError: true, content: ['Access is denied.'] }), '');
  assert.equal(gate.refusal(), '');
  assert.equal(gate.observe(call, { isError: true, content: ['Access is denied.'] }), '');
  assert.match(gate.observe(call, { isError: true, content: ['Access is denied.'] }), /access denied/);
  assert.match(gate.refusal(), /Stop calling tools/);
  assert.match(gate.refusal(), /ask the user/);
  gate.arm('try again');
  assert.equal(gate.refusal(), '');
  const shell = { tool: 'shell', input: { command: 'pytest one.py' } };
  assert.equal(gate.observe(shell, { isError: true, content: ['1 failed'] }), '');
  assert.equal(gate.observe(shell, { isError: true, content: ['2 failed'] }), '');
  assert.equal(gate.observe(shell, { isError: true, content: ['2 failed'] }), '');
  assert.match(gate.observe(shell, { isError: true, content: ['2 failed'] }), /same failure repeated/);
  const restored = new BlockerGate();
  restored.restore(gate.snapshot());
  assert.match(restored.refusal(), /same failure repeated/);
});

test('distinct failure outputs with the same prefix do not latch', () => {
  const gate = new BlockerGate({ threshold: 2 });
  const shell = { tool: 'shell', input: { command: 'git commit -m x' } };
  const prefix = '=== TOUCHED: '.padEnd(320, 'x');
  assert.equal(gate.observe(shell, { isError: true, content: [`${prefix} first failure`] }), '');
  assert.equal(gate.observe(shell, { isError: true, content: [`${prefix} second failure`] }), '');
  assert.equal(gate.refusal(), '');
});

test('blocker phrases in a successful command or its command text do not latch', () => {
  const gate = new BlockerGate({ threshold: 2 });
  const call = { tool: 'shell', input: { command: `grep "permission denied" notes/TODO.md` } };
  assert.equal(gate.observe(call, { isError: false, content: ['permission denied'] }), '');
  assert.equal(gate.observe(call, { isError: true, content: ['ordinary result'] }), '');
  assert.equal(gate.refusal(), '');
});

test('the shared host guard latches repeated user-fixable failures until a new prompt', () => {
  const guard = new HostGuard({ host: 'pi', workspace: WORKSPACE, heavy: HEAVY });
  guard.arm('fix the task');
  const bad = { isError: true, content: ['Access is denied.'] };
  guard.afterTool('bash', { command: 'schtasks /change /tn AI Workbench' }, bad);
  assert.equal(guard.beforeTool('read', { path: 'README.md' }, true), '');
  guard.afterTool('bash', { command: 'schtasks /change /tn AI Workbench' }, bad);
  assert.equal(guard.beforeTool('read', { path: 'README.md' }, true), '');
  guard.afterTool('bash', { command: 'schtasks /change /tn AI Workbench' }, bad);
  assert.match(guard.beforeTool('read', { path: 'README.md' }, true), /Blocker gate latched/);
  guard.arm('new prompt');
  assert.equal(guard.beforeTool('read', { path: 'README.md' }, true), '');
});

test('the Command Code adapter latches repeated blockers until a new prompt', () => {
  const { cmd, hooks } = fakeCommandCode();
  commandcodeGuards(cmd);
  const bad = {
    toolName: 'shell_command',
    input: { command: 'schtasks /change' },
    result: ['Access is denied.'],
    isError: true,
  };
  hooks.transformInput({ text: 'fix the task' });
  hooks.afterToolCall(bad);
  assert.equal(hooks.beforeToolCall({ toolName: 'read_file', input: { file_path: 'README.md' } }), undefined);
  hooks.afterToolCall(bad);
  assert.equal(hooks.beforeToolCall({ toolName: 'read_file', input: { file_path: 'README.md' } }), undefined);
  hooks.afterToolCall(bad);
  assert.match(
    hooks.beforeToolCall({ toolName: 'read_file', input: { file_path: 'README.md' } }).additionalContext,
    /Blocker gate latched/,
  );
  hooks.transformInput({ text: 'new prompt' });
  assert.equal(hooks.beforeToolCall({ toolName: 'read_file', input: { file_path: 'README.md' } }), undefined);
});

test('host tool names collapse into the canonical vocabulary', () => {
  assert.equal(canonicalTool('bg_run'), 'shell');
  assert.equal(canonicalTool('developer__edit'), 'write');
  assert.equal(canonicalTool('delete_file'), 'delete');
  assert.equal(canonicalTool('grep'), 'search');
  assert.equal(canonicalTool('read_image'), 'read');
  assert.equal(canonicalTool('graphify_query'), 'graphify_query');
});

test('Pi, Oppi and Codex tool names translate into the shared vocabulary', () => {
  assert.deepEqual(translateCall('pi', 'bg_run', { command: 'ls' }), { tool: 'shell', input: { command: 'ls' } });
  assert.deepEqual(translateCall('oppi', 'write', { path: 'x.py', content: 'x' }), {
    tool: 'write',
    input: { path: 'x.py', content: 'x' },
  });
  assert.deepEqual(translateCall('codex', 'Bash', { command: 'git status' }), {
    tool: 'shell',
    input: { command: 'git status' },
  });
  const patch = translateCall('codex', 'apply_patch', {
    command: '*** Begin Patch\n*** Delete File: notes/TODO.md\n*** End Patch',
  });
  assert.equal(patch.tool, 'write');
  assert.equal(patch.input.path, 'notes/TODO.md');
  assert.match(patch.input.patch, /Delete File/);
});

test('the shared host guard runs refusals, the retrieval gate and the reminder for Pi and Oppi', () => {
  const guard = new HostGuard({ host: 'pi', workspace: WORKSPACE, heavy: HEAVY });
  assert.match(
    guard.beforeTool('write', { path: OUTSIDE, content: 'import launch_module' }, true),
    /Ad-hoc stack script refused/,
  );
  assert.match(guard.beforeTool('bash', { command: 'Remove-Item notes/TODO.md' }, true), /File deletion refused/);
  guard.arm('where is the caller of launch_module');
  assert.equal(guard.beforeTool('read', { path: 'README.md' }, true), '');
  assert.equal(guard.beforeTool('grep', { pattern: 'x', path: 'scripts' }, true), DENY_REASON);
  assert.equal(guard.beforeTool('grep', { pattern: 'x', path: 'scripts' }, false), '');
  assert.match(guard.reminder(), /Response self-check/);
  assert.equal(guard.reminder(), '');
  guard.afterTool('cbm_search', {}, { isError: false, content: ['hit'] });
  assert.equal(guard.beforeTool('grep', { pattern: 'x', path: 'scripts' }, true), '');
  guard.arm('explain the architecture');
  assert.match(guard.steer(), /Retrieval gate/);
  assert.match(guard.steer(), /Retrieval gate/);
  assert.equal(guard.steer(), '');
});

test('Codex command hooks share the guards and persist state per session', () => {
  const folder = mkdtempSync(join(tmpdir(), 'harness-guard-'));
  try {
    const codex = { host: 'codex', workspace: WORKSPACE, stateDir: folder, retrievalVisible: true };
    assert.match(
      processEvent({ hook_event_name: 'UserPromptSubmit', session_id: 'c1', prompt: 'where is the caller' }, codex),
      /Response self-check/,
    );
    assert.match(
      processEvent(
        {
          hook_event_name: 'PreToolUse',
          session_id: 'c1',
          tool_name: 'Bash',
          tool_input: { command: 'Remove-Item notes/TODO.md' },
        },
        codex,
      ),
      /File deletion refused/,
    );
    assert.match(
      processEvent(
        {
          hook_event_name: 'PreToolUse',
          session_id: 'c1',
          tool_name: 'apply_patch',
          tool_input: { command: '*** Begin Patch\n*** Delete File: notes/TODO.md\n*** End Patch' },
        },
        codex,
      ),
      /File deletion refused/,
    );
    assert.match(processEvent({ hook_event_name: 'Stop', session_id: 'c1' }, codex), /Retrieval gate/);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});
