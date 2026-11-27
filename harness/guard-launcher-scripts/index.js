/** dsh adapter for the shared launcher-script policy. */

import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { launcherRefusal } from '../policies/launcher_scripts.js';

export const inject = ['tools'];

// - the workspace is two folders above this bundle (harness/guard-launcher-scripts)
const WORKSPACE = join(dirname(fileURLToPath(import.meta.url)), '..', '..');

export function apply(ctx) {
  ctx.effect(() =>
    ctx.tools.guard((exec) => launcherRefusal({ tool: exec.name, input: exec.arguments }, WORKSPACE) || undefined),
  );
}
