/** Harness-agnostic deep-scan policy: which recursive scans and search roots are refused. */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { commandText } from './shell_command.js';

export const PATH_TOOLS = new Set(['glob', 'grep']);

// - a cache repeats inside packages, so it is heavy wherever it appears
export const REPEATING = ['.git', '.venv', 'node_modules', '__pycache__', '.ruff_cache'];

// - measured heavy trees only: the counts and the report command live in .agents/DEEP-SCAN-GUARD.md
export const SCAN_TREES = [
  'data/huggingface',
  'data/output',
  'data/videogen',
  'data/voices',
  'data/windows',
  'frameworks/asr/whispercpp',
  'frameworks/audiocpp/additions',
  'frameworks/coding_agent',
  'frameworks/comfyui',
  'frameworks/llm/llamacpp',
  'frameworks/llm/strata',
  'graphify-out/cache',
  'runs/state/cache',
  'runs/state/coding_agent',
  'runs/state/opencode',
  'runs/state/strata',
  'trash',
];

const RECURSIVE = /-rec(?:urse)?\b|--recurse|--recursive|-r\s+\S+\s+\.|\bfind\s+[^\s]+\s+-name|\bdu\s+-a/i;
// - a call that names its root with one of these is bounded by that root, whatever the spelling
const PATH_FLAG = /-path\b|-literalpath\b|--path\b/i;

export const REFUSAL =
  'Scan of a local heavy tree (weights, installs, run state, trash, caches or environments) is refused: ' +
  '%s, and a scan there walks tens of thousands of files and can run for minutes. ' +
  'Name the one folder you want, or use the bounded locator, python -m scripts.review.audit.locate_files ' +
  '.gguf --max-files 2000 (or --depth 4). The bounded alternative per question is in .agents/CODE-SEARCH.md, ' +
  'and .agents/README.md indexes every rule document.';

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
  const root = String(workspace ?? '').replace(/\\/g, '/').replace(/\/+$/, '');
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

/** Why a path names or contains a heavy scan tree, or '' when it is a safe subtree. */
function scanReason(value, workspace, heavy) {
  const path = workspaceRelative(value, workspace);
  if (!path) return 'its root contains the local heavy trees';
  const trees = scanTrees(heavy);
  if (trees.some((tree) => path === tree || path.startsWith(`${tree}/`))) return 'it names a local heavy tree';
  if (path.split('/').some((part) => REPEATING.some((name) => part === name || part.startsWith(`${name}-`)))) {
    return 'it names a local heavy tree';
  }
  if (trees.some((tree) => tree.startsWith(`${path}/`))) return 'its root contains a local heavy tree';
  return '';
}

/** Drop quoted substrings, so a flag written into a file is not read as a flag on the command line. */
function unquoted(command) {
  return command.replace(/"[^"]*"/g, '""').replace(/'[^']*'/g, "''");
}

/** Whether a command names its scan root, including a bare folder name after a PowerShell listing verb. */
function hasNamedRoot(command) {
  const text = unquoted(command);
  if (PATH_FLAG.test(text) || /[\\/]/.test(command)) return true;
  const tokens = command.trim().split(/\s+/).map((token) => token.replace(/^["']|["']$/g, ''));
  if (!['get-childitem', 'gci', 'ls', 'dir', 'select-string'].includes(String(tokens[0]).toLowerCase())) {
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

/** Why a path-shaped word in the command names a heavy tree or a folder above one. */
function heavyWord(command, workspace, heavy) {
  for (const raw of command.split(/\s+/)) {
    const token = raw.replace(/^["']|["',;]+$/g, '').replace(/[),]+$/, '');
    if (!token || token.startsWith('-')) continue;
    const reason = scanReason(token, workspace, heavy);
    if (reason) return reason;
  }
  return '';
}

/** Why a recursive shell command would walk a heavy tree, or '' when it is bounded. */
export function unboundedScan(command, workspace, heavy = heavyLists(workspace)) {
  const text = unquoted(command);
  if (!RECURSIVE.test(text)) return '';
  const named = heavyWord(command, workspace, heavy);
  if (named) return named;
  // - a recursive flag with no root at all starts at the working directory, which is the workspace root
  if (!hasNamedRoot(command)) {
    return 'it names no folder, so it starts at the workspace root';
  }
  return '';
}

/** Why a tool call would scan a heavy tree, or '' when it is ordinary work. */
export function scanRefusal({ tool, input }, workspace, heavy = heavyLists(workspace)) {
  const command = commandText({ tool, input });
  if (command) {
    const why = unboundedScan(command, workspace, heavy);
    return why ? REFUSAL.replace('%s', why) : '';
  }
  if (PATH_TOOLS.has(tool)) {
    const args = input ?? {};
    const path = typeof args.path === 'string' ? args.path : '';
    // - both search tools match at any depth, so a heavy tree or its ancestor is already the recursive form
    const why = path ? scanReason(path, workspace, heavy) : '';
    return why ? REFUSAL.replace('%s', why) : '';
  }
  return '';
}
