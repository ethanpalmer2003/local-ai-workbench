/** dsh adapter for the shared deep-scan policy. */

import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { heavyLists, scanRefusal } from '../policies/deep_scan.js';
import { outputPipeRefusal } from '../policies/output_pipes.js';

export const inject = ['tools'];

// - the workspace is two folders above this bundle (harness/guard-deep-scan), so the lists come from the
//   ignore files that already decide what is local instead of a second copy that can disagree with them
const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const HEAVY = heavyLists(WORKSPACE);

export function apply(ctx) {
  ctx.effect(() =>
    ctx.tools.guard((exec) => {
      const call = { tool: exec.name, input: exec.arguments };
      return scanRefusal(call, WORKSPACE, HEAVY) || outputPipeRefusal(call) || undefined;
    }),
  );
}
