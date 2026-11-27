/** Harness-agnostic policy: refuse an ad-hoc script that starts or stops a service stack. */

import { readFileSync } from 'node:fs';
import { isAbsolute, relative, resolve } from 'node:path';

export const WRITE_TOOLS = new Set(['write', 'edit', 'apply_patch', 'str_replace_editor', 'patch']);
export const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell']);
// - what an ad-hoc stack script reaches for, and what a stack's own launcher already owns
const LAUNCHER_CALL = /launch_util|launch_module|scripts\.launchers/;
const RUNS_PYTHON = /(?:^|[\s;&|])(?:uv run )?python[0-9.]*\s+(?:"([^"]+\.py)"|'([^']+\.py)'|(\S+\.py))/gi;

export const REASON =
  'Ad-hoc stack script refused: a script that starts or stops services bypasses the launcher, which owns port ' +
  'clearing, supervision and teardown, so the leftover processes belong to nobody. Start the stack with ' +
  '`python -m scripts.launchers.<stack>` (koboldcpp for the chat stack), read readiness from its ports and ' +
  '`/v1/models`, and stop it with `python -m scripts.launchers.kill_all_services`. Closing the launcher window ' +
  'also stops it.';

/** Whether a path is the repository's own code, where a launcher module belongs. */
export function inWorkspace(workspace, path) {
  const absolute = isAbsolute(path) ? path : resolve(workspace, path);
  const within = relative(workspace, absolute);
  return Boolean(within) && !within.startsWith('..') && !isAbsolute(within);
}

/** Whether a written Python file would start or stop a stack itself. */
export function adhocScript(workspace, path, content) {
  if (!String(path).toLowerCase().endsWith('.py') || !content || !LAUNCHER_CALL.test(content)) return false;
  return !inWorkspace(workspace, path);
}

/** Whether a shell command runs a Python file outside the workspace that reaches for the launchers. */
export function adhocRun(workspace, command, readFile = (file) => readFileSync(file, 'utf8')) {
  for (const match of command.matchAll(RUNS_PYTHON)) {
    const target = match[1] ?? match[2] ?? match[3] ?? '';
    if (!target || inWorkspace(workspace, target)) continue;
    try {
      const absolute = isAbsolute(target) ? target : resolve(workspace, target);
      if (LAUNCHER_CALL.test(readFile(absolute))) return target;
    } catch {
      // - an unreadable target is not this guard's business
      continue;
    }
  }
  return '';
}

/** Why a tool call builds or starts an ad-hoc stack script, or '' when it is ordinary work. */
export function launcherRefusal({ tool, input }, workspace, readFile) {
  const args = input ?? {};
  if (WRITE_TOOLS.has(tool)) {
    const path = String(args.file_path ?? args.path ?? '');
    const content = String(args.content ?? args.new_string ?? '');
    return adhocScript(workspace, path, content) ? REASON : '';
  }
  if (SHELL_TOOLS.has(tool)) {
    const raw = args.command ?? args.cmd;
    const command = typeof raw === 'string' ? raw : '';
    const target = command ? adhocRun(workspace, command, readFile) : '';
    return target ? `${REASON} (refused running ${target})` : '';
  }
  return '';
}
