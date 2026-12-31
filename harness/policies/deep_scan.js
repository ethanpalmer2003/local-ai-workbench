/** Harness-agnostic deep-scan policy: which recursive scans and search roots are refused. */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { commandText } from './support/shell_command.js';
import { isSearch } from './support/tool_vocabulary.js';

const HEAVY = JSON.parse(readFileSync(new URL('./heavy_trees.json', import.meta.url), 'utf8'));

// - a cache repeats inside packages, so it is heavy wherever it appears
export const REPEATING = HEAVY.repeating;

// - measured heavy trees only: the counts and the report command live in .agents/rules/DEEP-SCAN-GUARD.md
export const SCAN_TREES = HEAVY.scan;

const RECURSIVE =
  /-rec(?:urse)?\b|--recurse|--recursive|--dereference-recursive|-r\s+\S+\s+\.|\bfind\s+[^\s]+\s+-name|\bdu\s+-a/i;

// - a grep-family command is recursive with a short flag cluster containing r or R (-r, -rli, -rn), and findstr with /s
const GREP_RECURSIVE = /\b(?:grep|egrep|fgrep)\b[^|;&]*?\s-[A-Za-z]*[rR][A-Za-z]*\b|\bfindstr\b[^|;&]*\s\/s\b/i;
const GREP_TOOLS = new Set(['grep', 'egrep', 'fgrep', 'findstr']);
const GREP_VALUE_OPTIONS = new Set([
  '-e',
  '-f',
  '-m',
  '-A',
  '-B',
  '-C',
  '-d',
  '-D',
  '--regexp',
  '--file',
  '--max-count',
  '--after-context',
  '--before-context',
  '--context',
  '--include',
  '--exclude',
  '--exclude-dir',
  '--exclude-from',
  '--label',
  '--binary-files',
  '--devices',
  '--directories',
]);
const GREP_PATTERN_OPTIONS = new Set(['-e', '-f', '--regexp', '--file']);
// - a call that names its root with one of these is bounded by that root, whatever the spelling
const PATH_FLAG = /-path\b|-literalpath\b|--path\b/i;

export const REFUSAL =
  'Scan of a local heavy tree is refused: %s, and a scan there walks many files and can run for minutes. %s' +
  'Name the one folder you want, or use the bounded locator, `python -m scripts.review.audit.locate_files` ' +
  '(see `--help`). For tracked text prefer `git grep` or `git ls-files`; to inspect one file inside a heavy tree, ' +
  'read it directly. The measured tree list and bounded alternatives are in .agents/rules/DEEP-SCAN-GUARD.md ' +
  'and .agents/rules/CODE-SEARCH.md, and .agents/README.md indexes every rule document.';

/** The directory patterns one ignore file declares, split into root names and workspace-relative trees. */
export function ignoredTrees(directory, prefix = '') {
  const roots = [];
  const trees = [];
  let text = '';
  try {
    text = readFileSync(join(directory, '.gitignore'), 'utf8');
  } catch {
    return { roots, trees };
  }
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    // - a negation, a comment, a file pattern and a mid-path glob are not a folder this guard names
    if (!line || line.startsWith('#') || line.startsWith('!') || !line.endsWith('/')) continue;
    if (line.slice(0, -1).includes('*') || line.includes('?')) continue;
    const pattern = line.replace(/^\//, '').replace(/\/$/, '');
    if (pattern.includes('/')) {
      trees.push([prefix, pattern].filter(Boolean).join('/'));
    } else if (prefix && !REPEATING.includes(pattern)) {
      // - a folder named inside a subdirectory ignore file belongs to that tree, not to every path
      trees.push(`${prefix}/${pattern}`);
    } else if (!REPEATING.includes(pattern)) {
      roots.push(pattern);
    }
  }
  return { roots, trees };
}

/** Every ignored tree the write policy protects, from the workspace's ignore files. */
export function ignoredLists(workspace) {
  const root = ignoredTrees(workspace);
  const scripts = ignoredTrees(join(workspace, 'scripts'), 'scripts');
  return {
    roots: [...new Set([...root.roots, ...scripts.roots, ...REPEATING])],
    trees: [...new Set([...root.trees, ...scripts.trees])],
  };
}

/** Heavy scan trees and the broader ignored trees the write policy still protects. */
export function heavyLists(workspace) {
  return { scan: SCAN_TREES, ignored: ignoredLists(workspace) };
}

