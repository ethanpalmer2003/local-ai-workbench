/** Harness-agnostic policy: model catalog edits and weight moves go through model_admin. */

import { commandText } from './support/shell_command.js';
import { withMatch } from './support/refusal_detail.js';
import { isWrite } from './support/tool_vocabulary.js';

export const REASON =
  'Manual model edit refused: the catalog, generated ids and weights are owned by model_admin, which ' +
  'rewrites every reference, retires matching profiles and moves weights to trash with a record. Editing ' +
  'catalog.json/ids.py by hand or moving .gguf files in a shell leaves stale references the gate then has to ' +
  'hunt. Run `python -m src.tools.maintenance.model_admin --help` for the current commands, and ' +
  '`python -m src.tools.maintenance.rename_path --help` to relocate a file. Inspect first and use the ' +
  'preview before applying.';

export const DOWNLOAD_REASON =
  'Foreign download refused: model files are fetched only through the repo download tool, which lands them ' +
  'in the owned tree with the token and revision recorded. Run ' +
  '`python -m src.download.models.cli_download --help` for one file, or use the catalog entry points ' +
  '(`src.download.models.download_models`, `src.download.models.model_sync`) for registered models. ' +
  'Direct curl, wget, aria2, `hf download`, huggingface-cli or Invoke-WebRequest fetches bypass that placement ' +
  'and leave uncatalogued weights the gate cannot see.';

const CATALOG_FILES = new Set([
  'src/config/models/catalog.json',
  'src/config/models/ids.py',
  'src/config/models/model_languages.json',
  'src/config/models/model_quality.json',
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
const FOREIGN_FETCH_URL = /\b(?:curl|wget|aria2c|invoke-webrequest)\b[^|;&]*(?:huggingface\.co|hf\.co|cdn-lfs)[^|;&]*/i;

/** Whether a write target is a catalog file this policy owns. */
function isCatalogWrite(input) {
  const raw = String(input?.file_path ?? input?.path ?? '').replaceAll('\\', '/');
  const normalized = raw.replace(/^\.\//, '');
  return [...CATALOG_FILES].some((file) => normalized.endsWith(file)) || /(^|\/)catalog\.json$/.test(normalized);
}

/** Why a call edits the catalog or moves weights by hand, or '' when it is ordinary work. */
export function modelOpsRefusal({ tool, input }) {
  const args = input ?? {};
  if (isWrite(tool) && isCatalogWrite(args)) return withMatch(REASON, String(args.file_path ?? args.path ?? tool));
  const command = commandText({ tool, input });
  if (!command) return '';
  if (SANCTIONED.test(command)) return '';
  const lower = command.toLowerCase();
  if (
    (lower.includes('catalog.json') || lower.includes('models/ids.py')) &&
    /(?:>|>>|sed|perl|python|set-content|out-file|tee)\b/i.test(command)
  ) {
    return withMatch(REASON, command);
  }
  if (WEIGHT_VERB.test(command) && WEIGHT_EXT.test(command)) return withMatch(REASON, command);
  const fetch = FOREIGN_FETCH.exec(command) ?? FOREIGN_FETCH_URL.exec(command);
  if (fetch) return withMatch(DOWNLOAD_REASON, fetch[0]);
  return '';
}
