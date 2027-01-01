import { api } from '../api.js';
import { clipCell, engineGroupedView, linkListCell, sortCell } from '../components.js';

const OTHER_ENGINE_COLUMNS = [
  'engine',
  'family',
  'status',
  'purposes',
  'repo',
  'stars',
  'builds',
  'model format',
  'model sources',
  'evidence',
];

const listText = (values) => (Array.isArray(values) && values.length ? values.join(', ') : '-');
const starsCell = (stars) => sortCell(stars === null || stars === undefined ? '-' : String(stars), stars ?? -1);

function otherEngineCells(row) {
  const purposes = listText(row.purposes);
  const builds = listText(row.builds);
  const evidence = String(row.evidence || '-');
  return [
    sortCell(clipCell(row.id, 'mono'), row.id),
    sortCell(row.family || '-', row.family || ''),
    sortCell(row.status || '-', row.status || ''),
    sortCell(clipCell(purposes), purposes),
    sortCell(clipCell(row.repo || '-'), row.repo || ''),
    starsCell(row.stars),
    sortCell(listText(builds), builds),
    sortCell(row.model_format || '-', row.model_format || ''),
    linkListCell(row.model_sources),
    sortCell(clipCell(evidence), evidence),
  ];
}

export function render(container) {
  return engineGroupedView(container, () => api.otherEngines(), OTHER_ENGINE_COLUMNS, otherEngineCells);
}
