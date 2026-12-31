import { api } from '../api.js';
import { card, clipCell, el, failure, flag, memoryValue, notesCell, sortCell, table } from '../components.js';

const vram = (mb) => memoryValue(mb === null || mb === undefined ? null : mb * 1024 * 1024);
const contextText = (tokens) => (tokens ? `${Math.round(tokens / 1024)}k` : '');
const MEASUREMENT_COLUMNS = [
  'model',
  'framework',
  'build',
  'version',
  'stage',
  'ctx',
  'process_peak',
  'load_peak',
  'request_peak',
  'adapter_peak',
  'samples',
  'updated',
  'source',
];
const MODEL_COLUMNS = ['id', 'category', 'installed', 'datetime', 'size', 'ctx', 'estimated_vram', 'real_vram'];
const LLM_TEST_COLUMNS = [
  'framework',
  'platform',
  'model',
  'build',
  'profile',
  'context',
  'decode',
  'prefill',
  'ttft',
  'prompt',
  'samples',
  'date',
];
const numberText = (value, digits = 1) => (value === null || value === undefined ? '-' : Number(value).toFixed(digits));
const FILE_MODEL_COLUMNS = [...MODEL_COLUMNS, 'files', 'notes'];
const MEDIA_MODEL_COLUMNS = [...MODEL_COLUMNS, 'text_encoder', 'diffusion', 'files', 'notes'];
const UNMERGED_MODEL_COLUMNS = FILE_MODEL_COLUMNS;
const filesText = (model) =>
  Array.isArray(model.components) ? model.components.map((item) => item.split('/').pop()).join(', ') : model.filename;

export async function render(container) {
  try {
    const [models, measurements, ui, llmTests] = await Promise.all([
      api.models(),
      api.vramMeasurements(),
      api.ui(),
      api.llmTestData(),
    ]);
    const media = models.filter((model) => model.media);
    const modifiers = models.filter((model) => !model.media && !Array.isArray(model.components) && model.modifier);
    const unmerged = models.filter((model) => !model.media && !model.modifier);
    const status = el('span', {
      class: 'muted',
      text: `${media.length} image and video, ${unmerged.length} unmerged, ${modifiers.length} modifiers`,
    });
    const measurementRow = (row) => [
      sortCell(clipCell(row.model, 'mono'), row.model),
      row.framework || '-',
      row.build || '-',
      sortCell(clipCell(row.framework_version), row.framework_version || '-'),
      row.stage || '-',
      sortCell(contextText(row.context_tokens), row.context_tokens),
      sortCell(vram(row.process_peak_mb), row.process_peak_mb),
      sortCell(vram(row.load_peak_mb), row.load_peak_mb),
      sortCell(vram(row.request_peak_mb), row.request_peak_mb),
      sortCell(vram(row.adapter_peak_mb), row.adapter_peak_mb),
      row.samples ?? '-',
      row.updated || '-',
      clipCell(row.source),
    ];
    const measurementTable = (rows, empty) =>
      rows.length
        ? table(MEASUREMENT_COLUMNS, rows, { defaultSort: { column: 0, direction: 'asc' } })
        : el('p', { class: 'muted', text: empty });
    const measurementSections = Array.isArray(ui.measurement_sections) ? ui.measurement_sections : [];
    const llmRows = llmTests.map((row) => [
      row.framework || '-',
      row.platform || '-',
      sortCell(clipCell(row.model, 'mono'), row.model),
      row.build || '-',
      row.profile || '-',
      row.context || '-',
      sortCell(numberText(row.decode), row.decode),
      sortCell(numberText(row.prefill), row.prefill),
      sortCell(row.ttft === null || row.ttft === undefined ? '-' : `${Number(row.ttft).toFixed(3)} s`, row.ttft),
      sortCell(row.prompt === null || row.prompt === undefined ? '-' : String(Math.round(row.prompt)), row.prompt),
      row.samples ?? '-',
      row.date || '-',
    ]);
    const baseCells = (model) => [
      sortCell(clipCell(model.id, 'mono'), model.id),
      model.category,
      sortCell(flag(model.installed), model.installed),
      sortCell(model.datetime || '-', model.datetime || ''),
      sortCell(memoryValue(model.size_bytes), model.size_bytes),
      sortCell(contextText(model.context_tokens), model.context_tokens),
      sortCell(vram(model.estimated_vram_mb), model.estimated_vram_mb),
      sortCell(vram(model.real_vram_mb), model.real_vram_mb),
    ];
    const mediaRows = media.map((model) => [
      ...baseCells(model),
      sortCell(vram(model.text_encoder_vram_mb), model.text_encoder_vram_mb),
      sortCell(vram(model.diffusion_vram_mb), model.diffusion_vram_mb),
      sortCell(clipCell(filesText(model), 'mono'), filesText(model)),
      notesCell(model.notes),
    ]);
    const unmergedRows = unmerged.map((model) => [
      ...baseCells(model),
      clipCell(filesText(model), 'mono'),
      notesCell(model.notes),
    ]);
    const modifierRows = modifiers.map((model) => [
      ...baseCells(model),
      clipCell(model.filename),
      notesCell(model.notes),
    ]);
    container.replaceChildren(
      card('Catalog models', el('div', { class: 'toolbar' }, status)),
      ...measurementSections.map((section) =>
        card(
          `Real VRAM usage (${section.label})`,
          measurementTable(
            measurements.filter((row) => row.section === section.id).map(measurementRow),
            'No VRAM records',
          ),
        ),
      ),
      card(
        'LLMs',
        llmRows.length
          ? table(LLM_TEST_COLUMNS, llmRows, { defaultSort: { column: 11, direction: 'desc' } })
          : el('p', { class: 'muted', text: 'No LLM test data' }),
      ),
      card(
        'Image and video models',
        mediaRows.length
          ? table(MEDIA_MODEL_COLUMNS, mediaRows, { defaultSort: { column: 0, direction: 'asc' } })
          : el('p', { class: 'muted', text: 'No image and video models' }),
      ),
      card(
        'Unmerged models',
        unmergedRows.length
          ? table(UNMERGED_MODEL_COLUMNS, unmergedRows, { defaultSort: { column: 0, direction: 'asc' } })
          : el('p', { class: 'muted', text: 'No unmerged models' }),
      ),
      card(
        'Modifiers and helpers',
        modifierRows.length
          ? table(UNMERGED_MODEL_COLUMNS, modifierRows, { defaultSort: { column: 0, direction: 'asc' } })
          : el('p', { class: 'muted', text: 'No modifiers' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
