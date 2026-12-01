/** Harness-agnostic deep-scan policy: which recursive scans and search roots are refused. */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

export const SHELL_TOOLS = new Set(['pwsh', 'bash', 'shell', 'powershell']);
export const PATH_TOOLS = new Set(['glob', 'grep']);

// - a cache repeats inside packages, so it is heavy wherever it appears even though one ignore file names
//   one location; every other name is heavy exactly where its ignore file puts it
export const REPEATING = ['.git', '.venv', 'node_modules', '__pycache__', '.ruff_cache'];
const RECURSIVE = /-rec(?:urse)?\b|--recurse|--recursive|-r\s+\S+\s+\.|\bfind\s+[^\s]+\s+-name|\bdu\s+-a/i;
// - a call that names its root with one of these is bounded by that root, whatever the spelling
const PATH_FLAG = /-path\b|-literalpath\b|--path\b/i;
// - a recursion rooted here walks a heavy tree without spelling its name: `scripts` holds all three
//   run-output trees, so a scan of the whole source tree is already a 60k-file walk; the checkout's own
//   absolute root is added from the workspace the caller passes, so no machine path is spelled here
const RELATIVE_SCAN_ROOTS = ['\\.', 'scripts', 'scripts[\\\\/]tests', 'scripts[\\\\/]benchmarks'];

/** One absolute path as a regex body: either separator, every literal escaped. */
function separatorTolerant(value) {
  return String(value)
    .replace(/\\/g, '/')
    .replace(/\/+$/, '')
    .split('/')
    .filter(Boolean)
    .map((segment) => segment.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    .join('[\\\\/]');
}

/** The pattern for a recursion rooted above the ignored trees, built for one checkout. */
export function aboveHeavy(workspace) {
  const root = separatorTolerant(workspace);
  const scanRoots = root ? [...RELATIVE_SCAN_ROOTS, root, `${root}[\\\\/]scripts`] : RELATIVE_SCAN_ROOTS;
  return new RegExp(`(^|[\\s\\/="'])(${scanRoots.join('|')})(?=[\\s"']|$)`, 'i');
}

export const REFUSAL =
  'Scan of a local ignored tree (data, frameworks, trash, .git, .venv, node_modules, caches or run ' +
  'output) is refused: %s, and a scan there walks hundreds of thousands of files and runs for minutes. ' +
  'Name the one folder you want, or use the depth-bounded locator, python -m scripts.tools.diagnostics.locate_files ' +
  '.gguf. The bounded alternative per question is in .agents/CODE-SEARCH.md, and .agents/README.md ' +
  'indexes every rule document.';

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

/** Every heavy name and tree the workspace's ignore files declare. */
export function heavyLists(workspace) {
  const root = ignoredTrees(workspace);
  const scripts = ignoredTrees(join(workspace, 'scripts'), 'scripts');
  return {
    roots: [...new Set([...root.roots, ...scripts.roots, ...REPEATING])],
    trees: [...new Set([...root.trees, ...scripts.trees])],
  };
}

/** A path made relative to one checkout, so `D:/work/repo/data` and `data` read the same. */
function workspaceRelative(value, workspace) {
  const path = String(value).replace(/\\/g, '/');
  const root = String(workspace ?? '').replace(/\\/g, '/').replace(/\/+$/, '');
  // - Windows paths are case-insensitive, so the prefix test is too; every other host compares as written
  const prefix = root && path.toLowerCase().startsWith(`${root.toLowerCase()}/`) ? root.length : 0;
  return (prefix ? path.slice(prefix) : path).toLowerCase().replace(/^\/+/, '');
}

/** Whether a path names one of the heavyweight trees, by where that name is heavy. */
export function heavyPath(value, workspace, heavy = heavyLists(workspace)) {
  const path = workspaceRelative(value, workspace);
  const parts = path.split('/');
  if (heavy.roots.includes(parts[0])) return true;
  if (parts.some((part) => REPEATING.some((name) => part === name || part.startsWith(`${name}-`)))) return true;
  return heavy.trees.some((tree) => path.includes(tree));
}

/** Drop quoted substrings, so a flag written into a file is not read as a flag on the command line. */
function unquoted(command) {
  return command.replace(/"[^"]*"/g, '""').replace(/'[^']*'/g, "''");
}

/** Whether a path-shaped word in the command names a heavy tree, which is how `-Path data` is read. */
function heavyWord(command, workspace, heavy) {
  for (const raw of command.split(/\s+/)) {
    const token = raw.replace(/^["']|["',;]+$/g, '').replace(/[),]+$/, '');
    if (!token || token.startsWith('-')) continue;
    if (heavyPath(token, workspace, heavy)) return true;
  }
  return false;
}

/** Why a recursive shell command would walk a heavy tree, or '' when it is bounded. */
export function unboundedScan(command, workspace, heavy = heavyLists(workspace)) {
  const text = unquoted(command);
  if (!RECURSIVE.test(text)) return '';
  if (heavyWord(command, workspace, heavy)) return 'it names a local ignored tree';
  if (aboveHeavy(workspace).test(text)) return 'its root contains the ignored trees under scripts';
  // - a recursive flag with no root at all starts at the working directory, which is the workspace root;
  //   the quoted path is read from the raw command, since unquoting drops it before this test
  if (!PATH_FLAG.test(text) && !command.includes('/') && !command.includes('\\')) {
    return 'it names no folder, so it starts at the workspace root';
  }
  return '';
}

/** Why a tool call would scan a heavy tree, or '' when it is ordinary work. */
export function scanRefusal({ tool, input }, workspace, heavy = heavyLists(workspace)) {
  const args = input ?? {};
  if (SHELL_TOOLS.has(tool)) {
    const raw = args.command ?? args.cmd;
    const command = typeof raw === 'string' ? raw : '';
    const why = command ? unboundedScan(command, workspace, heavy) : '';
    return why ? REFUSAL.replace('%s', why) : '';
  }
  if (PATH_TOOLS.has(tool)) {
    const path = typeof args.path === 'string' ? args.path : '';
    // - both search tools match at any depth, so naming a heavy tree is already the recursive form
    return path && heavyPath(path, workspace, heavy) ? REFUSAL.replace('%s', 'it names a local ignored tree') : '';
  }
  return '';
}
