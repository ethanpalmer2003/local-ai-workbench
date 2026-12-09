/** Harness-agnostic: the one shell tool set and command extraction every shell policy shares. */

export const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell', 'shell_command']);

/** The command a shell call carries, or '' when the call is not a shell call or carries none. */
export function commandText({ tool, input }) {
  if (!SHELL_TOOLS.has(tool)) return '';
  const raw = input?.command ?? input?.cmd;
  return typeof raw === 'string' ? raw : '';
}
