/** Project guard extension: refusal chain, retrieval gate and response reminder over the shared policies. */

import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

interface ToolResult {
  isError: boolean;
  content: unknown[];
}

interface HostGuard {
  matches(name: string): boolean;
  arm(text: string): void;
  beforeTool(toolName: string, input: Record<string, unknown>, retrievalAvailable: boolean): string;
  afterTool(toolName: string, input: Record<string, unknown>, result: ToolResult): void;
  steer(): string;
  reminder(): string;
}

interface GuardModule {
  HostGuard: new (options: { host: string; workspace: string }) => HostGuard;
}

function repositoryRoot(): string {
  const configured = process.env.AI_PROJECT_ROOT;
  if (configured && existsSync(join(configured, 'harness', 'guards', 'host_guard.js'))) {
    return configured;
  }
  let folder = dirname(fileURLToPath(import.meta.url));
  while (true) {
    if (existsSync(join(folder, 'harness', 'guards', 'host_guard.js'))) {
      return folder;
    }
    const parent = dirname(folder);
    if (parent === folder) {
      return process.cwd();
    }
    folder = parent;
  }
}

function sessionKey(ctx: ExtensionContext): string {
  try {
    return ctx.sessionManager.getSessionId() || 'default';
  } catch {
    return 'default';
  }
}

export default async function (pi: ExtensionAPI) {
  const workspace = repositoryRoot();
  const loaded: GuardModule = await import(pathToFileURL(join(workspace, 'harness', 'guards', 'host_guard.js')).href);
  const guards = new Map<string, HostGuard>();

  const guardFor = (ctx: ExtensionContext): HostGuard => {
    const key = sessionKey(ctx);
    let guard = guards.get(key);
    if (!guard) {
      guard = new loaded.HostGuard({ host: 'pi', workspace });
      guards.set(key, guard);
    }
    return guard;
  };

  pi.on('input', async (event, ctx) => {
    guardFor(ctx).arm(event.text ?? '');
    return { action: 'continue' };
  });

  pi.on('context', async (event, ctx) => {
    const guard = guardFor(ctx);
    const notes: string[] = [];
    const steer = guard.steer();
    if (steer) notes.push(steer);
    const reminder = guard.reminder();
    if (reminder) notes.push(reminder);
    if (notes.length === 0) return undefined;
    return {
      messages: [
        ...event.messages,
        {
          role: 'system',
          content: [{ type: 'text', text: notes.join('\n\n') }],
          timestamp: Date.now(),
        },
      ],
    };
  });

  pi.on('tool_call', async (event, ctx) => {
    const guard = guardFor(ctx);
    const input = event.input ?? {};
    const available = pi.getAllTools().some((tool) => guard.matches(tool.name));
    const reason = guard.beforeTool(event.toolName, input, available);
    if (reason) return { block: true, reason };
    return undefined;
  });

  pi.on('tool_result', async (event, ctx) => {
    const guard = guardFor(ctx);
    const content = Array.isArray(event.content) ? event.content : [];
    guard.afterTool(event.toolName, event.input ?? {}, {
      isError: event.isError === true,
      content,
    });
    return undefined;
  });
}
