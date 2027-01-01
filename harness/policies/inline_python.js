/** Harness-agnostic policy: no multi-line Python through a shell, and no unbounded self-written compute. */

import { commandText } from './support/shell_command.js';
import { withMatch } from './support/refusal_detail.js';

// - `python -c` with a newline or a quote in its program is the shape that breaks: the shell rewrites the
//   quoting, a heredoc arrives mangled, and the failure looks like a bug in the code being tested
const INLINE_PYTHON = /(?:\bpython[0-9.]*|\bpy)\s+(?:-c|--command)\b/;
// - a program that walks a tree, parses it and loops is compute the agent wrote, not a tool it called
const SELF_WRITTEN_WORK =
  /\b(?:itertools\.combinations|itertools\.product|itertools\.permutations)\b|for \w+ in (?:range|itertools)/;
const AST_WALK = /\bast\.walk\b|\bast\.parse\b/;

export const INLINE_REASON =
  'Inline Python through a shell refused: a multi-line or heavily quoted program cannot survive the shell ' +
  'reliably, so it fails as a quoting bug or runs something other than what was written. Write it to a file ' +
  'under the state temp folder and run that file, or use `python -m src.<owner>` for work the repository ' +
  'already owns.';

export const COMPUTE_REASON =
  'Unbounded self-written compute refused: a program that parses the tree and then loops over combinations ' +
  'or a large range is a search, not a check, and it runs for minutes with nothing to review. Name the answer ' +
  'first, then take the smallest measurement that decides it: a handful of named cases, or the existing tool ' +
  'that already computes the number (ruff for McCabe). A search belongs in `src/` where a benchmark can ' +
  'time it and a test can pin it.';

/** Why a shell call carries inline Python the shell cannot survive, or '' when it is fine. */
export function inlinePythonRefusal({ tool, input }) {
  const command = commandText({ tool, input });
  if (!command || !INLINE_PYTHON.test(command)) return '';
  // - a single short line is readable and survives; anything with a newline or a quote is the broken shape
  const after = command.slice(command.search(INLINE_PYTHON));
  const program = after.replace(/^[^ ]+\s+(?:-c|--command)\s*/, '');
  const multi_line = /\r|\n/.test(command);
  const quoted = /["']{2,}|""|''/.test(program) || (program.match(/["']/g) ?? []).length > 2;
  return multi_line || quoted
    ? withMatch(INLINE_REASON, `${multi_line ? 'newline' : 'quoted argument'}: ${command}`)
    : '';
}

/** Why a shell call runs an unbounded search the agent wrote, or '' when it is a named measurement. */
export function selfWrittenComputeRefusal({ tool, input }) {
  const command = commandText({ tool, input });
  if (!command) return '';
  if (!INLINE_PYTHON.test(command)) return '';
  const parses_tree = AST_WALK.test(command);
  const searches = SELF_WRITTEN_WORK.test(command);
  return parses_tree && searches ? withMatch(COMPUTE_REASON, command) : '';
}
