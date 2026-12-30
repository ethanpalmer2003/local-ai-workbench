import { api } from '../api.js';
import { bytes, card, el, empty, failure, sortCell, stat, table } from '../components.js';

const COLUMNS = ['Process', 'Role', 'PID', 'VRAM', 'RAM'];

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

function clipCell(text, className = '') {
  const value = String(text || '-');
  const span = el('span', { class: `data-clip ${className}`.trim(), title: value, text: value });
  span.addEventListener('click', () => {
    span.classList.toggle('open');
    span.setAttribute('aria-expanded', String(span.classList.contains('open')));
  });
  span.setAttribute('role', 'button');
  span.setAttribute('tabindex', '0');
  span.setAttribute('aria-expanded', 'false');
  span.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      span.click();
    }
  });
  return span;
}

function roleLabel(roles) {
  return [...roles]
    .map((role, index) => (index > 0 && role.startsWith('Workbench ') ? role.slice('Workbench '.length) : role))
    .join(', ');
}

function groupProcesses(rows) {
  const groups = new Map();
  for (const row of rows) {
    const name = String(row.name || '-');
    const key = name.toLowerCase();
    let group = groups.get(key);
    if (!group) {
      group = { name, count: 0, pids: [], roles: new Set(), vram_mb: null, ram_bytes: 0 };
      groups.set(key, group);
    }
    group.count += 1;
    const pid = Number(row.pid || 0);
    if (pid) group.pids.push(pid);
    group.roles.add(String(row.role || 'External'));
    const vram = Number(row.vram_mb || 0);
    if (vram > 0) group.vram_mb = (group.vram_mb || 0) + vram;
    group.ram_bytes += Number(row.ram_bytes || 0);
  }
  return [...groups.values()]
    .map((group) => ({
      name: group.name,
      label: group.count > 1 ? `${group.name} (${group.count})` : group.name,
      role: roleLabel(group.roles),
      pids: group.pids.sort((left, right) => left - right),
      vram_mb: group.vram_mb,
      ram_bytes: group.ram_bytes,
    }))
    .sort((left, right) => (right.vram_mb ?? -1) - (left.vram_mb ?? -1) || right.ram_bytes - left.ram_bytes);
}

function rowCells(row) {
  const vram = row.vram_mb == null ? '-' : bytes(row.vram_mb * 1024 * 1024);
  const pids = row.pids.length ? row.pids.join(', ') : '-';
  return [
    sortCell(clipCell(row.label, 'mono'), row.name),
    sortCell(clipCell(row.role), String(row.role || '')),
    sortCell(clipCell(pids, 'data-pids'), row.pids[0] ?? 0),
    sortCell(vram, row.vram_mb),
    sortCell(bytes(row.ram_bytes), row.ram_bytes),
  ];
}

export async function render(container, _id, label) {
  const summaryHolder = el('div', {});
  const bodyHolder = el('div', {});
  const refresh = el('button', {
    type: 'button',
    class: 'table-reset',
    text: 'Refresh',
    title: 'Refresh memory consumers',
  });
  const load = async () => {
    refresh.disabled = true;
    try {
      const payload = await api.memoryUsage();
      const rows = Array.isArray(payload.processes) ? groupProcesses(payload.processes) : [];
      const body = rows.length
        ? table(COLUMNS, rows.map(rowCells), { defaultSort: { column: 3, direction: 'desc' } })
        : empty('No memory consumers');
      summaryHolder.replaceChildren(summary(payload));
      bodyHolder.replaceChildren(body);
    } catch (error) {
      bodyHolder.replaceChildren(failure(error));
    } finally {
      refresh.disabled = false;
    }
  };
  refresh.addEventListener('click', () => void load());
  container.replaceChildren(
    card(label || 'Memory', el('div', { class: 'memory-head' }, refresh), summaryHolder, bodyHolder),
  );
  await load();
}
