/** Harness-agnostic policy: refuse an ad-hoc script that starts or stops a service stack. */

import { readFileSync } from 'node:fs';
import { isAbsolute, relative, resolve } from 'node:path';

import { commandText } from './support/shell_command.js';
import { isWrite } from './support/tool_vocabulary.js';
import { withMatch } from './support/refusal_detail.js';
import { insideWorkspace } from './support/workspace.js';

// - what an ad-hoc stack script reaches for, and what a stack's own launcher already owns
const LAUNCHER_CALL = /launch_util|launch_module|src\.launchers|resolve_env/;
const RUNS_PYTHON = /(?:^|[\s;&|])(?:uv run )?python[0-9.]*\s+(?:"([^"]+\.py)"|'([^']+\.py)'|(\S+\.py))/gi;

export const REASON =
  'Ad-hoc stack script refused: a Python file outside src/ references launcher helpers ' +
  '(`src.launchers`, `launch_util`, `launch_module`, `resolve_env`), including monitoring or inspection ' +
  'imports. That bypasses the launcher, which owns port clearing, supervision and teardown. Move a reusable ' +
  'runner under `src/`, or keep a scratch script free of launcher imports and talk to the running service ' +
  'over HTTP. Start a stack through its launcher (routine entry points: `bin/README.md`; modules under ' +
  '`src.launchers`), read readiness from its port, and stop it with ' +
  '`python -m src.launchers.kill_all_services`. For one live llama.cpp check use ' +
  '`python -m src.launchers.llamacpp.llamacpp --probe`.';

/** Whether a path is a maintained Python script under the repository's `src/` tree. */
function inScripts(workspace, path) {
  return insideWorkspace(workspace, path).split(/[\\/]/)[0].toLowerCase() === 'src';
}

/** Whether a written Python file would start or stop a stack itself. */
export function adhocScript(workspace, path, content) {
  if (!String(path).toLowerCase().endsWith('.py') || !content || !LAUNCHER_CALL.test(content)) return false;
  return !inScripts(workspace, path);
}

/** Whether a shell command runs a Python file outside `src/` that reaches for the launchers. */
export function adhocRun(workspace, command, readFile = (file) => readFileSync(file, 'utf8')) {
  for (const match of command.matchAll(RUNS_PYTHON)) {
    const target = match[1] ?? match[2] ?? match[3] ?? '';
    if (!target || inScripts(workspace, target)) continue;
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
  if (isWrite(tool)) {
    const path = String(args.file_path ?? args.path ?? '');
    const content = String(args.content ?? args.new_string ?? '');
    return adhocScript(workspace, path, content) ? withMatch(REASON, `write ${path}`) : '';
  }
  const command = commandText({ tool, input });
  if (command) {
    const target = adhocRun(workspace, command, readFile);
    return target ? withMatch(REASON, `run ${target}`) : '';
  }
  return '';
}
