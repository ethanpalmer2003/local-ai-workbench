import { api } from '../api.js';
import { badge, card, clipCell, clipText, el, failure, sortCell, table, timeAgo } from '../components.js';

const COLUMNS = ['type', 'area', 'media', 'path', 'status', 'when'];

function shortPath(path, prefixes) {
  const original = String(path || '');
  let text = original;
  for (const prefix of prefixes) {
    if (text.startsWith(prefix)) {
      text = text.slice(prefix.length);
      break;
    }
  }
  for (const pattern of [/\/artifacts\/report\.json$/i, /\.(jsonl|json|log|txt)$/i]) {
    const next = text.replace(pattern, '');
    if (next !== text) {
      text = next;
      break;
    }
  }
  return text || original;
}

function mediaLabel(values) {
  const labels = { images: 'Images', videogen: 'Videos' };
  return (Array.isArray(values) ? values : []).map((value) => labels[value] || value).join(', ') || '-';
}

function runRow(row) {
  return {
    kind: row.content_type === 'benchmarks' ? 'Benchmark' : 'Test',
    area: row.area || '-',
    media: mediaLabel(row.media_types),
    path: row.report || row.name || row.run_id,
    status: row.status || '-',
    modified: row.modified,
  };
}

function logRow(row, prefixes) {
  const first = shortPath(row.path, prefixes).split('/')[0] || '-';
  return { kind: 'Log', area: first, media: '-', path: row.path, status: '-', modified: row.modified };
}

function typeTone(kind) {
  if (kind === 'Benchmark') return 'warning';
  if (kind === 'Test') return 'success';
  return 'neutral';
}

function rowCells(row, open, prefixes) {
  const path = String(row.path || '-');
  const short = shortPath(path, prefixes);
  const pathButton = el('button', {
    type: 'button',
    class: 'link-button evidence-path',
    title: path,
    text: clipText(short, 'data-short'),
    onclick: () => void open(path),
  });
  return [
    badge(row.kind, typeTone(row.kind)),
    sortCell(clipCell(String(row.area || '-'), 'data-short'), String(row.area || '')),
    sortCell(clipCell(String(row.media || '-'), 'data-short'), String(row.media || '')),
    sortCell(pathButton, path),
    sortCell(clipCell(String(row.status || '-'), 'data-short'), String(row.status || '')),
    sortCell(timeAgo(row.modified), row.modified),
  ];
}

export async function render(container) {
  try {
    const ui = await api.ui();
    const prefixes = Array.isArray(ui.evidence_path_prefixes) ? ui.evidence_path_prefixes : [];
    const outputPath = el('span', { class: 'detail-title mono', text: 'Select a file' });
    const output = el('pre', { class: 'log-output', text: 'Select a row' });
    const outputPane = el('div', { class: 'detail-pane' }, el('div', { class: 'detail-head' }, outputPath), output);
    const open = async (path) => {
      outputPath.textContent = path;
      output.textContent = 'Loading...';
      try {
        const tail = await api.logTail(path);
        output.textContent = tail.text || '(empty file)';
      } catch (error) {
        output.textContent = error instanceof Error ? error.message : String(error);
      }
    };
    const [runs, logs] = await Promise.all([api.runs(), api.logs()]);
    const rows = [...runs.map(runRow), ...logs.map((log) => logRow(log, prefixes))];
    rows.sort((left, right) => Number(right.modified || 0) - Number(left.modified || 0));
    const tableHolder = rows.length
      ? table(
          COLUMNS,
          rows.map((row) => rowCells(row, open, prefixes)),
          { defaultSort: { column: 5, direction: 'desc' } },
        )
      : el('p', { class: 'muted', text: 'No evidence' });
    container.replaceChildren(card('Evidence', el('div', { class: 'list-detail' }, tableHolder, outputPane)));
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
