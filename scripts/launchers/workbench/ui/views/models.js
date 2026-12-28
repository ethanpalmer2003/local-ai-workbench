import { api } from '../api.js';
import { bytes, card, el, failure, flag, sortCell, table } from '../components.js';

const vram = (mb) => bytes(mb === null || mb === undefined ? null : mb * 1024 * 1024);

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
    const search = el('input', { type: 'search', placeholder: 'Filter models, categories, files or notes' });
    const measurementColumns = [
      'model',
      'framework',
      'build',
      'version',
      'stage',
      'process_peak_mb',
      'load_peak_mb',
      'request_peak_mb',
      'adapter_peak_mb',
      'samples',
      'updated',
      'source',
    ];
    const measurementRow = (row) => [
      sortCell(el('span', { class: 'mono', text: row.model }), row.model),
      row.framework || '-',
      row.build || '-',
      row.framework_version || '-',
      row.stage || '-',
      sortCell(vram(row.process_peak_mb), row.process_peak_mb),
      sortCell(vram(row.load_peak_mb), row.load_peak_mb),
      sortCell(vram(row.request_peak_mb), row.request_peak_mb),
      sortCell(vram(row.adapter_peak_mb), row.adapter_peak_mb),
      row.samples ?? '-',
      row.updated || '-',
      row.source || '-',
    ];
    const measurementTable = (rows, empty) =>
      rows.length
        ? table(measurementColumns, rows, { defaultSort: { column: 0, direction: 'asc' } })
        : el('p', { class: 'muted', text: empty });
    const measurementSections = Array.isArray(ui.measurement_sections) ? ui.measurement_sections : [];
    const mergedResults = el('div');
    const unmergedResults = el('div');
    const modifierResults = el('div');
    /** @type {{ column: number | null, direction: 'asc' | 'desc' }} */
    const mergedSort = { column: null, direction: 'asc' };
    /** @type {{ column: number | null, direction: 'asc' | 'desc' }} */
    const unmergedSort = { column: null, direction: 'asc' };
    /** @type {{ column: number | null, direction: 'asc' | 'desc' }} */
    const modifierSort = { column: null, direction: 'asc' };
    const baseCells = (model) => [
      sortCell(el('span', { class: 'mono', text: model.id }), model.id),
      model.category,
      sortCell(flag(model.installed), model.installed),
      sortCell(bytes(model.size_bytes), model.size_bytes),
      sortCell(vram(model.estimated_vram_mb), model.estimated_vram_mb),
      sortCell(vram(model.real_vram_mb), model.real_vram_mb),
    ];
    const matches = (model, query) =>
      [model.id, model.category, model.filename, ...(model.merged_from || []), model.notes]
        .join(' ')
        .toLowerCase()
        .includes(query);
    const draw = () => {
      const query = search.value.trim().toLowerCase();
      const mergedRows = merged
        .filter((model) => matches(model, query))
        .map((model) => [
          ...baseCells(model),
          sortCell(
            el('span', { class: 'mono', text: model.merged_from.map((item) => item.split('/').pop()).join(', ') }),
            model.merged_from.join(', '),
          ),
          model.notes || '-',
        ]);
      const unmergedRows = unmerged
        .filter((model) => matches(model, query))
        .map((model) => [...baseCells(model), model.filename || '-', model.notes || '-']);
      const modifierRows = modifiers
        .filter((model) => matches(model, query))
        .map((model) => [...baseCells(model), model.filename || '-', model.notes || '-']);
      mergedResults.replaceChildren(
        mergedRows.length
          ? table(
              ['id', 'category', 'installed', 'size_bytes', 'estimated_vram_mb', 'real_vram_mb', 'files', 'notes'],
              mergedRows,
              { sort: mergedSort, defaultSort: { column: 0, direction: 'asc' } },
            )
          : el('p', { class: 'muted', text: 'No matching merged models' }),
      );
      unmergedResults.replaceChildren(
        unmergedRows.length
          ? table(
              ['id', 'category', 'installed', 'size_bytes', 'estimated_vram_mb', 'real_vram_mb', 'filename', 'notes'],
              unmergedRows,
              { sort: unmergedSort, defaultSort: { column: 0, direction: 'asc' } },
            )
          : el('p', { class: 'muted', text: 'No matching unmerged models' }),
      );
      modifierResults.replaceChildren(
        modifierRows.length
          ? table(
              ['id', 'category', 'installed', 'size_bytes', 'estimated_vram_mb', 'real_vram_mb', 'filename', 'notes'],
              modifierRows,
              { sort: modifierSort, defaultSort: { column: 0, direction: 'asc' } },
            )
          : el('p', { class: 'muted', text: 'No matching modifiers' }),
      );
    };
    search.addEventListener('input', draw);
    container.replaceChildren(
      card('Catalog models', el('div', { class: 'toolbar' }, search, status)),
      ...measurementSections.map((section) =>
        card(
          `Real VRAM usage (${section.label})`,
          measurementTable(
            measurements.filter((row) => row.section === section.id).map(measurementRow),
            'No VRAM records',
          ),
        ),
      ),
      card('Merged models', mergedResults),
      card('Unmerged models', unmergedResults),
      card('Modifiers and helpers', modifierResults),
    );
    draw();
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
