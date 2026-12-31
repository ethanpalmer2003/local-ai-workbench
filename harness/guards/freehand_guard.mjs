#!/usr/bin/env bun
/** FreeHand pre_bash hook adapter for the shared refusal chain. */

import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const IMPORT = /(?:from\s+|import\s*\(\s*)['"](\.[^'"]+)['"]/g;
const SOURCE = /\.(?:js|mjs)$/;

function sourceFiles(folder, found = []) {
  for (const entry of readdirSync(folder, { withFileTypes: true })) {
    if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
    const path = join(folder, entry.name);
    if (entry.isDirectory()) sourceFiles(path, found);
    else if (SOURCE.test(entry.name) && !entry.name.endsWith('.test.js')) found.push(path);
  }
  return found;
}

/** Every relative import under harness/ whose target is missing, sorted by source and target. */
export function harnessImportIssues(workspace = WORKSPACE) {
  const root = join(workspace, 'harness');
  if (!existsSync(root)) return [];
  const issues = [];
  for (const file of sourceFiles(root)) {
    for (const match of readFileSync(file, 'utf8').matchAll(IMPORT)) {
      const target = resolve(dirname(file), match[1]);
      if (existsSync(target) || existsSync(`${target}.js`)) continue;
      issues.push({ source: relative(workspace, file).replaceAll('\\', '/'), target: match[1] });
    }
  }
  return issues.sort((left, right) => `${left.source}${left.target}`.localeCompare(`${right.source}${right.target}`));
}

/** Refuse non-harness commands when the policy modules could not load, naming the broken import. */
export function harnessLoadRefusal(command, error, workspace = WORKSPACE) {
  if (!error) return '';
  if (String(command).replaceAll('\\', '/').includes('harness/')) return '';
  const details = harnessImportIssues(workspace)
    .map((item) => `${item.source} -> ${item.target}`)
    .join('; ');
  return `Harness policy import failed: ${error}${details ? ` (${details})` : ''}. Repair the harness file under harness/ first.`;
}

let firstRefusal = null;
let heavy = { scan: [], ignored: { roots: [], trees: [] } };
let reminder = '';
let loadError = '';
let BlockerGate = null;
try {
  const [deepScan, responseCheck, chain, blocker] = await Promise.all([
    import('../policies/deep_scan.js'),
    import('../policies/response_check.js'),
    import('../policies/support/refusal_chain.js'),
    import('../policies/blocker_gate.js'),
  ]);
  heavy = deepScan.heavyLists(WORKSPACE);
  reminder = responseCheck.REMINDER_TEXT;
  firstRefusal = chain.firstRefusal;
  BlockerGate = blocker.BlockerGate;
} catch (error) {
  loadError = error instanceof Error ? error.message : String(error);
}
const HEAVY = heavy;

function blockerPath(payload, workspace) {
  const session = String(payload?.session ?? 'default').replace(/[^a-zA-Z0-9._-]/g, '_') || 'default';
  return join(workspace, 'runs', 'temp', 'harness-guards', `freehand-${session}.json`);
}

function readBlocker(payload, workspace) {
  const gate = new BlockerGate();
  try {
    gate.restore(JSON.parse(readFileSync(blockerPath(payload, workspace), 'utf8')));
  } catch {
    return new BlockerGate();
  }
  return gate;
}

function writeBlocker(payload, workspace, gate) {
  const path = blockerPath(payload, workspace);
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, JSON.stringify(gate.snapshot()));
}

/** Clear one session's blocker latch at the start of a fresh user prompt. */
export function resetBlocker(payload, workspace = WORKSPACE) {
  if (!BlockerGate || !payload || payload.event !== 'prompt') return;
  try {
    writeBlocker(payload, workspace, new BlockerGate());
  } catch {
    // - a state write failure leaves the tool guard conservative, never blocks the prompt
  }
}

/** Record one bash result and latch when a user-fixable blocker repeats. */
export function postBash(payload, workspace = WORKSPACE) {
  if (!BlockerGate || !payload || payload.event !== 'post_bash') return;
  try {
    const gate = readBlocker(payload, workspace);
    gate.observe(
      { tool: 'shell', input: { command: String(payload.command ?? '') } },
      {
        isError: Number(payload.exit_code ?? 0) !== 0,
        content: [String(payload.output_tail ?? '')],
      },
    );
    writeBlocker(payload, workspace, gate);
  } catch {
    // - a state write failure must not break post_bash observation
  }
}

/** The context text for one FreeHand prompt event, or '' otherwise. */
export function promptContext(payload) {
  if (!payload || payload.event !== 'prompt') return '';
  resetBlocker(payload);
  return reminder || '';
}

/** The refusal reason for one FreeHand pre_bash event, or '' when the command may run. */
export function preBash(payload, workspace = WORKSPACE, heavy = HEAVY) {
  if (!payload || payload.event !== 'pre_bash' || typeof payload.command !== 'string') return '';
  if (BlockerGate) {
    const latched = readBlocker(payload, workspace).refusal();
    if (latched) return latched;
  }
  if (!firstRefusal) return harnessLoadRefusal(payload.command, loadError || 'policy modules unavailable', workspace);
  return firstRefusal({ tool: 'shell', input: { command: payload.command } }, workspace, heavy);
}

function main() {
  const payload = JSON.parse(readFileSync(0, 'utf8') || '{}');
  if (payload.event === 'prompt') {
    const context = promptContext(payload);
    if (context) process.stdout.write(`${context}\n`);
    return;
  }
  if (payload.event === 'post_bash') {
    postBash(payload);
    return;
  }
  const reason = preBash(payload);
  if (!reason) return;
  process.stderr.write(`${reason}\n`);
  process.exitCode = 1;
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    main();
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exitCode = 1;
  }
}
