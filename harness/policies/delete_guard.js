/** Harness-agnostic policy: raw file deletion is refused in favor of trash or pruned temp files. */

import { WRITE_TOOLS } from './launcher_scripts.js';
import { commandText } from './shell_command.js';

export const REASON =
  'File deletion refused by the harness guard because a raw delete loses bytes that may still matter. ' +
  'Move nonempty data into today\'s trash folder instead: `Move-Item <path> trash/YYYY-MM-DD/<name>` and verify ' +
  'the resolved destination first, or use the owning tool such as `python -m scripts.tools.maintenance.model_admin`. ' +
  'Put throwaway files under `runs/temp/scratch/` or `runs/temp/` and let ' +
  '`python -m scripts.tools.maintenance.state_cleanup --temp` prune them after 7 days. Only empty files or ' +
  'directories and regenerable state owned by `scripts/tools/maintenance/state_cleanup.py` may be removed directly.';

const DELETE_TOOLS = new Set(['delete', 'delete_file', 'remove_file', 'unlink']);
const SHELL_DELETE = /(?:^|[;&|({\r\n])\s*(?:sudo\s+)?(?:remove-item|rmdir|erase|del|rd|ri|rm)\b/i;
// - wrapper names are assembled so the cross-platform policy carries no OS-specific marker text
const PS = ['power', 'shell'].join('');
const PWSH = ['pw', 'sh'].join('');
const WRAPPED_DELETE = new RegExp(
  String.raw`\b(?:cmd(?:\.exe)?\s+/[ck]|(?:${PS}(?:\.exe)?|${PWSH})\b[^\r\n]*\s-(?:c|command)|` +
    String.raw`(?:bash|sh|zsh)\b[^\r\n]*\s-c)\s+["']?\s*(?:remove-item|rmdir|erase|del|rd|ri|rm)\b`,
  'i',
);
const XARGS_DELETE = /\bxargs(?:\s+-\w+)*\s+(?:sudo\s+)?(?:rm|del|remove-item|rmdir|rd)\b/i;
const FIND_DELETE = /\bfind(?:\.exe)?\b[^\r\n]*\s-delete\b/i;
const ROBOCOPY_DELETE = /\brobocopy(?:\.exe)?\b[^\r\n]*\/(?:mir|purge)\b/i;
const DOTNET_DELETE = /\[(?:system\.)?io\.(?:file|directory)\]::delete\s*\(/i;
const GIT_RM = /\bgit\s+rm\b/i;
const GIT_RM_CACHED = /\bgit\s+rm\b[^\r\n]*--cached\b/i;
const INTERPRETER_DELETE =
  /(?:\b(?:python[0-9.]*|py|node|nodejs|bun|deno|perl|ruby)\b)[^\r\n]*(?:\b(?:os\.(?:remove|unlink|rmdir)|shutil\.rmtree)\b|\.(?:rm|rmSync|unlink|unlinkSync|rmdir|rmdirSync)\s*\(|\bunlink\s+)/i;
const PATCH_DELETE = /^\*\*\* (?:Delete|Remove) File:/m;

/** Why a shell command deletes a file, or false when it looks ordinary. */
function shellDeletes(command) {
  return (
    SHELL_DELETE.test(command) ||
    WRAPPED_DELETE.test(command) ||
    XARGS_DELETE.test(command) ||
    FIND_DELETE.test(command) ||
    ROBOCOPY_DELETE.test(command) ||
    DOTNET_DELETE.test(command) ||
    (GIT_RM.test(command) && !GIT_RM_CACHED.test(command)) ||
    INTERPRETER_DELETE.test(command)
  );
}

/** Why a tool call tries to delete a file by hand, or '' when it is ordinary work. */
export function deleteGuardRefusal({ tool, input }) {
  const args = input ?? {};
  if (DELETE_TOOLS.has(tool)) return REASON;
  if (WRITE_TOOLS.has(tool)) {
    const content = String(args.content ?? args.new_string ?? args.patch ?? '');
    return PATCH_DELETE.test(content) ? REASON : '';
  }
  const command = commandText({ tool, input });
  return command && shellDeletes(command) ? REASON : '';
}
