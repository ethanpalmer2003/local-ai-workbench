#!/usr/bin/env bun
/** FreeHand pre_bash hook adapter for the shared refusal chain. */

import { existsSync, readdirSync, readFileSync } from 'node:fs';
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
try {
  const [deepScan, responseCheck, chain] = await Promise.all([
    import('../policies/deep_scan.js'),
    import('../policies/response_check.js'),
    import('../policies/support/refusal_chain.js'),
  ]);
  heavy = deepScan.heavyLists(WORKSPACE);
  reminder = responseCheck.REMINDER_TEXT;
  firstRefusal = chain.firstRefusal;
} catch (error) {
  loadError = error instanceof Error ? error.message : String(error);
}
const HEAVY = heavy;

/** The context text for one FreeHand prompt event, or '' otherwise. */
export function promptContext(payload) {
  if (!payload || payload.event !== 'prompt') return '';
  return reminder || '';
}

/** The refusal reason for one FreeHand pre_bash event, or '' when the command may run. */
export function preBash(payload, workspace = WORKSPACE, heavy = HEAVY) {
  if (!payload || payload.event !== 'pre_bash' || typeof payload.command !== 'string') return '';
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
