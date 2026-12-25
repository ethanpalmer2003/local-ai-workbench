/** Harness-agnostic: command extraction shared by every shell policy. */

import { isShell } from './tool_vocabulary.js';

/** The command a shell call carries, or '' when the call is not a shell call or carries none. */
export function commandText({ tool, input }) {
  if (!isShell(tool)) return '';
  const raw = input?.command ?? input?.cmd;
  return typeof raw === 'string' ? raw : '';
}
