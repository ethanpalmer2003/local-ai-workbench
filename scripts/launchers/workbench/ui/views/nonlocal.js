import { api } from '../api.js';
import { badge, card, clipCell, el, empty, failure, sortCell, table } from '../components.js';

const COLUMNS = ['prov', 'key', 'use', 'win', 'state', 'info'];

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
    sortCell(clipCell(row.label || row.id || '-', 'data-short'), row.label || row.id || '-'),
    sortCell(clipCell(keyName, 'mono data-short'), keyName),
    sortCell(percentText(row.percent), row.percent),
    clipCell(windowsText(row.windows), 'data-short'),
    badge(row.status || 'unknown', statusTone(row.status)),
    clipCell(row.detail || '-', 'data-short'),
  ];
}

export async function render(container, _id, label) {
  try {
    const payload = await api.subUsage();
    const rows = Array.isArray(payload.providers) ? payload.providers : [];
    const body = rows.length
      ? table(COLUMNS, rows.map(rowCells), { defaultSort: { column: 0, direction: 'asc' } })
      : empty('No non-local providers');
    container.replaceChildren(card(label || '', body));
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
