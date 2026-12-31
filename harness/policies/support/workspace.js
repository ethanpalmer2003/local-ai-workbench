/** Harness-agnostic: whether a path sits inside the repository tree the policies protect. */

import { posix } from 'node:path';

import { windowsPath } from '../../windows/path.js';

const WINDOWS_PATH = /^[a-z]:[\\/]|^\\\\/i;

/** The path flavor the spellings use, so Windows drive paths read the same on every host. */
function flavorFor(workspace, path) {
  return WINDOWS_PATH.test(String(workspace)) || WINDOWS_PATH.test(String(path)) ? windowsPath : posix;
}

/** The path under the workspace, or "" when it names the workspace itself or sits outside it. */
export function insideWorkspace(workspace, path) {
  const flavor = flavorFor(workspace, path);
  const absolute = flavor.isAbsolute(path) ? path : flavor.resolve(workspace, path);
  const within = flavor.relative(workspace, absolute);
  return within && !within.startsWith('..') && !flavor.isAbsolute(within) ? within : '';
}

/** Whether a path is the repository's own tree. */
export function inWorkspace(workspace, path) {
  return Boolean(insideWorkspace(workspace, path));
}
