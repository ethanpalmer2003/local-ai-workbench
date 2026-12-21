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

export const DOWNLOAD_REASON =
  'Foreign download refused: model files are fetched only through the repo download tool, which lands them ' +
  'in the owned tree with the token and revision recorded. Use `python -m scripts.download.models.cli_download ' +
  '--repo <owner/repo> --file <path> --local-dir <owned dir> --yes` for one file, `--url <hf url>` to parse a ' +
  'hub link, or the catalog entry points (`scripts.download.models.download_models`, `model_sync`) for registered ' +
  'models. Direct curl, wget, aria2, `hf download`, huggingface-cli or Invoke-WebRequest fetches bypass that ' +
  'placement and leave uncatalogued weights the gate cannot see.';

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
const SANCTIONED = /model_admin|rename_path|model_sync|download_model|cli_download|hf_hub_download|huggingface_hub/;
// - a shell fetcher pulling a model file directly, outside the repo download tool
const FOREIGN_FETCH =
  /\b(?:curl|wget|aria2c|invoke-webrequest|curl\.exe|wget\.exe)\b[^|;&]*\.(?:gguf|safetensors|bin)\b|\b(?:hf\s+download|huggingface-cli\s+download|huggingface-cli\s+upload)\b/i;
// - the same fetchers aimed at a hub resolve or cdn url carrying no weight extension
const FOREIGN_FETCH_URL =
  /\b(?:curl|wget|aria2c|invoke-webrequest)\b[^|;&]*(?:huggingface\.co|hf\.co|cdn-lfs)[^|;&]*/i;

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
  if (FOREIGN_FETCH.test(command) || FOREIGN_FETCH_URL.test(command)) return DOWNLOAD_REASON;
  return '';
}
