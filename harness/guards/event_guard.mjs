#!/usr/bin/env bun
/** Command-hook bridge for goose and Codex over the shared host guard. */

import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

import { HostGuard } from './host_guard.js';

function parseOptions(argv) {
  const options = { host: 'goose', workspace: process.cwd(), stateDir: '', retrievalVisible: true };
  for (let index = 0; index < argv.length; index += 1) {
    const name = argv[index];
    const value = argv[index + 1];
    if (name === '--host' && value) {
      options.host = value;
      index += 1;
    } else if (name === '--workspace' && value) {
      options.workspace = value;
      index += 1;
    } else if (name === '--state-dir' && value) {
      options.stateDir = value;
      index += 1;
    } else if (name === '--no-retrieval' && value === undefined) {
      options.retrievalVisible = false;
    } else if (name === '--retrieval-visible') {
      options.retrievalVisible = value !== 'false';
      index += 1;
    }
  }
  if (!options.stateDir) options.stateDir = join(options.workspace, 'runs', 'temp', 'harness-guards');
  return options;
}

function stateFile(directory, sessionId) {
  const safe = String(sessionId ?? 'default').replace(/[^a-zA-Z0-9._-]/g, '_') || 'default';
  return join(directory, `${safe}.json`);
}

function gooseResult(output) {
  if (!output || typeof output !== 'object') {
    return { isError: false, content: output == null ? [] : [output] };
  }
  const content = Array.isArray(output.content) ? output.content : [];
  return { isError: output.isError === true, content };
}

function codexResult(payload) {
  const response = payload.tool_response;
  return { isError: false, content: response == null ? [] : [response] };
}

function outputText(value) {
  if (!value) return '';
  return typeof value === 'string' ? value : JSON.stringify(value);
}

/**
 * @param {any} payload
 * @param {{host: string, workspace: string, stateDir: string, retrievalVisible?: boolean}} options
 */
export function processEvent(payload, options) {
  const { host, workspace, stateDir, retrievalVisible = true } = options;
  mkdirSync(stateDir, { recursive: true });
  const session = payload.session_id ?? payload.sessionId ?? payload.thread_id ?? 'default';
  const file = stateFile(stateDir, session);
  const guard = new HostGuard({ host, workspace });
  if (existsSync(file)) {
    try {
      guard.restore(JSON.parse(readFileSync(file, 'utf8')));
    } catch {
      // - unreadable state starts a clean session instead of wedging hooks
    }
  }
  const event = payload.hook_event_name ?? payload.event;
  let output = '';
  if (host === 'goose') {
    if (event === 'UserPromptSubmit') {
      guard.arm(payload.message ?? payload.matcher_context ?? '');
    } else if (event === 'PreToolUse') {
      const reason = guard.beforeTool(payload.tool_name ?? '', payload.tool_input ?? {}, retrievalVisible);
      if (reason) output = outputText({ decision: 'block', reason });
    } else if (event === 'PostToolUse') {
      guard.afterTool(payload.tool_name ?? '', payload.tool_input ?? {}, gooseResult(payload.tool_output));
    } else if (event === 'Stop') {
      const reason = guard.steer();
      if (reason) output = outputText({ decision: 'block', reason });
    }
  } else if (host === 'codex') {
    if (event === 'UserPromptSubmit') {
      guard.arm(payload.prompt ?? '');
      const reminder = guard.reminder();
      if (reminder) {
        output = outputText({
          hookSpecificOutput: { hookEventName: 'UserPromptSubmit', additionalContext: reminder },
        });
      }
    } else if (event === 'PreToolUse') {
      const reason = guard.beforeTool(payload.tool_name ?? '', payload.tool_input ?? {}, retrievalVisible);
      if (reason) {
        output = outputText({
          hookSpecificOutput: {
            hookEventName: 'PreToolUse',
            permissionDecision: 'deny',
            permissionDecisionReason: reason,
          },
        });
      }
    } else if (event === 'PostToolUse') {
      guard.afterTool(payload.tool_name ?? '', payload.tool_input ?? {}, codexResult(payload));
    } else if (event === 'Stop') {
      const reason = guard.steer();
      if (reason) output = outputText({ decision: 'block', reason });
    }
  }
  writeFileSync(file, JSON.stringify(guard.snapshot()));
  return output;
}

function main() {
  const options = parseOptions(process.argv.slice(2));
  const payload = JSON.parse(readFileSync(0, 'utf8') || '{}');
  const output = processEvent(payload, options);
  if (output) process.stdout.write(output);
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    main();
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exitCode = 1;
  }
}
