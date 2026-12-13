/** Harness-agnostic policy: gate sections and full runs stay on the git hooks. */

import { commandText } from './shell_command.js';

// - checks/ holds only gate sections, so any module under that prefix is refused: a new section
//   there needs no edit here. audit/ mixes the gate's own audits with standalone report tools, and
//   registries/ mixes checks with reports, so those check modules name explicitly, as does the one
//   check module at the top level. policies.test.js ties this pattern to the entry_points census,
//   so a check module anywhere else fails there until named
const FULL_RUN = /(?<![\w.-])scripts\.(?:review(?:\.checks\.\w+|\.audit\.(?:inventory_code|package_audit|package_markers|private_scan|yaml_style)|\.output_lines|\.registries\.(?:hardcoded_paths|taxonomies))?|tests\.run|tests\.validate)(?![\w.])/;
const FULL_BATCH = /\b(?:check_repo|test_full)\.bat\b/i;
// - the docs check counting modes exist so a doc edit never needs a gate run to learn its budget
const DOCUMENT_DIAGNOSTIC = /--(?:words|roles|links)\b/;

export const REASON =
  'Review sections and full gate and suite runs are hook-only: commit for the scoped run (the pre-commit ' +
  'hook runs the touched sections) and push for the full run. Run one pytest file while iterating.';

/** Why a shell command starts a hook-only section or full run, or '' when it does not. */
export function fullRunRefusal({ tool, input }) {
  const command = commandText({ tool, input });
  if (!command || DOCUMENT_DIAGNOSTIC.test(command)) return '';
  return FULL_RUN.test(command) || FULL_BATCH.test(command) ? REASON : '';
}
