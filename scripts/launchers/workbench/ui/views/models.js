import { api } from '../api.js';
import { card, clipCell, el, failure, flag, memoryValue, sortCell, table } from '../components.js';

const vram = (mb) => memoryValue(mb === null || mb === undefined ? null : mb * 1024 * 1024);
const contextText = (tokens) => (tokens ? `${Math.round(tokens / 1024)}k` : '');
const MEASUREMENT_COLUMNS = [
  'model',
  'fw',
  'build',
  'version',
  'stage',
  'ctx',
  'proc',
  'load',
  'req',
  'adp',
  'n',
  'when',
  'src',
];
const MODEL_COLUMNS = ['id', 'cat', 'inst', 'size', 'ctx', 'est', 'real'];
const MERGED_MODEL_COLUMNS = [...MODEL_COLUMNS, 'files', 'notes'];
const UNMERGED_MODEL_COLUMNS = [...MODEL_COLUMNS, 'file', 'notes'];

export async function render(container) {
  try {
    const [models, measurements, ui] = await Promise.all([api.models(), api.vramMeasurements(), api.ui()]);
    const merged = models.filter((model) => Array.isArray(model.merged_from));
    const modifiers = models.filter((model) => !Array.isArray(model.merged_from) && model.modifier);
    const unmerged = models.filter((model) => !Array.isArray(model.merged_from) && !model.modifier);
    const status = el('span', {
      class: 'muted',
      text: `${merged.length} merged, ${unmerged.length} unmerged, ${modifiers.length} modifiers`,
    });
    const measurementRow = (row) => [
      sortCell(clipCell(row.model, 'mono'), row.model),
      row.framework || '-',
      row.build || '-',
      sortCell(clipCell(row.framework_version, 'data-short'), row.framework_version || '-'),
      row.stage || '-',
      sortCell(contextText(row.context_tokens), row.context_tokens),
      sortCell(vram(row.process_peak_mb), row.process_peak_mb),
      sortCell(vram(row.load_peak_mb), row.load_peak_mb),
      sortCell(vram(row.request_peak_mb), row.request_peak_mb),
      sortCell(vram(row.adapter_peak_mb), row.adapter_peak_mb),
      row.samples ?? '-',
      clipCell(row.updated, 'data-short'),
      clipCell(row.source, 'data-short'),
    ];
    const measurementTable = (rows, empty) =>
      rows.length
        ? table(MEASUREMENT_COLUMNS, rows, { defaultSort: { column: 0, direction: 'asc' } })
        : el('p', { class: 'muted', text: empty });
    const measurementSections = Array.isArray(ui.measurement_sections) ? ui.measurement_sections : [];
    const baseCells = (model) => [
      sortCell(clipCell(model.id, 'mono'), model.id),
      model.category,
      sortCell(flag(model.installed), model.installed),
      sortCell(memoryValue(model.size_bytes), model.size_bytes),
      sortCell(contextText(model.context_tokens), model.context_tokens),
      sortCell(vram(model.estimated_vram_mb), model.estimated_vram_mb),
      sortCell(vram(model.real_vram_mb), model.real_vram_mb),
    ];
    const mergedRows = merged.map((model) => [
      ...baseCells(model),
      sortCell(
        clipCell(model.merged_from.map((item) => item.split('/').pop()).join(', '), 'mono data-short'),
        model.merged_from.join(', '),
      ),
      clipCell(model.notes, 'data-short'),
    ]);
    const unmergedRows = unmerged.map((model) => [
      ...baseCells(model),
      clipCell(model.filename, 'data-short'),
      clipCell(model.notes, 'data-short'),
    ]);
    const modifierRows = modifiers.map((model) => [
      ...baseCells(model),
      clipCell(model.filename, 'data-short'),
      clipCell(model.notes, 'data-short'),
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
        'Merged models',
        mergedRows.length
          ? table(MERGED_MODEL_COLUMNS, mergedRows, { defaultSort: { column: 0, direction: 'asc' } })
          : el('p', { class: 'muted', text: 'No merged models' }),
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
