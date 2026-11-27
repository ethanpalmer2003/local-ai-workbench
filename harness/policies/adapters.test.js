/** Checks the dsh adapters register the shared policies and answer with their decisions. */

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { DENY_REASON } from '../policies/retrieval_gate.js';
import * as autoRag from '../auto-rag/index.js';
import opencodeGuards from '../opencode/guards/index.js';
import * as deepScan from '../guard-deep-scan/index.js';
import * as launcher from '../guard-launcher-scripts/index.js';

/** A dsh context stand-in that records hooks and returns the guard function. */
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
  assert.match(guard({ name: 'pwsh', arguments: { command: 'Get-ChildItem data -Recurse' } }), /Scan of a local ignored tree/);
  assert.equal(guard({ name: 'pwsh', arguments: { command: 'Get-ChildItem scripts -Filter *.py' } }), undefined);
  assert.match(guard({ name: 'grep', arguments: { pattern: 'x', path: 'C:/AI/data' } }), /Scan of a local ignored tree/);
  assert.match(
    guard({ name: 'pwsh', arguments: { command: 'graphify label C:/AI | Select-Object -Last 20' } }),
    /Progress-hiding pipe/,
  );
  assert.equal(guard({ name: 'pwsh', arguments: { command: 'git log --oneline -3 | Select-Object -Last 2' } }), undefined);
});

test('the launcher adapter refuses an ad-hoc stack script', () => {
  const { ctx, guard } = fakeContext();
  launcher.apply(ctx);
  const adhoc = { name: 'write', arguments: { path: '%USERPROFILE%/start.py', content: 'import launch_module' } };
  assert.match(guard(adhoc), /Ad-hoc stack script refused/);
  const owned = { name: 'write', arguments: { path: 'C:/AI/scripts/tests/probe.py', content: 'import launch_module' } };
  assert.equal(guard(owned), undefined);
});

test('the retrieval adapter denies ordinary tools until a lookup succeeds', async () => {
  const { ctx, handlers } = fakeContext();
  autoRag.apply(ctx);
  const agent = {};
  const step = (text) => handlers.get('agent/pre-step')({
    agent,
    messages: [{ source: { kind: 'user' }, content: [{ type: 'text', text }] }],
  }, () => 'next');
  const call = (name) => handlers.get('tools/pre-execute')({ agent, name, arguments: {} }, () => 'next');

  await step('where is the caller of launch_module');
  assert.deepEqual(await call('read'), { kind: 'deny', reason: DENY_REASON });

  await handlers.get('tools/post-execute')(
    { agent, name: 'cbm_search', arguments: {} },
    { isError: false, content: ['hit'] },
    () => 'next',
  );
  assert.equal(await call('read'), 'next');

  await step('plain chat');
  assert.equal(await call('read'), 'next');
});

test('a direct answer is steered back to the index at most twice', async () => {
  const { ctx, handlers } = fakeContext();
  autoRag.apply(ctx);
  const steered = [];
  const agent = { steer: (message) => steered.push(message) };
  await handlers.get('agent/pre-step')({
    agent,
    messages: [{ source: { kind: 'user' }, content: [{ type: 'text', text: 'explain the architecture' }] }],
  }, () => 'next');
  const stop = () => handlers.get('agent/turn-stopping')({ agent });
  await stop();
  await stop();
  await stop();
  assert.equal(steered.length, 2);
  assert.match(steered[0].content[0].text, /Retrieval gate/);
});

/** An OpenCode V2 context stand-in that records hooks. */
function fakeOpenCode() {
  const hooks = new Map();
  const ctx = {
    session: {
      hook: async (name, callback) => hooks.set(`session:${name}`, callback),
    },
    tool: {
      hook: async (name, callback) => hooks.set(`tool:${name}`, callback),
      list: async () => [{ name: 'cbm_search' }],
    },
  };
  return { ctx, hook: (name) => hooks.get(name) };
}

test('the OpenCode adapter refuses, gates and steers through its V2 hooks', async () => {
  const { ctx, hook } = fakeOpenCode();
  await opencodeGuards.setup(ctx);
  const before = hook('tool:execute.before');
  const after = hook('tool:execute.after');
  const prompt = hook('session:prompt');
  const context = hook('session:context');
  const sessionID = 'ses_test';

  await assert.rejects(
    async () => before({ tool: 'shell', input: { command: 'Get-ChildItem data -Recurse' }, sessionID }),
    /Scan of a local ignored tree/,
  );
  await assert.rejects(
    async () => before({ tool: 'write', input: { path: '%USERPROFILE%/start.py', content: 'import launch_module' }, sessionID }),
    /Ad-hoc stack script refused/,
  );
  await assert.rejects(
    async () => before({ tool: 'shell', input: { command: 'graphify label C:/AI | Select-Object -Last 20' }, sessionID }),
    /Progress-hiding pipe/,
  );

  await prompt({ sessionID, prompt: { text: 'where is the caller of launch_module' } });
  await assert.rejects(async () => before({ tool: 'read', input: { path: 'README.md' }, sessionID }), /Retrieval gate/);
  // - Code Mode carries the index call inside one execute, so that call stays allowed
  await before({ tool: 'execute', input: { code: 'return await tools.graphify.graph_stats()' }, sessionID });
  await after({ sessionID, tool: 'cbm_search', status: 'completed', input: {}, result: { content: 'hit' } });
  await before({ tool: 'read', input: { path: 'README.md' }, sessionID });

  const system = [];
  await prompt({ sessionID: 'ses_steer', prompt: { text: 'explain the architecture' } });
  await context({ sessionID: 'ses_steer', system });
  assert.equal(system.length, 1);
  assert.match(system[0].text, /Retrieval gate/);
});
