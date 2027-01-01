/** Minimal ambient declarations for the Node built-ins and Pi API the harness uses. */

declare module 'node:assert/strict';
declare module 'node:child_process';
declare module 'node:crypto';
declare module 'node:fs';
declare module 'node:os';
declare module 'node:path';
declare module 'node:readline';
declare module 'node:test';
declare module 'node:url';
declare module '@earendil-works/pi-coding-agent' {
  export interface PiTool {
    name: string;
  }
  export interface ExtensionEvent {
    text?: string;
    messages: unknown[];
    toolName: string;
    input: Record<string, unknown>;
    content?: unknown;
    isError?: boolean;
  }
  export interface ExtensionContext {
    cwd: string;
    hasUI: boolean;
    sessionManager: { getSessionId(): string | undefined };
    ui: {
      select(prompt: string, choices: string[]): Promise<string | undefined>;
      notify(message: string, level?: string): void;
    };
  }
  export interface ExtensionAPI {
    on(event: string, handler: (event: ExtensionEvent, ctx: ExtensionContext) => unknown | Promise<unknown>): void;
    getAllTools(): PiTool[];
  }
}

interface NodeProcessShim {
  argv: string[];
  env: Record<string, string | undefined>;
  exitCode: number | undefined;
  stdout: { write(text: string): boolean | void };
  stderr: { write(text: string): boolean | void };
  stdin: unknown;
  cwd(): string;
  execPath: string;
}

declare const process: NodeProcessShim;
declare const Buffer: {
  from(data: string, encoding?: string): Uint8Array;
};
