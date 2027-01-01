/** Harness-agnostic policy: full gate and suite runs stay on the git hooks; one check module may run by itself. */

import { readFileSync } from 'node:fs';
import { isAbsolute, resolve } from 'node:path';

import { commandText } from './support/shell_command.js';
import { withMatch } from './support/refusal_detail.js';
import { isWrite } from './support/tool_vocabulary.js';

// - one check module may run by itself; the whole gate and suite stay on the hooks
const FULL_RUN = /(?<![\w.-])src\.(?:review|tests\.run|tests\.validate)(?![\w.])/;
const FULL_BATCH = /\b(?:check_repo|test_full)\.bat\b/i;
// - types are long and hook-owned: commit covers the scoped gate, push runs basedpyright
const TYPE_RUN =
  /(?:^|[;&|(]\s*)(?:uv run(?:\s+--no-sync)?\s+)?(?:(?:\S*[\\/])?basedpyright(?:\.exe)?\b|python[0-9.]*\s+-m\s+basedpyright\b)/i;
// - the same modules named as imports: a temp script importing one bypasses its own entry point,
//   so scratch writes and runs are content-checked too
const CHECK_IMPORT =
  /src\.review\.(?:checks\.|tools\.(?:commit_privacy|one_way|test_coupling)|commit_privacy|output_lines|audit\.(?:docstrings|duplicate_tests|general_specific_audit|import_floors|inventory_code|cohesion_audit|mirror_audit|option_sprawl|package_audit|package_markers|private_scan|specific_regressions|uncited_numbers|visibility_audit)|\.audit\.windows\.yaml_style|registries\.(?:hardcoded_paths|jscpd_report|taxonomies))|src\.review(?:\.tools)?\s+import\s+(?:checks|commit_privacy|output_lines|one_way|test_coupling)|src\.review\.audit\s+import\s+(?:docstrings|duplicate_tests|general_specific_audit|import_floors|inventory_code|cohesion_audit|mirror_audit|option_sprawl|package_audit|package_markers|private_scan|specific_regressions|uncited_numbers|visibility_audit)|src\.review\.audit\.windows\s+import\s+(?:yaml_style)|src\.review\.registries\s+import\s+(?:hardcoded_paths|jscpd_report|taxonomies)/;
const TEMP_RUN =
  /(?:^|[\s;&|])(?:uv run )?python[0-9.]*\s+(?:"([^"]*runs[\\/]temp[\\/]scratch[^"]*)"|'([^']*runs[\\/]temp[\\/]scratch[^']*)'|(\S*runs[\\/]temp[\\/]scratch\S*))/gi;
// - the docs check counting modes exist so a doc edit never needs a gate run to learn its budget
const DOCUMENT_DIAGNOSTIC = /--(?:words|roles|links)\b/;
// - options that take the next token as their value rather than naming a target
const VALUE_OPTIONS = new Set([
  '-k',
  '-p',
  '-o',
  '-c',
  '--timeout',
  '--junitxml',
  '--rootdir',
  '--confcutdir',
  '--deselect',
  '--ignore',
  '--basetemp',
]);
// - a shell redirection carries no target: `2>&1`, `>/dev/null`, `>>log` and `2> err.txt`
const REDIRECT = /^(?:&|\d*)?[<>]|\d*>&\d/;
const REDIRECT_OPERATOR = /[<>]$/;

export const REASON =
  'Full gate and suite runs are hook-only: commit for the scoped run (the pre-commit ' +
  'hook runs the touched sections), and push for the scoped range plus the periodic full run when the ' +
  'schedule in src/tools/push_schedule.py says it is due. Run one check module or one pytest file ' +
  'while iterating. Broad pytest (a directory, several files, or no target) is refused the same way.';

export const TYPE_REASON =
  'Basedpyright is hook-run: do not invoke it by hand. Commit for the scoped gate and push for the ' +
  'type check over the changed modules.';

/** Targets of one pytest invocation in a command segment, or null when the segment runs no pytest. */
function pytestTargets(segment) {
  const tokens = segment
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .map((token) => token.replace(/^["']|["']$/g, ''));
  const isPytest = (token) =>
    token === 'pytest' || token.endsWith('/pytest') || token.endsWith('\\pytest.exe') || token.endsWith('pytest.exe');
  // - command position only: a bare word `pytest` inside a commit message or echo is prose, not a run
  const at = tokens.findIndex(
    (token, i) => isPytest(token) && (i === 0 || tokens[i - 1] === '-m' || /[/\\]/.test(token)),
  );
  if (at < 0) return null;
  const targets = [];
  let onlyMeta = true;
  for (let i = at + 1; i < tokens.length; i++) {
    const token = tokens[i];
    if (REDIRECT.test(token)) {
      if (REDIRECT_OPERATOR.test(token)) i += 1;
      continue;
    }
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

/** Why a tool call starts a hook-only section or full run, or '' when it does not. */
export function fullRunRefusal({ tool, input }, workspace = '', readFile = (file) => readFileSync(file, 'utf8')) {
  const args = input ?? {};
  if (isWrite(tool)) {
    const path = String(args.file_path ?? args.path ?? '').replaceAll('\\', '/');
    const segments = path.split('/');
    const inTemp = segments.some(
      (part, i) => part === 'runs' && segments[i + 1] === 'temp' && segments[i + 2] === 'scratch',
    );
    const content = String(args.content ?? args.new_string ?? '');
    return inTemp && CHECK_IMPORT.test(content) ? withMatch(REASON, `temp script ${path}`) : '';
  }
  const command = commandText({ tool, input });
  if (!command || DOCUMENT_DIAGNOSTIC.test(command)) return '';
  for (const match of command.matchAll(TEMP_RUN)) {
    const target = match[1] ?? match[2] ?? match[3] ?? '';
    if (!target) continue;
    try {
      const absolute = isAbsolute(target) ? target : resolve(workspace, target);
      if (CHECK_IMPORT.test(readFile(absolute))) return withMatch(REASON, `temp script ${target}`);
    } catch {
      // - an unreadable target is not this guard's business
      continue;
    }
  }
  if (FULL_RUN.test(command) || FULL_BATCH.test(command)) return withMatch(REASON, command);
  if (TYPE_RUN.test(command)) return withMatch(TYPE_REASON, command);
  if (/(?:-m\s+unittest|^\s*unittest)\b[^;|&]*\bdiscover\b/.test(command)) return withMatch(REASON, command);
  for (const segment of command.split(/&&|;|\|\||\|/)) {
    const targets = pytestTargets(segment);
    if (targets === null) continue;
    const single = targets.length === 1 && (targets[0].includes('::') || targets[0].endsWith('.py'));
    if (!single) return withMatch(REASON, segment.trim());
  }
  return '';
}
