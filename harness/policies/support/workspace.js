/** Harness-agnostic: whether a path sits inside the repository tree the policies protect. */

import { isAbsolute, relative, resolve } from 'node:path';

/** Whether a path is the repository's own tree. */
export function inWorkspace(workspace, path) {
  const absolute = isAbsolute(path) ? path : resolve(workspace, path);
  const within = relative(workspace, absolute);
  return Boolean(within) && !within.startsWith('..') && !isAbsolute(within);
}
