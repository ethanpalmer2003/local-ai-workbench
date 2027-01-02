/** Harness-agnostic: the one refusal chain every adapter runs, in the one precedence order. */

import { commitChainRefusal } from '../commit_chain.js';
import { deleteGuardRefusal } from '../delete_guard.js';
import { scanRefusal } from '../deep_scan.js';
import { destructiveGitRefusal } from '../destructive_git.js';
import { fullRunRefusal } from '../full_runs.js';
import { inlinePythonRefusal, selfWrittenComputeRefusal } from '../inline_python.js';
import { jobWaitRefusal } from '../job_wait.js';
import { launcherRefusal } from '../launcher_scripts.js';
import { modelOpsRefusal } from '../model_ops.js';
import { outputPipeRefusal } from '../output_pipes.js';
import { probeRefusal } from '../probe_scripts.js';
import { thirdPartyWriteRefusal } from '../third_party_write.js';
import { restartGuardRefusal } from '../restart_guard.js';
import { reviewGateRefusal } from '../review_gate.js';
import { useBunRefusal } from '../use_bun.js';
import { harnessSmokeRefusal } from '../harness_smoke.js';

/** Every refusal a call earns, in precedence order, or an empty list for ordinary work. */
export function allRefusals(call, workspace, heavy) {
  return [
    scanRefusal(call, workspace, heavy),
    reviewGateRefusal(call),
    useBunRefusal(call),
    thirdPartyWriteRefusal(call, workspace, heavy),
    launcherRefusal(call, workspace),
    restartGuardRefusal(call),
    modelOpsRefusal(call),
    deleteGuardRefusal(call),
    outputPipeRefusal(call),
    probeRefusal(call, workspace),
    fullRunRefusal(call, workspace),
    destructiveGitRefusal(call),
    commitChainRefusal(call),
    jobWaitRefusal(call),
    inlinePythonRefusal(call),
    selfWrittenComputeRefusal(call),
    harnessSmokeRefusal(call, workspace),
  ].filter(Boolean);
}

/** The refusal text a call earns, appending every matched reason, or '' when ordinary work. */
export function firstRefusal(call, workspace, heavy) {
  return allRefusals(call, workspace, heavy).join('\n');
}
