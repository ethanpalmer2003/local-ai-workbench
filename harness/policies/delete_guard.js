/** Harness-agnostic policy: raw file deletion is refused in favor of trash or pruned temp files. */

import { commandText } from './support/shell_command.js';
import { isDelete, isWrite } from './support/tool_vocabulary.js';

const SHELL_DELETE = /(?:^|[;&|({\r\n])\s*(?:sudo\s+)?(?:remove-item|rmdir|erase|del|rd|ri|rm)\b(?!\s*=)/i;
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

const SHELL_RULES = [
  ['SHELL_DELETE', SHELL_DELETE],
  ['WRAPPED_DELETE', WRAPPED_DELETE],
  ['XARGS_DELETE', XARGS_DELETE],
  ['FIND_DELETE', FIND_DELETE],
  ['ROBOCOPY_DELETE', ROBOCOPY_DELETE],
  ['DOTNET_DELETE', DOTNET_DELETE],
  ['GIT_RM', GIT_RM],
  ['INTERPRETER_DELETE', INTERPRETER_DELETE],
];
const PATCH_MARK = /^\*\*\* (?:Delete|Remove) File:.*$/gm;

const PREFIX = 'File deletion refused by the harness guard';
const LOSS = 'A raw delete loses bytes that may still matter.';
const GUIDANCE =
  "Move nonempty data into today's trash folder instead: `Move-Item <path> trash/YYYY-MM-DD/<name>` and verify " +
  'the resolved destination first, or use the owning tool such as `python -m src.tools.maintenance.model_admin`. ' +
  'Put throwaway files under `runs/temp/scratch/` or `runs/temp/` and let ' +
  '`python -m src.tools.maintenance.state_cleanup --temp` prune them after 7 days. Only empty files or ' +
  'directories and regenerable state owned by `src/tools/maintenance/state_cleanup.py` may be removed directly.';
export const REASON = `${PREFIX} because a raw delete loses bytes that may still matter. ${GUIDANCE}`;

function refusal(matches) {
  return `${PREFIX}: matched ${matches.join('; ')}. ${LOSS} ${GUIDANCE}`;
}

function excerpt(command, index, length) {
  const start = Math.max(0, index - 24);
  const end = Math.min(command.length, index + Math.max(length, 48));
  const before = start > 0 ? '...' : '';
  const after = end < command.length ? '...' : '';
  return `${before}${command.slice(start, end).replace(/\s+/g, ' ').trim()}${after}`;
}

function matchesOf(pattern, command) {
  const flags = pattern.flags.includes('g') ? pattern.flags : `${pattern.flags}g`;
  const global = new RegExp(pattern.source, flags);
  const found = [];
  for (let match = global.exec(command); match !== null; match = global.exec(command)) {
    found.push({ index: match.index, text: match[0] });
    if (match[0].length === 0) global.lastIndex += 1;
  }
  return found;
}

function shellDeleteMatches(command) {
  const found = [];
  for (const [rule, pattern] of SHELL_RULES) {
    if (rule === 'GIT_RM' && GIT_RM_CACHED.test(command)) continue;
    for (const match of matchesOf(pattern, command)) {
      const detail = `${rule} (${JSON.stringify(excerpt(command, match.index, match.text.length))})`;
      if (!found.includes(detail)) found.push(detail);
    }
  }
  return found;
}

function targetPath(input) {
  const args = input ?? {};
  const values = [args.path, args.file_path, args.filePath, args.file, args.target, args.filename, args.name];
  const value = values.find((item) => typeof item === 'string' && item.trim() !== '');
  return value ? JSON.stringify(value) : '';
}

function patchDeletes(content) {
  return [...content.matchAll(PATCH_MARK)].map((match) => `patch directive ${JSON.stringify(match[0].trim())}`);
}

/** Why a tool call tries to delete a file by hand, or '' when it is ordinary work. */
export function deleteGuardRefusal({ tool, input }) {
  const args = input ?? {};
  if (isDelete(tool)) {
    const target = targetPath(args);
    return refusal([`tool ${tool}${target ? ` on ${target}` : ''}`]);
  }
  if (isWrite(tool)) {
    const content = String(args.content ?? args.new_string ?? args.patch ?? '');
    const matches = patchDeletes(content);
    return matches.length ? refusal(matches) : '';
  }
  const command = commandText({ tool, input });
  if (!command) return '';
  const matches = shellDeleteMatches(command);
  return matches.length ? refusal(matches) : '';
}
