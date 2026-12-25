/** Canonical tool vocabulary shared by the adapters and policies. */

import { WINDOWS_SHELL_TOOLS } from '../../windows/tool_names.js';

export const SHELL = 'shell';
export const WRITE = 'write';
export const DELETE = 'delete';
export const SEARCH = 'search';
export const READ = 'read';

// - host adapters translate their own tool names into these categories before any policy reads a call
const SHELL_ALIASES = new Set([
  ...WINDOWS_SHELL_TOOLS,
  'bash',
  'Bash',
  'bg_run',
  'developer__shell',
  'exec_command',
  'monitor_command',
  'shell',
  'shell_command',
]);
const WRITE_ALIASES = new Set([
  'apply_patch',
  'developer__edit',
  'developer__write',
  'edit',
  'edit_file',
  'patch',
  'str_replace_editor',
  'write',
  'write_file',
]);
const DELETE_ALIASES = new Set(['delete', 'delete_file', 'remove_file', 'unlink']);
const SEARCH_ALIASES = new Set(['find', 'find_files', 'glob', 'grep', 'list', 'list_files', 'tree']);
const READ_ALIASES = new Set(['read', 'read_file', 'read_image', 'view']);

/** Canonical category for one host tool name, or the name itself when no local tool policy owns it. */
export function canonicalTool(name) {
  if (SHELL_ALIASES.has(name)) return SHELL;
  if (WRITE_ALIASES.has(name)) return WRITE;
  if (DELETE_ALIASES.has(name)) return DELETE;
  if (SEARCH_ALIASES.has(name)) return SEARCH;
  if (READ_ALIASES.has(name)) return READ;
  return name;
}

/** Whether a host tool name is a shell command tool. */
export function isShell(tool) {
  return canonicalTool(tool) === SHELL;
}

/** Whether a host tool name writes or edits a file. */
export function isWrite(tool) {
  return canonicalTool(tool) === WRITE;
}

/** Whether a host tool name deletes a file. */
export function isDelete(tool) {
  return canonicalTool(tool) === DELETE;
}

/** Whether a host tool name searches or lists a path. */
export function isSearch(tool) {
  return canonicalTool(tool) === SEARCH;
}

/** One host call with its tool name reduced to the canonical vocabulary. */
export function canonicalCall({ tool, input }) {
  return { tool: canonicalTool(tool), input: input ?? {} };
}
