import { api } from '../api.js';
import { card, clipCell, el, failure, flag, sortCell, table } from '../components.js';

const ENGINE_COLUMNS = ['engine', 'installed', 'status', 'focus', 'moe', 'targets', 'os', 'builds', 'evidence'];

const listText = (values) => (Array.isArray(values) && values.length ? values.join(', ') : '-');

function engineCells(row) {
  const targets = listText(row.targets);
  const evidence = String(row.evidence || '-');
  return [
    sortCell(clipCell(row.id, 'mono'), row.id),
    sortCell(flag(row.installed), row.installed),
    sortCell(row.status || '-', row.status || ''),
    sortCell(row.focus || '-', row.focus || ''),
    sortCell(flag(row.moe_optimized), row.moe_optimized),
    sortCell(clipCell(targets), targets),
    sortCell(listText(row.os), listText(row.os)),
    sortCell(listText(row.builds), listText(row.builds)),
    sortCell(clipCell(evidence), evidence),
  ];
}

export async function render(container) {
  try {
    const payload = await api.engines();
    const groups = Array.isArray(payload.groups) ? payload.groups : [];
    const rows = Array.isArray(payload.engines) ? payload.engines : [];
    const sections = groups.map((group) => {
      const cells = rows.filter((row) => row.group === group.id).map(engineCells);
      return card(
        `${group.title} (${cells.length})`,
        cells.length
          ? table(ENGINE_COLUMNS, cells, { defaultSort: { column: 0, direction: 'asc' } })
          : el('p', { class: 'muted', text: 'No engines' }),
      );
    });
    container.replaceChildren(...sections);
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
