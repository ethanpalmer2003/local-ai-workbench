/** Harness-agnostic policy: never write into ignored local trees that hold third-party code. */

import { heavyLists, heavyPath, workspaceRelative } from './deep_scan.js';
import { withMatch } from './support/refusal_detail.js';
import { isWrite } from './support/tool_vocabulary.js';

// - owned local scratch and private data overlay are the only ignored paths an agent edits directly;
//   installed engines, packages, caches, datasets and weights stay read-only to the write tools
const ALLOWED = [['runs'], ['data', 'local_overlay']].map((parts) => parts.join('/') + '/');

export const REASON =
  'Ignored third-party tree write refused: edit tracked repository sources or add an explicit patch in the ' +
  'tracked tree instead of changing installed frameworks, dependencies, caches or data. Local scratch lives ' +
  'under the repository temp folder.';

/** Whether one workspace-relative path is an owned local scratch or overlay path. */
function allowedRelative(relative) {
  return ALLOWED.some((prefix) => relative === prefix.slice(0, -1) || relative.startsWith(prefix));
}

/**
 * Why a write or edit tool call targets ignored third-party code, or '' when it is ordinary work.
 * @param {{tool: string, input?: Record<string, unknown>}} call
 * @param {string} workspace
 * @param {any} [heavy]
 */
export function thirdPartyWriteRefusal({ tool, input }, workspace, heavy = heavyLists(workspace)) {
  if (!isWrite(tool)) return '';
  const args = input ?? {};
  const path = String(args.file_path ?? args.path ?? '');
  const ignored = heavy.ignored ?? heavy;
  if (!path || !heavyPath(path, workspace, ignored)) return '';
  if (allowedRelative(workspaceRelative(path, workspace))) return '';
  return withMatch(REASON, path);
}
