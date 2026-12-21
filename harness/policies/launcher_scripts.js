/** Harness-agnostic policy: refuse an ad-hoc script that starts or stops a service stack. */

import { readFileSync } from 'node:fs';
import { isAbsolute, relative, resolve } from 'node:path';

import { commandText } from './shell_command.js';

export const WRITE_TOOLS = new Set(['write', 'edit', 'apply_patch', 'str_replace_editor', 'patch']);
// - what an ad-hoc stack script reaches for, and what a stack's own launcher already owns
const LAUNCHER_CALL = /launch_util|launch_module|scripts\.launchers|resolve_env/;
const RUNS_PYTHON = /(?:^|[\s;&|])(?:uv run )?python[0-9.]*\s+(?:"([^"]+\.py)"|'([^']+\.py)'|(\S+\.py))/gi;

export const REASON =
  'Ad-hoc stack script refused: a Python file outside scripts/ references launcher helpers ' +
  '(`scripts.launchers`, `launch_util`, `launch_module`, `resolve_env`), including monitoring or inspection ' +
  'imports such as `scripts.launchers.runtime.gpu_memory`. That bypasses the launcher, which owns port clearing, ' +
  'supervision and teardown. Move a reusable runner under `scripts/` (video benchmarks belong under ' +
  '`scripts/benchmarks/media_inputs/comfyui/` with a README line and test), or keep a scratch script free of ' +
  'launcher imports and talk to the running service over HTTP. Start the stack with ' +
  '`python -m scripts.launchers.<stack>` (koboldcpp for the chat stack), read readiness from its ports and ' +
  '`/v1/models`, and stop it with `python -m scripts.launchers.kill_all_services`. For one live llama.cpp check ' +
  'use `python -m scripts.launchers.llamacpp.llamacpp --probe`.';

/** Whether a path is a maintained Python script under the repository's `scripts/` tree. */
function inScripts(workspace, path) {
  const absolute = isAbsolute(path) ? path : resolve(workspace, path);
  const rel = relative(workspace, absolute);
  return Boolean(rel) && !rel.startsWith('..') && !isAbsolute(rel) && rel.split(/[\\/]/)[0].toLowerCase() === 'scripts';
}

/** Whether a written Python file would start or stop a stack itself. */
export function adhocScript(workspace, path, content) {
  if (!String(path).toLowerCase().endsWith('.py') || !content || !LAUNCHER_CALL.test(content)) return false;
  return !inScripts(workspace, path);
}

/** Whether a shell command runs a Python file outside `scripts/` that reaches for the launchers. */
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
  if (WRITE_TOOLS.has(tool)) {
    const path = String(args.file_path ?? args.path ?? '');
    const content = String(args.content ?? args.new_string ?? '');
    return adhocScript(workspace, path, content) ? REASON : '';
  }
  const command = commandText({ tool, input });
  if (command) {
    const target = adhocRun(workspace, command, readFile);
    return target ? `${REASON} (refused running ${target})` : '';
  }
  return '';
}
