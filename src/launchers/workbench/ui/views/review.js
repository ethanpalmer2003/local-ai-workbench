import { api } from '../api.js';
import { card, el, failure, sortCell, stat, table } from '../components.js';

const TYPE_COLUMNS = ['file type', 'files', 'lines', 'classes', 'functions'];
const SECTION_COLUMNS = ['section', 'files', 'lines', 'classes', 'functions'];
const AREA_COLUMNS = ['area', 'files', 'folders', 'markdown files', 'python modules'];

function numberCell(row, key) {
  const value = row[key] ?? 0;
  return sortCell(String(value), value);
}

function areaRows(rows) {
  return rows.map((row) => [
    sortCell(row.area || '-', row.area || ''),
    numberCell(row, 'files'),
    numberCell(row, 'folders'),
    numberCell(row, 'markdown_files'),
    numberCell(row, 'python_modules'),
  ]);
}

function countRows(rows, key) {
  return rows.map((row) => [
    sortCell(row[key] || '-', row[key] || ''),
    ...['files', 'lines', 'classes', 'functions'].map((field) => numberCell(row, field)),
  ]);
}

export async function render(container) {
  try {
    const payload = await api.review();
    const totals = payload.totals || {};
    const types = Array.isArray(payload.by_type) ? payload.by_type : [];
    const sections = Array.isArray(payload.by_section) ? payload.by_section : [];
    const areas = Array.isArray(payload.by_area) ? payload.by_area : [];
    const stats = el(
      'section',
      { class: 'grid' },
      stat('Source files', String(totals.files ?? 0)),
      stat('All files', String(totals.all_files ?? 0)),
      stat('Classes', String(totals.classes ?? 0)),
      stat('Functions', String(totals.functions ?? 0)),
      stat('Lines', String(totals.lines ?? 0)),
    );
    const typeTable = types.length
      ? table(TYPE_COLUMNS, countRows(types, 'type'), { defaultSort: { column: 1, direction: 'desc' } })
      : el('p', { class: 'muted', text: 'No source files' });
    const sectionTable = sections.length
      ? table(SECTION_COLUMNS, countRows(sections, 'section'), { defaultSort: { column: 1, direction: 'desc' } })
      : el('p', { class: 'muted', text: 'No sections' });
    const areaTable = areas.length
      ? table(AREA_COLUMNS, areaRows(areas), { defaultSort: { column: 1, direction: 'desc' } })
      : el('p', { class: 'muted', text: 'No areas' });
    container.replaceChildren(
      stats,
      el(
        'div',
        { class: 'review-columns' },
        card('Review: File types', typeTable),
        card('Review: Sections', sectionTable),
        card('Review: File counts', areaTable),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
