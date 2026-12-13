/** Harness-agnostic policy: gate sections and full runs stay on the git hooks. */

import { commandText } from './shell_command.js';

// - checks/ holds only gate sections, so any module under that prefix is refused: a new section
//   there needs no edit here. audit/ mixes the gate's own audits with standalone report tools, and
//   registries/ mixes checks with reports, so those check modules name explicitly, as does the one
//   check module at the top level. policies.test.js ties this pattern to the entry_points census,
//   so a check module anywhere else fails there until named
const FULL_RUN = /(?<![\w.-])scripts\.(?:review(?:\.checks\.\w+|\.audit\.(?:inventory_code|package_audit|package_markers|private_scan|yaml_style)|\.(?:output_lines|commit_privacy)|\.registries\.(?:hardcoded_paths|taxonomies))?|tests\.run|tests\.validate)(?![\w.])/;
const FULL_BATCH = /\b(?:check_repo|test_full)\.bat\b/i;
// - the docs check counting modes exist so a doc edit never needs a gate run to learn its budget
const DOCUMENT_DIAGNOSTIC = /--(?:words|roles|links)\b/;
// - options that take the next token as their value rather than naming a target
const VALUE_OPTIONS = new Set(['-k', '-p', '-o', '-c', '--timeout', '--junitxml', '--rootdir', '--confcutdir', '--deselect', '--ignore', '--basetemp']);

export const REASON =
  'Review sections and full gate and suite runs are hook-only: commit for the scoped run (the pre-commit ' +
  'hook runs the touched sections) and push for the full run. Run one pytest file while iterating. ' +
  'Broad pytest (a directory, several files, or no target) is refused the same way.';

/** Targets of one pytest invocation in a command segment, or null when the segment runs no pytest. */
function pytestTargets(segment) {
  const tokens = segment.trim().split(/\s+/).filter(Boolean).map((token) => token.replace(/^["']|["']$/g, ''));
  const isPytest = (token) => token === 'pytest' || token.endsWith('/pytest') || token.endsWith('\\pytest.exe') || token.endsWith('pytest.exe');
  // - command position only: a bare word `pytest` inside a commit message or echo is prose, not a run
  const at = tokens.findIndex((token, i) => isPytest(token) && (i === 0 || tokens[i - 1] === '-m' || /[/\\]/.test(token)));
  if (at < 0) return null;
  const targets = [];
  let onlyMeta = true;
  for (let i = at + 1; i < tokens.length; i++) {
    const token = tokens[i];
    if (VALUE_OPTIONS.has(token)) {
      i += 1;
      continue;
    }
    if (token.startsWith('-')) {
      if (!['--version', '--help', '-h'].includes(token)) onlyMeta = false;
      continue;
    }
    targets.push(token);
  }
  return onlyMeta && targets.length === 0 ? null : targets;
}

/** Why a shell command starts a hook-only section or full run, or '' when it does not. */
export function fullRunRefusal({ tool, input }) {
  const command = commandText({ tool, input });
  if (!command || DOCUMENT_DIAGNOSTIC.test(command)) return '';
  if (FULL_RUN.test(command) || FULL_BATCH.test(command)) return REASON;
  if (/(?:-m\s+unittest|^\s*unittest)\b[^;|&]*\bdiscover\b/.test(command)) return REASON;
  for (const segment of command.split(/&&|;|\|\||\|/)) {
    const targets = pytestTargets(segment);
    if (targets === null) continue;
    const single = targets.length === 1 && (targets[0].includes('::') || targets[0].endsWith('.py'));
    if (!single) return REASON;
  }
  return '';
}
