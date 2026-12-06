/** Harness-agnostic policy: a destructive git command over uncommitted work is refused. */

export const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell']);

// - the three ways a working-tree edit is thrown away without a stash or a commit first. `git checkout`
//   without a path is a branch switch or a flag, which keeps local edits, so the path form is what matches
const DESTRUCTIVE = [
  /\bgit\s+checkout\s+--\s+[^\s;&|]+/i,
  /\bgit\s+checkout\s+(?!--|-)[^\s;&|]+/i,
  /\bgit\s+restore\s+(?!--|-)/i,
  /\bgit\s+reset\s+--hard\b/i,
  /\bgit\s+clean\s+-[a-z]*f/i,
];
// - a command that only reads is not destructive, even when it names the same words in a message
const READ_ONLY = /\bgit\s+(?:status|diff|log|show|ls-files|rev-parse)\b/i;

export const REASON =
  'Destructive git command refused: `git checkout -- <path>`, `git restore`, `git reset --hard` and ' +
  '`git clean -f` discard every change in the working tree, including edits you meant to keep. To undo ' +
  'one edit, write the original bytes back from a copy you took, or re-apply the intended change. To ' +
  'drop a whole file, move it to `trash/` first so the bytes survive.';

/** Why a shell call would discard uncommitted work, or '' when it is ordinary work. */
export function destructiveGitRefusal({ tool, input }) {
  if (!SHELL_TOOLS.has(tool)) return '';
  const args = input ?? {};
  const raw = args.command ?? args.cmd;
  const command = typeof raw === 'string' ? raw : '';
  if (!command || READ_ONLY.test(command)) return '';
  return DESTRUCTIVE.some((pattern) => pattern.test(command)) ? REASON : '';
}
