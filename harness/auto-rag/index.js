/** dsh adapter for the shared retrieval-gate policy. */

import { randomUUID } from 'node:crypto';

import { DENY_REASON, RetrievalGates } from '../policies/retrieval_gate.js';

export const inject = ['tools'];

/** Recursively freeze a plain message the way createUserMessage would. */
function freeze(value) {
  if (value !== null && typeof value === 'object' && !Object.isFrozen(value)) {
    for (const key of Object.keys(value)) freeze(value[key]);
    Object.freeze(value);
  }
  return value;
}

/** One identified, frozen user-role notice carrying our own source kind. */
function notice(text, summary) {
  const message = {
    role: 'user',
    content: [{ type: 'text', text }],
    source: { kind: 'auto-rag', form: 'notice', summary },
    id: randomUUID(),
  };
  return freeze(structuredClone(message));
}

export function apply(ctx, config = {}) {
  const gates = new RetrievalGates({
    maxSteers: config.maxSteers ?? 2,
    allow: config.extraAllow ?? [],
    retrieval: config.extraRetrieval ?? [],
  });

  /** Fail open: when no retrieval tool is visible the gate cannot be satisfied, so allow. */
  function retrievalAvailable(agent, gate) {
    try {
      return ctx.tools.definitions(agent).some((definition) => gate.matches(definition.name));
    } catch {
      return false;
    }
  }

  ctx.on('agent/created', ({ agent }) => {
    gates.drop(agent);
  });

  // - a fresh user message re-arms the gate when it looks like a code question; the suffix only refines,
  //   so a bare filename mention in plain discussion does not arm it
  ctx.on('agent/pre-step', ({ agent, messages }, next) => {
    const userText = messages
      .filter((message) => message.source?.kind === 'user')
      .map((message) =>
        message.content
          .filter((block) => block.type === 'text')
          .map((block) => block.text)
          .join('\n'),
      )
      .join('\n');
    gates.for(agent).arm(userText);
    return next();
  });

  // - while retrieval is outstanding, deny gated code searches until an index lookup succeeds
  ctx.on('tools/pre-execute', async (exec, next) => {
    const gate = gates.for(exec.agent);
    if (!gate.blocked(exec.name, exec.arguments)) return next();
    if (!retrievalAvailable(exec.agent, gate)) return next();
    return { kind: 'deny', reason: DENY_REASON };
  });

  // - one successful lookup satisfies the gate; delegate everything downstream
  ctx.on('tools/post-execute', async (exec, result, next) => {
    gates.for(exec.agent).satisfy(exec.name, exec.arguments, result);
    return next();
  });

  // - a direct answer with no lookup gets steered back to the index, with a cap
  ctx.on('agent/turn-stopping', async ({ agent }) => {
    const gate = gates.for(agent);
    const text = gate.steerText();
    if (text) agent.steer(notice(text, `retrieval required (${gate.steers}/${gate.maxSteers})`));
  });
}
