/**
 * Protected Paths Extension (allow-list variant)
 *
 * Blocks write and edit operations outside the checkout it runs in.
 * Read-only tools (read, ls, rg, grep, find) are unaffected.
 *
 * Based on examples/extensions/protected-paths.ts, inverted from a
 * deny-list to an allow-list.
 */

import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { homedir } from 'node:os';
import { resolve } from 'node:path';

function canonicalize(input: string, cwd: string): string {
  let p = input.trim();
  if (p === '~' || p.startsWith('~/') || p.startsWith('~\\')) {
    const home = homedir();
    p = home + p.slice(1);
  }
  const abs = resolve(cwd, p);
  // Normalize separators and case for path comparison
  return abs.toLowerCase().replaceAll('\\', '/');
}

export default function (pi: ExtensionAPI) {
  pi.on('tool_call', async (event, ctx) => {
    if (event.toolName !== 'write' && event.toolName !== 'edit') {
      return undefined;
    }

    const raw = event.input.path;
    if (typeof raw !== 'string') {
      return { block: true, reason: 'Write path check requires a string path' };
    }
    const path = canonicalize(raw, ctx.cwd);
    const root = canonicalize(ctx.cwd, ctx.cwd);

    const allowed = path === root || path.startsWith(root + '/');

    if (!allowed) {
      if (ctx.hasUI) {
        ctx.ui.notify(`Blocked write outside ${root}: ${raw}`, 'warning');
      }
      return { block: true, reason: `Path "${raw}" is outside ${root}` };
    }

    return undefined;
  });
}
