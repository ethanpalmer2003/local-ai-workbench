import { api } from '../api.js';
import { badge, bytes, card, el, empty, failure, sortCell, stat, table } from '../components.js';

const COLUMNS = ['Process', 'Scope', 'Role', 'PID', 'VRAM', 'RAM'];

function summary(payload) {
  const ram = payload.ram || {};
  const vram = payload.vram || {};
  const vramText =
    vram.total_mb === null || vram.total_mb === undefined
      ? 'Unavailable'
      : `${bytes(vram.used_mb * 1024 * 1024)} / ${bytes(vram.total_mb * 1024 * 1024)}`;
  const vramNote = vram.available_mb == null ? '' : `${bytes(vram.available_mb * 1024 * 1024)} free`;
  const ramText = ram.total_bytes == null ? 'Unavailable' : `${bytes(ram.used_bytes)} / ${bytes(ram.total_bytes)}`;
  const ramNote = ram.available_bytes == null ? '' : `${bytes(ram.available_bytes)} free`;
  return el('div', { class: 'memory-summary' }, stat('VRAM', vramText, vramNote), stat('RAM', ramText, ramNote));
}

function rowCells(row) {
  const vram = row.vram_mb == null ? '-' : bytes(row.vram_mb * 1024 * 1024);
  return [
    sortCell(el('span', { class: 'mono', text: String(row.name || '-') }), String(row.name || '')),
    badge(String(row.scope || 'Other'), row.scope === 'Workbench' ? 'success' : 'neutral'),
    sortCell(String(row.role || '-'), String(row.role || '')),
    sortCell(String(row.pid ?? '-'), Number(row.pid || 0)),
    sortCell(vram, row.vram_mb),
    sortCell(bytes(row.ram_bytes), Number(row.ram_bytes || 0)),
  ];
}

export async function render(container, _id, label) {
  try {
    const payload = await api.memoryUsage();
    const rows = Array.isArray(payload.processes) ? payload.processes : [];
    const body = rows.length
      ? table(COLUMNS, rows.map(rowCells), { defaultSort: { column: 5, direction: 'desc' } })
      : empty('No memory consumers');
    container.replaceChildren(card(label || 'Data', summary(payload), body));
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
