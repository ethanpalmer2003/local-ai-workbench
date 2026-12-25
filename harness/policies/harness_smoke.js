/** Schedule gate for the model-free harness smoke command. */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { commandText } from './support/shell_command.js';

const COMMAND = /\bscripts\.tools\.harness_smoke\b|\bscripts[\\/]tools[\\/]harness_smoke\.py\b/i;
const STATE_PARTS = ['runs', 'shared-state', 'shared', 'harness-smoke.json'];
const FULL_RUN_PARTS = ['runs', 'shared-state', 'shared', 'full-run.json'];
const DAY_SECONDS = 24 * 60 * 60;
const PUSHES = 20;

export const REASON = 'Harness smoke is schedule-gated by scripts.tools.push_schedule.';

function readJson(workspace, parts) {
  try {
    return JSON.parse(readFileSync(join(workspace, ...parts), 'utf8'));
  } catch {
    return {};
  }
}

/** Why a harness-smoke shell call is refused by its schedule, or '' when it may run. */
export function harnessSmokeRefusal({ tool, input }, workspace, now = Date.now() / 1000) {
  const command = commandText({ tool, input });
  if (!command || !COMMAND.test(command)) return '';
  const smoke = readJson(workspace, STATE_PARTS);
  const last = Number(smoke.last_run_at);
  if (!Number.isFinite(last)) return '';
  const elapsed = now - last;
  const pushes = Number(readJson(workspace, FULL_RUN_PARTS).total_pushes ?? 0) - Number(smoke.last_run_pushes ?? 0);
  if (elapsed >= DAY_SECONDS || pushes >= PUSHES) return '';
  const waitHours = Math.max(1, Math.ceil((DAY_SECONDS - elapsed) / 3600));
  return `${REASON} Wait ${waitHours}h or ${Math.max(0, PUSHES - pushes)} push(es).`;
}
