import { api } from '../api.js';
import {
  card,
  clipCell,
  el,
  empty,
  failure,
  memoryUnitLabel,
  memoryValue,
  sortCell,
  stat,
  table,
} from '../components.js';

const WORKBENCH_COLUMNS = ['Process', 'Role', 'PID', 'VRAM', 'RAM'];
const EXTERNAL_COLUMNS = ['Process', 'PID', 'VRAM', 'RAM'];

function scopeTotals(rows, scope) {
  let vramMb = 0;
  let ramBytes = 0;
  for (const row of rows) {
    if (String(row.scope || 'Other') !== scope) continue;
    vramMb += Number(row.vram_mb || 0);
    ramBytes += Number(row.ram_bytes || 0);
  }
  return { vram: vramMb * 1024 * 1024, ram: ramBytes };
}

function summaryRow(label, value, note = '') {
  return el(
    'div',
    { class: 'memory-row' },
    el('span', { class: 'muted', text: label }),
    el('strong', { text: value }),
    note ? el('span', { class: 'muted', text: note }) : null,
  );
}

function statGroup(title, rows) {
  return el('div', { class: 'card stat memory-group' }, el('span', { class: 'muted', text: title }), ...rows);
}

function summary(payload) {
  const ram = payload.ram || {};
  const vram = payload.vram || {};
  const igpu = payload.igpu || {};
  const processes = Array.isArray(payload.processes) ? payload.processes : [];
  const workbench = scopeTotals(processes, 'Workbench');
  const external = scopeTotals(processes, 'Other');
  const vramTotal =
    vram.total_mb === null || vram.total_mb === undefined
      ? 'Unavailable'
      : `${memoryValue(vram.used_mb * 1024 * 1024)} / ${memoryValue(vram.total_mb * 1024 * 1024)}`;
  const vramNote = vram.available_mb == null ? '' : `${memoryValue(vram.available_mb * 1024 * 1024)} free`;
  const ramTotal =
    ram.total_bytes == null ? 'Unavailable' : `${memoryValue(ram.used_bytes)} / ${memoryValue(ram.total_bytes)}`;
  const ramNote = ram.available_bytes == null ? '' : `${memoryValue(ram.available_bytes)} free`;
  const igpuTotal =
    igpu.total_mb === null || igpu.total_mb === undefined
      ? 'Unavailable'
      : `${memoryValue(igpu.used_mb * 1024 * 1024)} / ${memoryValue(igpu.total_mb * 1024 * 1024)}`;
  const igpuNote = igpu.available_mb == null ? '' : `${memoryValue(igpu.available_mb * 1024 * 1024)} free`;
  const vramScope = (value) => (vram.total_mb == null ? 'Unavailable' : memoryValue(value));
  const ramScope = (value) => (ram.total_bytes == null ? 'Unavailable' : memoryValue(value));
  return el(
    'div',
    { class: 'memory-summary' },
    statGroup('VRAM', [
      summaryRow('Total', vramTotal, vramNote),
      summaryRow('Workbench', vramScope(workbench.vram)),
      summaryRow('External', vramScope(external.vram)),
    ]),
    statGroup('RAM', [
      summaryRow('Total', ramTotal, ramNote),
      summaryRow('Workbench', ramScope(workbench.ram)),
      summaryRow('External', ramScope(external.ram)),
    ]),
    statGroup('iGPU', [summaryRow('Total', igpuTotal, igpuNote)]),
  );
}

function groupProcesses(rows, scope) {
  const groups = new Map();
  for (const row of rows) {
    if (String(row.scope || 'Other') !== scope) continue;
    const name = String(row.name || '-');
    const role = String(row.role || 'External');
    const key = `${name.toLowerCase()}:${role}`;
    let group = groups.get(key);
    if (!group) {
      group = { name, role, count: 0, pids: [], vram_mb: null, ram_bytes: 0 };
      groups.set(key, group);
    }
    group.count += 1;
    const pid = Number(row.pid || 0);
    if (pid) group.pids.push(pid);
    const vram = Number(row.vram_mb || 0);
    if (vram > 0) group.vram_mb = (group.vram_mb || 0) + vram;
    group.ram_bytes += Number(row.ram_bytes || 0);
  }
  return [...groups.values()]
    .map((group) => ({
      name: group.name,
      label: group.count > 1 ? `${group.name} (${group.count})` : group.name,
      role: group.role,
      pids: group.pids.sort((left, right) => left - right),
      vram_mb: group.vram_mb,
      ram_bytes: group.ram_bytes,
    }))
    .sort((left, right) => (right.vram_mb ?? -1) - (left.vram_mb ?? -1) || right.ram_bytes - left.ram_bytes);
}

function rowCells(row, includeRole) {
  const vram = row.vram_mb == null ? '-' : memoryValue(row.vram_mb * 1024 * 1024);
  const pids = row.pids.length ? String(row.pids[0]) : '-';
  const cells = [sortCell(clipCell(row.label, 'mono'), row.name)];
  if (includeRole) cells.push(sortCell(clipCell(row.role), String(row.role || '')));
  cells.push(
    sortCell(clipCell(pids, 'data-pids'), row.pids[0] ?? 0),
    sortCell(vram, row.vram_mb),
    sortCell(memoryValue(row.ram_bytes), row.ram_bytes),
  );
  return cells;
}

function tableBody(rows, columns, includeRole, vramColumn) {
  if (!rows.length) return empty('No memory consumers');
  return table(
    columns,
    rows.map((row) => rowCells(row, includeRole)),
    {
      defaultSort: { column: vramColumn, direction: 'desc' },
    },
  );
}

export async function render(container, _id, label) {
  const summaryHolder = el('div', {});
  const workbenchHolder = el('div', {});
  const externalHolder = el('div', {});
  const unit = el('span', { class: 'muted', text: `Memory unit: ${memoryUnitLabel()}` });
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
      const processes = Array.isArray(payload.processes) ? payload.processes : [];
      const workbenchRows = groupProcesses(processes, 'Workbench');
      const externalRows = groupProcesses(processes, 'Other');
      summaryHolder.replaceChildren(summary(payload));
      workbenchHolder.replaceChildren(tableBody(workbenchRows, WORKBENCH_COLUMNS, true, 3));
      externalHolder.replaceChildren(tableBody(externalRows, EXTERNAL_COLUMNS, false, 2));
    } catch (error) {
      workbenchHolder.replaceChildren(failure(error));
      externalHolder.replaceChildren();
    } finally {
      refresh.disabled = false;
    }
  };
  refresh.addEventListener('click', () => void load());
  container.replaceChildren(
    card(
      label || '',
      el('div', { class: 'memory-head' }, unit, refresh),
      summaryHolder,
      el('h3', { text: 'Workbench' }),
      workbenchHolder,
      el('h3', { text: 'External' }),
      externalHolder,
    ),
  );
  await load();
}
