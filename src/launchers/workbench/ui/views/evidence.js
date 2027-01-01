import { api } from '../api.js';
import { badge, card, dateText, el, failure, pathLink, sortCell, table } from '../components.js';

const COLUMNS = ['Type', 'Area', 'Media', 'Path', 'Status', 'date'];

function runRow(row) {
  return {
    kind: row.content_type === 'benchmarks' ? 'Benchmark' : 'Test',
    area: row.area || '',
    media: row.media || '',
    path: row.report || row.name || row.run_id,
    status: row.status || '-',
    modified: row.modified,
  };
}

function logRow(row) {
  return {
    kind: 'Log',
    area: row.area || '',
    media: row.media || '',
    path: row.path,
    status: '-',
    modified: row.modified,
  };
}

function typeTone(kind) {
  if (kind === 'Benchmark') return 'warning';
  if (kind === 'Test') return 'success';
  return 'neutral';
}

function rowCells(row, open) {
  const path = String(row.path || '-');
  return [
    badge(row.kind, typeTone(row.kind)),
    sortCell(String(row.area || '-'), String(row.area || '')),
    sortCell(String(row.media || '-'), String(row.media || '')),
    sortCell(
      pathLink(path, () => void open(path), 'evidence-path'),
      path,
    ),
    sortCell(String(row.status || '-'), String(row.status || '')),
    sortCell(dateText(row.modified), row.modified || 0),
  ];
}

export async function render(container, _id, label) {
  try {
    const outputPath = el('span', { class: 'detail-title' }, el('span', { class: 'muted', text: 'Select a file' }));
    const output = el('pre', { class: 'log-output', text: 'Select a row' });
    const outputPane = el('div', { class: 'detail-pane' }, el('div', { class: 'detail-head' }, outputPath), output);
    const open = async (path) => {
      outputPath.replaceChildren(pathLink(path, () => void open(path)));
      output.textContent = 'Loading...';
      try {
        const tail = await api.logTail(path);
        output.textContent = tail.text || '(empty file)';
      } catch (error) {
        output.textContent = error instanceof Error ? error.message : String(error);
      }
    };
    const [runs, logs] = await Promise.all([api.runs(), api.logs()]);
    const rows = [...runs.map(runRow), ...logs.map(logRow)];
    rows.sort((left, right) => Number(right.modified || 0) - Number(left.modified || 0));
    const tableHolder = rows.length
      ? table(
          COLUMNS,
          rows.map((row) => rowCells(row, open)),
          { defaultSort: { column: 5, direction: 'desc' } },
        )
      : el('p', { class: 'muted', text: 'No evidence' });
    container.replaceChildren(card(label, el('div', { class: 'list-detail' }, tableHolder, outputPane)));
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
