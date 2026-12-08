/** OpenCode V2 adapter for the shared deep-scan, launcher-script and retrieval-gate policies. */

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

// - three folders above this adapter (harness/opencode/guards), which is the checkout the guards protect
const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const HEAVY = heavyLists(WORKSPACE);

/** The denial the model reads; a hook error aborts the call before it runs. */
function refuse(reason) {
  throw new Error(reason);
}

export default {
  id: 'local.project-guards',
  async setup(ctx) {
    // - Code Mode reaches every tool through one `execute` call; the gate allows that call and checks each
    //   nested tool, which still fires this hook
    const gates = new RetrievalGates({ allow: ['execute'] });
    const gateFor = (sessionID) => gates.for(sessionID ?? 'session');

    // - a new user prompt is the only arming signal, so a lookup from an earlier turn does not count
    await ctx.session.hook('prompt', (event) => {
      gateFor(event.sessionID).arm(event.prompt?.text ?? '');
    });

    await ctx.tool.hook('execute.before', async (event) => {
      const call = { tool: event.tool, input: event.input ?? {} };
      const refusal =
        scanRefusal(call, WORKSPACE, HEAVY) ||
        launcherRefusal(call, WORKSPACE) ||
        outputPipeRefusal(call) ||
        probeRefusal(call, WORKSPACE) ||
        fullRunRefusal(call) ||
        destructiveGitRefusal(call) ||
        commitChainRefusal(call) ||
        jobWaitRefusal(call) ||
        inlinePythonRefusal(call) ||
        selfWrittenComputeRefusal(call);
      if (refusal) refuse(refusal);
      const gate = gateFor(event.sessionID);
      if (!gate.blocked(event.tool, call.input)) return;
      // - fail open: with no index tool visible the gate could never be satisfied
      if (!(await retrievalVisible(ctx, gate))) return;
      refuse(DENY_REASON);
    });

    await ctx.tool.hook('execute.after', (event) => {
      if (event.status !== 'completed') return;
      const content = event.result?.content;
      gateFor(event.sessionID).satisfy(event.tool, event.input ?? {}, {
        isError: false,
        content: Array.isArray(content) ? content : content ? [content] : [],
      });
    });

    // - OpenCode has no turn-stopping hook, so a direct answer is steered at the next model request
    await ctx.session.hook('context', (event) => {
      const text = gateFor(event.sessionID).steerText();
      if (text) event.system.push({ type: 'text', text });
    });
  },
};

/** Whether a registered tool can satisfy the gate. */
async function retrievalVisible(ctx, gate) {
  try {
    const tools = await ctx.tool.list();
    return tools.some((tool) => gate.matches(tool.name ?? tool.id));
  } catch {
    return false;
  }
}
