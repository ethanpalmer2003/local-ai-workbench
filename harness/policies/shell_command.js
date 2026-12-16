/** Harness-agnostic: the one shell tool set and command extraction every shell policy shares. */

import { WINDOWS_SHELL_TOOLS } from '../windows/tool_names.js';

export const SHELL_TOOLS = new Set([...WINDOWS_SHELL_TOOLS, 'bash', 'shell', 'shell_command']);

/** The command a shell call carries, or '' when the call is not a shell call or carries none. */
export function commandText({ tool, input }) {
  if (!SHELL_TOOLS.has(tool)) return '';
  const raw = input?.command ?? input?.cmd;
  return typeof raw === 'string' ? raw : '';
}
