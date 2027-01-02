import { api } from '../api.js';
import {
  card,
  clipCell,
  dateText,
  el,
  failure,
  flag,
  memoryValue,
  notesCell,
  pathLink,
  sortCell,
  table,
} from '../components.js';

const vram = (mb) => memoryValue(mb === null || mb === undefined ? null : mb * 1024 * 1024);
const contextText = (tokens) => (tokens ? `${Math.round(tokens / 1024)}k` : '');
const MEASUREMENT_COLUMNS = [
  'model',
  'framework',
  'platform',
  'build',
  'version',
  'stage',
  'ctx',
  'process_peak',
  'load_peak',
  'request_peak',
  'adapter_peak',
  'samples',
  'date',
  'path',
];
const MODEL_COLUMNS = ['id', 'category', 'installed', 'date', 'size', 'ctx', 'estimated_vram', 'real_vram'];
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
const filesText = (model) =>
  Array.isArray(model.files) && model.files.length ? model.files.join(', ') : model.filename || '';
const filesCell = (model) => {
  const files = Array.isArray(model.files) && model.files.length ? model.files : model.filename ? [model.filename] : [];
  if (!files.length) return el('span', { class: 'muted', text: '-' });
  return sortCell(
    el(
      'span',
      { class: 'path-links' },
      ...files.flatMap((file, index) => (index ? [' ', pathLink(file)] : [pathLink(file)])),
    ),
    filesText(model),
  );
};

export async function render(container) {
  try {
    const [models, measurements, ui, llmTests] = await Promise.all([
      api.models(),
      api.vramMeasurements(),
      api.ui(),
      api.llmTestData(),
    ]);
    const groups = Array.isArray(ui.model_groups) ? ui.model_groups : [];
    const measurementRow = (row) => [
      sortCell(clipCell(row.model, 'mono'), row.model),
      row.framework || '-',
      row.platform || '-',
      row.build || '-',
      sortCell(clipCell(row.framework_version), row.framework_version || '-'),
      row.stage || '-',
      sortCell(contextText(row.context_tokens), row.context_tokens),
      sortCell(vram(row.process_peak_mb), row.process_peak_mb),
      sortCell(vram(row.load_peak_mb), row.load_peak_mb),
      sortCell(vram(row.request_peak_mb), row.request_peak_mb),
      sortCell(vram(row.adapter_peak_mb), row.adapter_peak_mb),
      row.samples ?? '-',
      sortCell(dateText(row.updated), row.updated || ''),
      sortCell(pathLink(row.source), row.source || ''),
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
      sortCell(dateText(row.date), row.date || ''),
    ]);
    const baseCells = (model) => [
      sortCell(clipCell(model.id, 'mono'), model.id),
      model.category,
      sortCell(flag(model.installed), model.installed),
      sortCell(dateText(model.datetime), model.datetime || ''),
      sortCell(memoryValue(model.size_bytes), model.size_bytes),
      sortCell(contextText(model.context_tokens), model.context_tokens),
      sortCell(vram(model.estimated_vram_mb), model.estimated_vram_mb),
      sortCell(vram(model.real_vram_mb), model.real_vram_mb),
    ];
    const mediaRow = (model) => [
      ...baseCells(model),
      sortCell(vram(model.text_encoder_vram_mb), model.text_encoder_vram_mb),
      sortCell(vram(model.diffusion_vram_mb), model.diffusion_vram_mb),
      filesCell(model),
      notesCell(model.notes),
    ];
    const fileRow = (model) => [...baseCells(model), filesCell(model), notesCell(model.notes)];
    const modelSections = groups.map((group) => {
      const rows = models.filter((model) => model.group === group.id);
      const columns = group.media_columns ? MEDIA_MODEL_COLUMNS : FILE_MODEL_COLUMNS;
      const cells = rows.map(group.media_columns ? mediaRow : fileRow);
      return card(
        `${group.title} (${cells.length})`,
        cells.length
          ? table(columns, cells, { defaultSort: { column: 0, direction: 'asc' } })
          : el('p', { class: 'muted', text: `No ${String(group.title).toLowerCase()}` }),
      );
    });
    container.replaceChildren(
      ...measurementSections.map((section) => {
        const rows = measurements.filter((row) => row.section === section.id);
        return card(
          `Real VRAM usage (${section.label}) (${rows.length})`,
          measurementTable(rows.map(measurementRow), 'No VRAM records'),
        );
      }),
      card(
        `LLMs (${llmRows.length})`,
        llmRows.length
          ? table(LLM_TEST_COLUMNS, llmRows, { defaultSort: { column: 11, direction: 'desc' } })
          : el('p', { class: 'muted', text: 'No LLM test data' }),
      ),
      ...modelSections,
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
