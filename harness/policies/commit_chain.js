/** Harness-agnostic policy: a commit runs alone or before `&&`, so its exit code is never hidden. */

export const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell', 'shell_command']);
const COMMIT = /\bgit\s+commit\b/i;
// - `;`, a pipe and `||` all let a later command decide the exit code. `&&` stops on a failed commit
const HIDES_EXIT = /(?:\|\||[;|])/;

export const REASON =
  'A git commit chained with `;`, `|` or `||` reports the last command exit code, so a refused commit ' +
  'reads as success. Run the commit alone, or chain it with `&&`, and check `git log --oneline -1`.';

/** Why a shell call hides a commit's exit code, or '' when the commit is the last thing that runs. */
export function commitChainRefusal({ tool, input }) {
  if (!SHELL_TOOLS.has(tool)) return '';
  const command = String(input?.command ?? input?.cmd ?? '').replace(/"[^"]*"|'[^']*'/g, '');
  const match = COMMIT.exec(command);
  if (!match) return '';
  return HIDES_EXIT.test(command.slice(match.index + match[0].length)) ? REASON : '';
}
