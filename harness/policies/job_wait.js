/** Harness-agnostic policy: a blocking job wait is not how a launcher reaches ready. */

export const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell', 'shell_command']);
// - a supervising launcher blocks until shutdown, so waiting on its job never observes readiness
const WAIT = /\bWait-Job\b|\bReceive-Job\b[^;|&]*\s-Wait\b/i;

export const REASON =
  'A blocking job wait never observes readiness: a supervising launcher runs until shutdown, and its job ' +
  'running is the healthy state. Read the port, `/health` or `/v1/models`, or tail the log instead.';

/** Why a shell call blocks on a job, or '' when it reads state that already exists. */
export function jobWaitRefusal({ tool, input }) {
  if (!SHELL_TOOLS.has(tool)) return '';
  const command = String(input?.command ?? input?.cmd ?? '').replace(/"[^"]*"|'[^']*'/g, '');
  return WAIT.test(command) ? REASON : '';
}
