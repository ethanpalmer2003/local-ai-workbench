/** Harness-agnostic policy: probe scripts live in the repository, and a long wait belongs to a runner. */

import { commandText } from './support/shell_command.js';
import { isWrite } from './support/tool_vocabulary.js';
import { withMatch } from './support/refusal_detail.js';
import { inWorkspace } from './support/workspace.js';

// - the longest wait a person can still read as interactive work; anything past it is a runner's job
/** @type {number} */
export const LONG_MS = 120_000;
// - a .bat entry point or a `-m src.` module already owns progress, timeouts and a log; a named pytest
//   file is bounded by its own selection and per-test timeouts
const REPO_RUNNER = /(?:-m\s+src\.[\w.]+)|(?:-m\s+pytest\b)|(?:\.bat\b)|\bgit\s+(?:commit|push)\b/i;
const RUNS_PYTHON = /(?:^|[\s;&|])(?:uv run )?python[0-9.]*\s+(?:"([^"]+\.py)"|'([^']+\.py)'|(\S+\.py))/gi;

export const SCRIPT_REASON =
  'Probe script refused: a script outside the repository cannot be reviewed, tested or gated, and it is how a ' +
  'wait with no terminal condition gets written. Put it under `src/` (or a throwaway under the repository run ' +
  'state) and have it read the process state that ends the wait, so a failure returns in seconds.';

const LONG_LIMIT =
  LONG_MS >= 60_000 ? `${LONG_MS / 60_000} minute${LONG_MS === 60_000 ? '' : 's'}` : `${LONG_MS / 1000} seconds`;

export const BOUNDED_REASON =
  'Unbounded scratch run refused: a shell timeout or a background start does not kill the child, it parks it, ' +
  'and a hung job never sends its completion notice, so agent-written code can loop unseen forever. Run scratch ' +
  'under the bounded runner, which kills the whole tree at its deadline and returns 124: ' +
  '`uv run --no-sync python -m src.tools.probe_runner --script <path> --deadline 90`. For a wait over ' +
  `${LONG_MS / 60_000} minutes pass background: true to that same bounded command, so the deadline notice still arrives.`;

export const LONG_REASON =
  `Long command refused: a command asked for more than ${LONG_LIMIT} of wall clock without a repository runner. ` +
  'Start it as `python -m src.<owner>` or a `bin/` or `scripts/` entry point, which own progress, timeouts and a log, and ' +
  'poll a state document instead of sleeping on a success-only condition.';

/** Whether a path names a Python script outside the repository. */
export function outsideScript(workspace, path) {
  return String(path).toLowerCase().endsWith('.py') && !inWorkspace(workspace, path);
}

/** Why a tool call writes or runs a probe script outside the repository, or '' for ordinary work. */
export function probeRefusal({ tool, input }, workspace) {
  const args = input ?? {};
  if (isWrite(tool)) {
    const path = String(args.file_path ?? args.path ?? '');
    return path && outsideScript(workspace, path) ? withMatch(SCRIPT_REASON, path) : '';
  }
  const command = commandText({ tool, input });
  if (!command) return '';
  for (const match of command.matchAll(RUNS_PYTHON)) {
    const target = match[1] ?? match[2] ?? match[3] ?? '';
    if (target && outsideScript(workspace, target)) return `${SCRIPT_REASON} (it ran ${target})`;
    // - agent-written scratch is unproven code: a direct run has no killing deadline, and neither a shell
    //   timeout nor background:true supplies one, so the bounded runner is the only door
    const normalized = target.replace(/\\/g, '/').toLowerCase();
    const tempTree = ['runs', 'temp'].join('/');
    const inTempTree = normalized.startsWith(`${tempTree}/`) || normalized.includes(`/${tempTree}/`);
    if (normalized && inTempTree && !command.includes('probe_runner')) {
      return `${BOUNDED_REASON} (it ran ${target} directly)`;
    }
  }
  const timeout = Number(args.timeout ?? 0);
  // - a detached service is expected to outlive the call; a foreground wait is not
  if (timeout > LONG_MS && args.background !== true && !REPO_RUNNER.test(command)) {
    return `${LONG_REASON} (it asked for ${Math.round(timeout / 1000)} s)`;
  }
  return '';
}
