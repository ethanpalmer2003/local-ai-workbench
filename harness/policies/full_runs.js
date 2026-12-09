/** Harness-agnostic policy: gate sections and full runs stay on the git hooks. */

const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell', 'shell_command']);
// - checks/ and audit/ hold only gate sections, so any module under either prefix is refused:
//   a new section there needs no edit here. lists/ mixes checks with reports and one check module
//   sits at the top level, so those two checks name explicitly. policies.test.js ties this
//   pattern to the entry_points census, so a check module anywhere else fails there until named
const FULL_RUN = /(?<![\w.-])scripts\.(?:review(?:\.(?:checks|audit)\.\w+|\.output_lines|\.lists\.(?:hardcoded_paths|taxonomies))?|tests\.run|tests\.validate)(?![\w.])/;
const FULL_BATCH = /\b(?:check_repo|test_full)\.bat\b/i;
// - the docs check counting modes exist so a doc edit never needs a gate run to learn its budget
const DOCUMENT_DIAGNOSTIC = /--(?:words|roles|links)\b/;

export const REASON =
  'Review sections and full gate and suite runs are hook-only: commit for the scoped run (the pre-commit ' +
  'hook runs the touched sections) and push for the full run. Run one pytest file while iterating.';

/** Why a shell command starts a hook-only section or full run, or '' when it does not. */
export function fullRunRefusal({ tool, input }) {
  if (!SHELL_TOOLS.has(tool)) return '';
  const command = String(input?.command ?? input?.cmd ?? '');
  if (DOCUMENT_DIAGNOSTIC.test(command)) return '';
  return FULL_RUN.test(command) || FULL_BATCH.test(command) ? REASON : '';
}
