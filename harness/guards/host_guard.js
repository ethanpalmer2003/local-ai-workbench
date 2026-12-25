/** Shared host runtime that adapts the harness-agnostic policies to each host tool vocabulary. */

import { firstRefusal } from '../policies/refusal_chain.js';
import { heavyLists } from '../policies/deep_scan.js';
import { DENY_REASON, RetrievalGate } from '../policies/retrieval_gate.js';
import { ResponseCheck } from '../policies/response_check.js';

const PATCH_TARGET = /^\*\*\* (?:Add|Update|Delete) File: (.+)$/m;

/** The path named by an apply_patch body, or ''. */
function patchPath(text) {
  const match = PATCH_TARGET.exec(text);
  return match ? match[1].trim() : '';
}

/** Translate one host call into the tool name and input the shared policies read. */
export function translateCall(host, toolName, input) {
  const args = input ?? {};
  if (host === 'pi' || host === 'oppi') {
    if (toolName === 'bg_run') return { tool: 'shell', input: args };
    return { tool: toolName, input: args };
  }
  if (host === 'goose') {
    if (toolName === 'developer__shell') return { tool: 'shell', input: args };
    if (toolName === 'developer__write' || toolName === 'developer__edit') {
      return { tool: toolName.split('__')[1], input: args };
    }
    if (toolName === 'tree') return { tool: 'list', input: args };
    if (toolName === 'read_image') return { tool: 'read', input: args };
    return { tool: toolName, input: args };
  }
  if (host === 'codex') {
    if (toolName === 'Bash' || toolName === 'exec_command' || toolName === 'bash') {
      const command = typeof args.command === 'string' ? args.command : args.cmd ?? '';
      return { tool: 'shell', input: { ...args, command } };
    }
    if (toolName === 'apply_patch') {
      const text = typeof args.command === 'string' ? args.command : typeof args.patch === 'string' ? args.patch : '';
      return { tool: 'write', input: { ...args, path: patchPath(text), content: text, patch: text } };
    }
    return { tool: toolName, input: args };
  }
  return { tool: toolName, input: args };
}

/** One session's refusal chain, retrieval gate and response reminder over a host vocabulary. */
export class HostGuard {
  constructor({ host = 'generic', workspace, heavy = heavyLists(workspace), maxSteers = 2 } = {}) {
    this.host = host;
    this.workspace = workspace;
    this.heavy = heavy;
    this.gate = new RetrievalGate({ maxSteers });
    this.check = new ResponseCheck();
  }

  /** Whether a tool name can satisfy the retrieval gate. */
  matches(name) {
    return this.gate.matches(name);
  }

  /** A fresh prompt arms the gate and the once-per-turn reminder. */
  arm(text) {
    this.gate.arm(text);
    this.check.arm(text);
  }

  /** The shared refusal reason for one host call, or ''. */
  refusal(toolName, input) {
    return firstRefusal(translateCall(this.host, toolName, input), this.workspace, this.heavy);
  }

  /** The reason a host call is refused before running, or ''. */
  beforeTool(toolName, input, retrievalAvailable = true) {
    const call = translateCall(this.host, toolName, input);
    const reason = firstRefusal(call, this.workspace, this.heavy);
    if (reason) return reason;
    if (!this.gate.blocked(call.tool, call.input)) return '';
    return retrievalAvailable ? DENY_REASON : '';
  }

  /** Feed one completed tool result to the retrieval gate. */
  afterTool(toolName, input, { isError = false, content = [] } = {}) {
    const call = translateCall(this.host, toolName, input);
    this.gate.satisfy(call.tool, call.input, { isError, content });
  }

  /** The next retrieval steer, or ''. */
  steer() {
    return this.gate.steerText();
  }

  /** The once-per-turn response reminder, or ''. */
  reminder() {
    return this.check.reminder();
  }

  /** Serializable state for a hook process that exits between events. */
  snapshot() {
    return {
      required: this.gate.required,
      satisfied: this.gate.satisfied,
      steers: this.gate.steers,
      armed: this.check.armed,
      delivered: this.check.delivered,
    };
  }

  /** Restore snapshot state in a fresh hook process. */
  restore(state) {
    if (!state || typeof state !== 'object') return;
    if (typeof state.required === 'boolean') this.gate.required = state.required;
    if (typeof state.satisfied === 'boolean') this.gate.satisfied = state.satisfied;
    if (Number.isInteger(state.steers)) this.gate.steers = state.steers;
    if (typeof state.armed === 'boolean') this.check.armed = state.armed;
    if (typeof state.delivered === 'boolean') this.check.delivered = state.delivered;
  }
}
