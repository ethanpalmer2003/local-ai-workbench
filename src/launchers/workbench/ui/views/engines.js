import { api } from '../api.js';
import { clipCell, engineGroupedView, flag, linkListCell, sortCell } from '../components.js';

const ENGINE_COLUMNS = [
  'engine',
  'stars',
  'installed',
  'status',
  'focus',
  'moe',
  'targets',
  'os',
  'builds',
  'model format',
  'model sources',
  'evidence',
];

const starsCell = (stars) => sortCell(stars === null || stars === undefined ? '-' : String(stars), stars ?? -1);

const listText = (values) => (Array.isArray(values) && values.length ? values.join(', ') : '-');

function engineCells(row) {
  const targets = listText(row.targets);
  const evidence = String(row.evidence || '-');
  return [
    sortCell(clipCell(row.id, 'mono'), row.id),
    starsCell(row.stars),
    sortCell(flag(row.installed), row.installed),
    sortCell(row.status || '-', row.status || ''),
    sortCell(row.focus || '-', row.focus || ''),
    sortCell(flag(row.moe_optimized), row.moe_optimized),
    sortCell(clipCell(targets), targets),
    sortCell(listText(row.os), listText(row.os)),
    sortCell(listText(row.builds), listText(row.builds)),
    sortCell(row.model_format || '-', row.model_format || ''),
    linkListCell(row.model_sources),
    sortCell(clipCell(evidence), evidence),
  ];
}

export function render(container) {
  return engineGroupedView(container, () => api.engines(), ENGINE_COLUMNS, engineCells);
}
