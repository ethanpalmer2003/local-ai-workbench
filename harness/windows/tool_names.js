/** Windows harness tool names mapped into the harness-agnostic policy vocabulary. */

export const POWERSHELL_TOOL = 'pwsh';
export const POWERSHELL_COMMAND_TOOL = 'powershell';
export const WINDOWS_SHELL_TOOLS = [POWERSHELL_TOOL, POWERSHELL_COMMAND_TOOL];

export const COMMAND_CODE_WINDOWS_TOOLS = {
  powershell: { tool: 'powershell', command: true },
};