/** A path made relative to one checkout, so `<checkout>/data` and `data` read the same. */
export function workspaceRelative(value, workspace) {
  let path = String(value).replace(/\\/g, '/').replace(/\/+$/, '');
  const root = String(workspace ?? '')
    .replace(/\\/g, '/')
    .replace(/\/+$/, '');
  if (path === '.') return '';
  if (root && path.toLowerCase() === root.toLowerCase()) return '';
  if (root && path.toLowerCase().startsWith(`${root.toLowerCase()}/`)) path = path.slice(root.length);
  return path.replace(/^\.\//, '').replace(/^\/+/, '').toLowerCase();
}

/** Whether a path names one of the heavyweight ignored trees, by where that name is heavy. */
export function heavyPath(value, workspace, ignored = ignoredLists(workspace)) {
  const path = workspaceRelative(value, workspace);
  const parts = path.split('/');
  if ((ignored.roots ?? []).includes(parts[0])) return true;
  if (parts.some((part) => REPEATING.some((name) => part === name || part.startsWith(`${name}-`)))) return true;
  return (ignored.trees ?? []).some((tree) => path.includes(tree));
}

function scanTrees(heavy) {
  if (Array.isArray(heavy.scan)) return heavy.scan;
  return [...(heavy.trees ?? []), ...(heavy.roots ?? [])];
}

/** The reason a path is refused and the matched heavy trees, or null when it is a safe subtree. */
function scanMatch(value, workspace, heavy) {
  const path = workspaceRelative(value, workspace);
  const trees = scanTrees(heavy);
  if (!path) {
    const shown = String(value).replace(/\\/g, '/').replace(/\/+$/, '') || 'the workspace root';
    const reason = `it names ${shown}, which contains the heavy scan trees ${trees.join(', ')}`;
    return { reason, kind: 'above', trees };
  }
  const tree = trees
    .filter((tree) => path === tree || path.startsWith(`${tree}/`))
    .sort((a, b) => b.length - a.length)[0];
  if (tree === path) return { reason: `it names ${path}, a heavy scan tree`, kind: 'inside', trees: [tree] };
  if (tree) return { reason: `it names ${path}, inside the heavy scan tree ${tree}`, kind: 'inside', trees: [tree] };
  const parts = path.split('/');
  const folder = parts.find((part) => REPEATING.some((name) => part === name || part.startsWith(`${name}-`)));
  if (folder) {
    const name = REPEATING.find((name) => folder === name || folder.startsWith(`${name}-`));
    return {
      reason: `it names ${path}, whose folder ${folder} matches the heavy name ${name}`,
      kind: 'folder',
      trees: [],
    };
  }
  const contained = trees.filter((tree) => tree.startsWith(`${path}/`));
  if (contained.length) {
    const label = contained.length === 1 ? 'the heavy scan tree' : 'the heavy scan trees';
    const reason = `it names ${path}, which contains ${label} ${contained.join(', ')}`;
    return { reason, kind: 'above', trees: contained };
  }
  return null;
}

/** Why a path names or contains a heavy scan tree, or '' when it is a safe subtree. */
function scanReason(value, workspace, heavy) {
  return scanMatch(value, workspace, heavy)?.reason ?? '';
}

/** A ripgrep listing of a folder that prunes the matched heavy trees. */
function exclusionSuggestion(token, match) {
  if (match.kind !== 'above' || !match.trees.length) return '';
  const root = /\s/.test(token) ? `"${token}"` : token;
  const globs = match.trees.map((tree) => `-g '!**/${tree}/**'`).join(' ');
  return `To scan it without the heavy folder, run \`rg --files ${root} ${globs}\`.`;
}

/** The refusal sentence for one path: an exclusion example when the path contains heavy trees. */
function refusalText(reason, suggestion) {
  return REFUSAL.replace('%s', reason).replace('%s', suggestion ? `${suggestion} ` : '');
}

/** Drop quoted substrings, so a flag written into a file is not read as a flag on the command line. */
function unquoted(command) {
  return command.replace(/"[^"]*"/g, '""').replace(/'[^']*'/g, "''");
}

/** The root arguments of a grep-family command, after its pattern and option values. */
function grepRoots(tokens, head) {
  const findstr = head === 'findstr';
  const isFlag = (token) => token.startsWith('-') || (findstr && /^\/[a-z]/i.test(token));
  let patternGiven = false;
  const roots = [];
  for (let index = 1; index < tokens.length; index += 1) {
    const token = tokens[index];
    if (isFlag(token)) {
      if (GREP_VALUE_OPTIONS.has(token)) {
        if (GREP_PATTERN_OPTIONS.has(token)) patternGiven = true;
        index += 1;
      } else if (/^-(?:e|f).+/.test(token) || /^--(?:regexp|file)=/.test(token)) {
        patternGiven = true;
      }
      continue;
    }
    roots.push(token);
  }
  // - without -e or -f the first positional is the pattern, not a root
  if (!patternGiven) roots.shift();
  return roots;
}

/** Whether a command names its scan root, including a bare folder name after a PowerShell listing verb. */
function hasNamedRoot(command) {
  const text = unquoted(command);
  const tokens = command
    .trim()
    .split(/\s+/)
    .map((token) => token.replace(/^["']|["']$/g, ''));
  const head = String(tokens[0]).toLowerCase();
  if (GREP_TOOLS.has(head)) return grepRoots(tokens, head).length > 0;
  if (PATH_FLAG.test(text) || /[\\/]/.test(command)) return true;
  if (!['get-childitem', 'gci', 'ls', 'dir', 'select-string'].includes(head)) {
    return false;
  }
  const valueFlags = new Set(['-filter', '-include', '-exclude', '-depth', '-pattern', '-attributes', '-encoding']);
  for (let index = 1; index < tokens.length; index += 1) {
    const token = tokens[index];
    if (token.startsWith('-')) {
      if (valueFlags.has(token.toLowerCase())) index += 1;
      continue;
    }
    if (!token.includes('*') && !token.includes('?')) return true;
  }
  return false;
}

const CHANGE_DIRECTORY = new Set(['cd', 'chdir', 'pushd', 'set-location', 'sl']);

/** Whether the token at index is the directory a preceding cd-family command selects. */
function changeDirectoryTarget(tokens, index) {
  for (let back = index - 1; back >= 0; back -= 1) {
    const word = tokens[back]
      .replace(/^["']|["',;]+$/g, '')
      .replace(/[),]+$/, '')
      .toLowerCase();
    if (!word) return false;
    if (word.startsWith('-')) continue;
    return CHANGE_DIRECTORY.has(word);
  }
  return false;
}

/** The path-shaped word in the command that names a heavy tree or a folder above one, or null. */
function heavyWord(command, workspace, heavy) {
  const tokens = command.split(/\s+/);
  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index].replace(/^["']|["',;]+$/g, '').replace(/[),]+$/, '');
    if (!token || token.startsWith('-')) continue;
    const match = scanMatch(token, workspace, heavy);
    if (!match) continue;
    // - `cd <workspace>` selects the default working directory, not a scan root
    if (workspaceRelative(token, workspace) === '' && changeDirectoryTarget(tokens, index)) continue;
    return { token, match };
  }
  return null;
}

/** The reason and exclusion suggestion for a recursive shell command, or an empty pair when bounded. */
function commandScan(command, workspace, heavy) {
  const text = unquoted(command);
  if (!RECURSIVE.test(text) && !GREP_RECURSIVE.test(text)) return { reason: '', suggestion: '' };
  const named = heavyWord(command, workspace, heavy);
  if (named) {
    return {
      reason: named.match.reason,
      suggestion: exclusionSuggestion(named.token, named.match),
    };
  }
  // - a recursive flag with no root at all starts at the working directory, which is the workspace root
  if (!hasNamedRoot(command)) {
    const trees = scanTrees(heavy);
    const reason =
      'it names no folder, so it starts at the workspace root, ' +
      `which contains the heavy scan trees ${trees.join(', ')}`;
    return {
      reason,
      suggestion: exclusionSuggestion('.', { kind: 'above', trees }),
    };
  }
  return { reason: '', suggestion: '' };
}

/** Why a recursive shell command would walk a heavy tree, or '' when it is bounded. */
export function unboundedScan(command, workspace, heavy = heavyLists(workspace)) {
  return commandScan(command, workspace, heavy).reason;
}

/** Why a tool call would scan a heavy tree, or '' when it is ordinary work. */
export function scanRefusal({ tool, input }, workspace, heavy = heavyLists(workspace)) {
  const command = commandText({ tool, input });
  if (command) {
    const { reason, suggestion } = commandScan(command, workspace, heavy);
    return reason ? refusalText(reason, suggestion) : '';
  }
  if (isSearch(tool)) {
    const args = input ?? {};
    const path = typeof args.path === 'string' ? args.path : '';
    // - both search tools match at any depth, so a heavy tree or its ancestor is already the recursive form
    const why = path ? scanReason(path, workspace, heavy) : '';
    return why ? refusalText(why, '') : '';
  }
  return '';
}
