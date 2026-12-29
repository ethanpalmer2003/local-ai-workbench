import { api } from '../api.js';
import { card, el, failure, sortCell, stat, table } from '../components.js';

const TYPE_COLUMNS = ['file type', 'files', 'lines', 'classes', 'functions'];
const SECTION_COLUMNS = ['section', 'files', 'lines', 'classes', 'functions'];

function numberCell(row, key) {
  const value = row[key] ?? 0;
  return sortCell(String(value), value);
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
    const stats = el(
      'section',
      { class: 'grid' },
      stat('Files', String(totals.files ?? 0)),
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
    container.replaceChildren(stats, card('By file type', typeTable), card('By section', sectionTable));
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
