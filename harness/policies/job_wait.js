/** Harness-agnostic policy: a blocking job wait is not how a launcher reaches ready. */

import { commandText } from './support/shell_command.js';
import { withMatch } from './support/refusal_detail.js';

// - a supervising launcher blocks until shutdown, so waiting on its job never observes readiness
const WAIT = /\bWait-Job\b|\bReceive-Job\b[^;|&]*\s-Wait\b/i;

export const REASON =
  'A blocking job wait never observes readiness: a supervising launcher runs until shutdown, and its job ' +
  'running is the healthy state. Read the port, `/health` or `/v1/models`, or tail the log instead.';

/** Why a shell call blocks on a job, or '' when it reads state that already exists. */
export function jobWaitRefusal({ tool, input }) {
  const command = commandText({ tool, input }).replace(/"[^"]*"|'[^']*'/g, '');
  const match = WAIT.exec(command);
  return match ? withMatch(REASON, match[0]) : '';
}
