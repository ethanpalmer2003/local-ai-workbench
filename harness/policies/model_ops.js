/** Harness-agnostic policy: model catalog edits and weight moves go through model_admin. */

import { WRITE_TOOLS } from './launcher_scripts.js';
import { commandText } from './shell_command.js';

export const REASON =
  'Manual model edit refused: the catalog, generated ids and weights are owned by model_admin, which ' +
  'rewrites every reference (profiles, server configs, tests, docs), retires matching profiles and moves ' +
  'weights to trash with a record. Editing catalog.json/ids.py by hand or moving .gguf files in a shell ' +
  'leaves stale references the gate then has to hunt. Use `python -m scripts.tools.maintenance.model_admin ' +
  'remove <label> --delete-only --purge --apply` to remove, `replace <old> <new> --apply` to swap, ' +
  '`add ... --apply` to register, and `python -m scripts.tools.maintenance.rename_path --move OLD=NEW --apply --yes` ' +
  'to relocate a file. Inspect first with `model_admin status <label>` or `where <label>`.';

const CATALOG_FILES = new Set([
  'scripts/config/models/catalog.json',
  'scripts/config/models/ids.py',
  'scripts/config/models/model_languages.json',
  'scripts/config/models/model_quality.json',
]);

const WEIGHT_EXT = /\.(gguf|safetensors|bin)$/i;
// - shell verbs that move, copy or delete weights by hand
const WEIGHT_VERB = /\b(?:mv|move(?:-item)?|cp|copy(?:-item)?|rm|del|delete|rename(?:-item)?|remove-item)\b/i;
// - the sanctioned tools already own these verbs, so their invocations pass
const SANCTIONED = /model_admin|rename_path|model_sync|download_model|hf_hub_download|huggingface_hub/;

/** Whether a write target is a catalog file this policy owns. */
function isCatalogWrite(input) {
  const raw = String(input?.file_path ?? input?.path ?? '').replaceAll('\\', '/');
  const normalized = raw.replace(/^\.\//, '');
  return [...CATALOG_FILES].some((file) => normalized.endsWith(file)) || /(^|\/)catalog\.json$/.test(normalized);
}

/** Why a call edits the catalog or moves weights by hand, or '' when it is ordinary work. */
export function modelOpsRefusal({ tool, input }) {
  const args = input ?? {};
  if (WRITE_TOOLS.has(tool) && isCatalogWrite(args)) return REASON;
  const command = commandText({ tool, input });
  if (!command) return '';
  if (SANCTIONED.test(command)) return '';
  const lower = command.toLowerCase();
  if ((lower.includes('catalog.json') || lower.includes('models/ids.py')) && /(?:>|>>|sed|perl|python|set-content|out-file|tee)\b/i.test(command)) {
    return REASON;
  }
  if (WEIGHT_VERB.test(command) && WEIGHT_EXT.test(command)) return REASON;
  return '';
}
