/** Harness-agnostic policy: probe scripts live in the repository, and a long wait belongs to a runner. */

import { isAbsolute, relative, resolve } from 'node:path';

export const WRITE_TOOLS = new Set(['write', 'edit', 'apply_patch', 'str_replace_editor', 'patch']);
export const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell']);
// - the longest wait a person can still read as interactive work; anything past it is a runner's job
export const LONG_MS = 120_000;
// - a .bat entry point or a `-m scripts.` module already owns progress, timeouts and a log; a named pytest
//   file is bounded by its own selection and per-test timeouts
const REPO_RUNNER = /(?:-m\s+scripts\.[\w.]+)|(?:-m\s+pytest\b)|(?:\.bat\b)|\bgit\s+(?:commit|push)\b/i;
const RUNS_PYTHON = /(?:^|[\s;&|])(?:uv run )?python[0-9.]*\s+(?:"([^"]+\.py)"|'([^']+\.py)'|(\S+\.py))/gi;

export const SCRIPT_REASON =
  'Probe script refused: a script outside the repository cannot be reviewed, tested or gated, and it is how a ' +
  'wait with no terminal condition gets written. Put it under `scripts/` (or a throwaway under the repository run ' +
  'state) and have it read the process state that ends the wait, so a failure returns in seconds.';

export const LONG_REASON =
  'Long command refused: a command asked for more than two minutes of wall clock without a repository runner. ' +
  'Start it as `python -m scripts.<owner>` or a `bat/` entry point, which own progress, timeouts and a log, and ' +
  'poll a state document instead of sleeping on a success-only condition.';

/** Whether a path is the repository's own tree. */
export function inWorkspace(workspace, path) {
  const absolute = isAbsolute(path) ? path : resolve(workspace, path);
  const within = relative(workspace, absolute);
  return Boolean(within) && !within.startsWith('..') && !isAbsolute(within);
}

/** Whether a path names a Python script outside the repository. */
export function outsideScript(workspace, path) {
  return String(path).toLowerCase().endsWith('.py') && !inWorkspace(workspace, path);
}

/** Why a tool call writes or runs a probe script outside the repository, or '' for ordinary work. */
export function probeRefusal({ tool, input }, workspace) {
  const args = input ?? {};
  if (WRITE_TOOLS.has(tool)) {
    const path = String(args.file_path ?? args.path ?? '');
    return path && outsideScript(workspace, path) ? SCRIPT_REASON : '';
  }
  if (!SHELL_TOOLS.has(tool)) return '';
  const raw = args.command ?? args.cmd;
  const command = typeof raw === 'string' ? raw : '';
  if (!command) return '';
  for (const match of command.matchAll(RUNS_PYTHON)) {
    const target = match[1] ?? match[2] ?? match[3] ?? '';
    if (target && outsideScript(workspace, target)) return `${SCRIPT_REASON} (it ran ${target})`;
  }
  const timeout = Number(args.timeout ?? 0);
  // - a detached service is expected to outlive the call; a foreground wait is not
  if (timeout > LONG_MS && args.background !== true && !REPO_RUNNER.test(command)) {
    return `${LONG_REASON} (it asked for ${Math.round(timeout / 1000)} s)`;
  }
  return '';
}
