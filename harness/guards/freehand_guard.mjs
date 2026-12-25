#!/usr/bin/env node
/** FreeHand pre_bash hook adapter for the shared refusal chain. */

import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { heavyLists } from '../policies/deep_scan.js';
import { firstRefusal } from '../policies/support/refusal_chain.js';

const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const HEAVY = heavyLists(WORKSPACE);

/** The refusal reason for one FreeHand pre_bash event, or '' when the command may run. */
export function preBash(payload, workspace = WORKSPACE, heavy = HEAVY) {
  if (!payload || payload.event !== 'pre_bash' || typeof payload.command !== 'string') return '';
  return firstRefusal({ tool: 'shell', input: { command: payload.command } }, workspace, heavy);
}

function main() {
  const payload = JSON.parse(readFileSync(0, 'utf8') || '{}');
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
