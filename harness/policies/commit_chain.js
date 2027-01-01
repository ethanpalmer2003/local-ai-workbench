/** Harness-agnostic policy: a commit runs alone, so its exit code and its place in the sequence stay visible. */

import { commandText } from './support/shell_command.js';
import { withMatch } from './support/refusal_detail.js';

const COMMIT = /\bgit\s+commit\b/i;
const CHAIN = /&&|;|\|\||\|/;
// the one allowed prefix: stage, then commit, nothing else in either direction
const ADD_ONLY = /^\s*git\s+add\b[^;|&]*&&\s*$/i;

export const REASON =
  'A git commit chained with verification or other commands hides which step failed. ' +
  'Run verification as its own command, then `git commit` alone, or `git add ... && git commit` alone.';

/** Why a shell call chains a commit with other work, or '' when the commit runs alone (add prefix allowed). */
export function commitChainRefusal({ tool, input }) {
  const command = commandText({ tool, input }).replace(/"[^"]*"|'[^']*'/g, '');
  const match = COMMIT.exec(command);
  if (!match) return '';
  const before = command.slice(0, match.index);
  const after = command.slice(match.index + match[0].length);
  const chainedBefore = before.trim() !== '' && !ADD_ONLY.test(before);
  return chainedBefore || CHAIN.test(after) ? withMatch(REASON, command) : '';
}
