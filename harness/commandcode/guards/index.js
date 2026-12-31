/** Command Code mod adapter for the shared refusal chain and retrieval gate. */

import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { BlockerGate } from '../../policies/blocker_gate.js';
import { heavyLists } from '../../policies/deep_scan.js';
import { firstRefusal } from '../../policies/support/refusal_chain.js';
import { DENY_REASON, RetrievalGates } from '../../policies/retrieval_gate.js';
import { canonicalCall, isShell } from '../../policies/support/tool_vocabulary.js';

// - three folders above this adapter (harness/commandcode/guards), which is the checkout the guards protect
const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const HEAVY = heavyLists(WORKSPACE);

/** Translate one Command Code call into the canonical vocabulary. */
export function translate(toolName, input) {
  const args = input ?? {};
  if (!isShell(toolName)) return canonicalCall({ tool: toolName, input: args });
  // - Command Code keeps a command's extra flags in `args`, which the policies never read, so fold them in
  const parts = [args.command, ...(Array.isArray(args.args) ? args.args : [])].filter(
    (part) => typeof part === 'string',
  );
  return canonicalCall({ tool: toolName, input: { ...args, command: parts.join(' ') } });
}

/** The policies' answer for one Command Code call, or '' when the call is ordinary work. */
export function refusal(toolName, input) {
  return firstRefusal(translate(toolName, input), WORKSPACE, HEAVY);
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
  const blockers = new BlockerGate();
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
      blockers.arm(text ?? '');
      return { action: 'continue' };
    },
    // - a headless run never reaches transformInput, so the first turn also arms from the prompt it carries
    onTurnStart: ({ state, turnNumber }) => {
      if (turnNumber === 1) {
        gate().arm(lastUserText(state));
        blockers.arm(lastUserText(state));
      }
      return state;
    },
    // - a new session starts unsatisfied, so the first prompt must consult the index
    onSessionStart: () => {
      gates.drop(key);
      blockers.reset();
    },
    beforeToolCall: ({ toolName, input }) => {
      const call = translate(toolName, input);
      const latched = blockers.refusal();
      if (latched) return { block: true, additionalContext: latched };
      const reason = firstRefusal(call, WORKSPACE, HEAVY);
      if (reason) return { block: true, additionalContext: reason };
      if (!gate().blocked(call.tool, call.input)) return undefined;
      if (!retrievalVisible()) return undefined;
      return { block: true, additionalContext: DENY_REASON };
    },
    afterToolCall: ({ toolName, input, result, isError }) => {
      const call = translate(toolName, input);
      const content = Array.isArray(result) ? result : result ? [result] : [];
      blockers.observe(call, { isError: isError === true, content });
      if (isError === true) return undefined;
      gate().satisfy(call.tool, call.input, { isError: false, content });
      return undefined;
    },
    // - a direct answer with no lookup is steered back to the index, with the policy's own cap
    onStop: () => {
      if (blockers.refusal()) return undefined;
      const text = gate().steerText();
      return text ? { continue: true, reason: text } : undefined;
    },
  });
}
