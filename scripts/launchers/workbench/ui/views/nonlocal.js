import { api } from '../api.js';
import { badge, card, el, empty, failure, sortCell, table } from '../components.js';

const COLUMNS = ['provider', 'key', 'usage', 'windows', 'status', 'detail'];

function percentText(value) {
  if (value === null || value === undefined) return '-';
  return `${Number.isInteger(value) ? value : Number(value).toFixed(1)}%`;
}

function windowsText(windows) {
  if (!Array.isArray(windows) || !windows.length) return '-';
  return windows.map((item) => `${item.label} ${percentText(item.percent)}`).join(' · ');
}

function statusTone(status) {
  if (status === 'ok') return 'success';
  if (status === 'limited') return 'warning';
  if (status === 'missing key') return 'neutral';
  return 'error';
}

function rowCells(row) {
  const keyName = row.key_env || '-';
  return [
    row.label || row.id || '-',
    sortCell(el('span', { class: 'mono', text: keyName }), keyName),
    sortCell(percentText(row.percent), row.percent),
    windowsText(row.windows),
    badge(row.status || 'unknown', statusTone(row.status)),
    row.detail || '-',
  ];
}

export async function render(container, _id, label) {
  try {
    const payload = await api.nonlocalUsage();
    const rows = Array.isArray(payload.providers) ? payload.providers : [];
    const body = rows.length
      ? table(COLUMNS, rows.map(rowCells), { defaultSort: { column: 0, direction: 'asc' } })
      : empty('No non-local providers');
    container.replaceChildren(card(label || '', body));
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
