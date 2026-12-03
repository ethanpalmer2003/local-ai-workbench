/** Harness-agnostic policy: full gate, suite and validation runs stay on the git hooks. */

const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell', 'shell_command']);
// - exact modules only: a single check such as scripts.review.checks.layout stays allowed
const FULL_RUN = /(?<![\w.-])scripts\.(?:review|tests\.run|tests\.validate)(?![\w.])/;
const FULL_BATCH = /\b(?:check_repo|test_full)\.bat\b/i;

export const REASON =
  'Full gate and suite runs are hook-only: commit for the scoped run and push for the full run. ' +
  'Run one review section or one pytest file while iterating.';

/** Why a shell command starts a hook-only full run, or '' when it does not. */
export function fullRunRefusal({ tool, input }) {
  if (!SHELL_TOOLS.has(tool)) return '';
  const command = String(input?.command ?? input?.cmd ?? '');
  return FULL_RUN.test(command) || FULL_BATCH.test(command) ? REASON : '';
}
