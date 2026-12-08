/** Command Code mod adapter for the shared deep-scan, launcher-script, output-pipe and retrieval-gate policies. */

import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { heavyLists, scanRefusal } from '../../policies/deep_scan.js';
import { commitChainRefusal } from '../../policies/commit_chain.js';
import { destructiveGitRefusal } from '../../policies/destructive_git.js';
import { fullRunRefusal } from '../../policies/full_runs.js';
import { inlinePythonRefusal, selfWrittenComputeRefusal } from '../../policies/inline_python.js';
import { jobWaitRefusal } from '../../policies/job_wait.js';
import { launcherRefusal } from '../../policies/launcher_scripts.js';
import { outputPipeRefusal } from '../../policies/output_pipes.js';
import { probeRefusal } from '../../policies/probe_scripts.js';
import { DENY_REASON, RetrievalGates } from '../../policies/retrieval_gate.js';

// - three folders above this adapter (harness/commandcode/guards), which is the checkout the guards protect
const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const HEAVY = heavyLists(WORKSPACE);

// - Command Code names its own tools, so an adapter renames them into the vocabulary the policies read
const TOOL_NAMES = {
  shell_command: { tool: 'shell', command: true },
  monitor_command: { tool: 'shell', command: true },
  powershell: { tool: 'powershell', command: true },
  write_file: { tool: 'write' },
  edit_file: { tool: 'write' },
  glob: { tool: 'glob' },
  grep: { tool: 'grep' },
};

/** Translate one Command Code call, or undefined when no policy speaks for that tool. */
export function translate(toolName, input) {
  const spec = TOOL_NAMES[toolName];
  if (!spec) return undefined;
  const args = input ?? {};
  if (!spec.command) return { tool: spec.tool, input: args };
  // - Command Code keeps a command's extra flags in `args`, which the policies never read, so fold them in
  const parts = [args.command, ...(Array.isArray(args.args) ? args.args : [])].filter((part) => typeof part === 'string');
  return { tool: spec.tool, input: { ...args, command: parts.join(' ') } };
}

/** The policies' answer for one Command Code call, or '' when the call is ordinary work. */
export function refusal(toolName, input) {
  const call = translate(toolName, input);
  if (!call) return '';
  return (
    scanRefusal(call, WORKSPACE, HEAVY) ||
    launcherRefusal(call, WORKSPACE) ||
    outputPipeRefusal(call) ||
    probeRefusal(call, WORKSPACE) ||
    fullRunRefusal(call) ||
    destructiveGitRefusal(call) ||
    commitChainRefusal(call) ||
    jobWaitRefusal(call) ||
    inlinePythonRefusal(call) ||
    selfWrittenComputeRefusal(call)
  );
}

/** The text of one message's content, whether it is a string or text blocks. */
function messageText(message) {
  const content = message?.content;
  if (typeof content === 'string') return content;
  if (!Array.isArray(content)) return '';
  return content
    .filter((block) => block?.type === 'text' && typeof block.text === 'string')
    .map((block) => block.text)
    .join('\n');
}

/** The last user message in a run's durable state, which is the prompt a headless run also carries. */
function lastUserText(state) {
  const messages = Array.isArray(state?.messages) ? state.messages : [];
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index]?.role === 'user') return messageText(messages[index]);
  }
  return '';
}

export default function (cmd) {
  const gates = new RetrievalGates({ maxSteers: 2 });
  const key = 'command-code';
  const gate = () => gates.for(key);

  /** Fail open: with no visible index tool the gate could never be satisfied, so allow. */
  const retrievalVisible = () => {
    try {
      return (cmd.getAllTools?.() ?? []).some((name) => gate().matches(name));
    } catch {
      return false;
    }
  };

  cmd.hooks({
    // - a typed prompt re-arms the gate immediately, before the turn builds the run's state
    transformInput: ({ text }) => {
      gate().arm(text ?? '');
      return { action: 'continue' };
    },
    // - a headless run never reaches transformInput, so the first turn also arms from the prompt it carries
    onTurnStart: ({ state, turnNumber }) => {
      if (turnNumber === 1) gate().arm(lastUserText(state));
      return state;
    },
    // - a new session starts unsatisfied, so the first prompt must consult the index
    onSessionStart: () => {
      gates.drop(key);
    },
    beforeToolCall: ({ toolName, input }) => {
      const reason = refusal(toolName, input);
      if (reason) return { block: true, additionalContext: reason };
      const args = input ?? {};
      if (!gate().blocked(toolName, args)) return undefined;
      if (!retrievalVisible()) return undefined;
      return { block: true, additionalContext: DENY_REASON };
    },
    afterToolCall: ({ toolName, input, result, isError }) => {
      if (isError === true) return undefined;
      const content = Array.isArray(result) ? result : result ? [result] : [];
      gate().satisfy(toolName, input ?? {}, { isError: false, content });
      return undefined;
    },
    // - a direct answer with no lookup is steered back to the index, with the policy's own cap
    onStop: () => {
      const text = gate().steerText();
      return text ? { continue: true, reason: text } : undefined;
    },
  });
}
