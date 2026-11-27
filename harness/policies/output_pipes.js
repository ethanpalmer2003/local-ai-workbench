/** Harness-agnostic policy: a long run must write its output to a log, not a tail pipe. */

export const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell']);

// - `Select-Object -Last` must read every line before it prints one, so a run piped into it shows
//   nothing until it exits and a crash loses the tail that explains it
const HIDDEN_TAIL = /\|\s*Select-Object\s+-(?:Last|Skip)\b/i;

// - only runs that outlive a turn need this: a command chain that completes in a second can stay as is
const LONG_RUN =
  /\bgraphify\s+(?:label|update|extract|build|cluster-only|export)\b|scripts\.(?:benchmarks|tests)\.|llama-server|\buv\s+(?:tool\s+)?install\b|\bpip\s+install\b|\bpytest\b/i;

export const REASON =
  'Progress-hiding pipe refused: `Select-Object -Last` keeps every line until the run exits, so a long ' +
  'run shows no progress and a crash loses its own explanation. Send the output to a log and tail it, ' +
  'for example `python -m <module> *> runs\\state\\temp\\<name>.log`, then `Get-Content <log> -Tail 20`; ' +
  'keep the pipe for output that is already complete.';

/** Why a shell call hides a long run's progress, or '' when the call is fine. */
export function outputPipeRefusal({ tool, input }) {
  if (!SHELL_TOOLS.has(tool)) return '';
  const args = input ?? {};
  const raw = args.command ?? args.cmd;
  const command = typeof raw === 'string' ? raw : '';
  if (!command || !LONG_RUN.test(command) || !HIDDEN_TAIL.test(command)) return '';
  return REASON;
}
