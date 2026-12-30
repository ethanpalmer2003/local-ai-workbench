import { api } from '../api.js';
import { badge, card, el, failure, sortCell, table, timeAgo } from '../components.js';

const COLUMNS = ['Type', 'Area', 'Media', 'Path', 'Status', 'Modified'];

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
    text: short,
    onclick: () => void open(path),
  });
  return [
    badge(row.kind, typeTone(row.kind)),
    sortCell(String(row.area || '-'), String(row.area || '')),
    sortCell(String(row.media || '-'), String(row.media || '')),
    sortCell(pathButton, path),
    sortCell(String(row.status || '-'), String(row.status || '')),
    sortCell(timeAgo(row.modified), row.modified),
  ];
}

export async function render(container) {
  try {
    const ui = await api.ui();
    const groups = Array.isArray(ui.evidence_filters) ? ui.evidence_filters : [];
    const prefixes = Array.isArray(ui.evidence_path_prefixes) ? ui.evidence_path_prefixes : [];
    const selected = new Map(
      groups.map((group) => [group.id, new Set(Array.isArray(group.defaults) ? group.defaults : [])]),
    );
    const tableHolder = el('div', {});
    const outputPath = el('div', { class: 'evidence-output-path mono', text: 'Select a file' });
    const output = el('pre', { class: 'log-output', text: 'Select a row' });
    const outputPane = el('div', { class: 'evidence-output' }, outputPath, output);
    let seq = 0;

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

    const controls = groups.map((group) => {
      const options = (group.options || []).map((option) => {
        const button = el('button', {
          type: 'button',
          class: 'filter-toggle',
          text: option.label,
          'aria-pressed': String(selected.get(group.id).has(option.id)),
        });
        button.addEventListener('click', () => {
          const active = selected.get(group.id);
          if (active.has(option.id)) active.delete(option.id);
          else active.add(option.id);
          button.setAttribute('aria-pressed', String(active.has(option.id)));
          void show().catch((error) => tableHolder.replaceChildren(failure(error)));
        });
        return button;
      });
      return el('div', { class: 'filter-group' }, el('span', { class: 'muted', text: group.label }), ...options);
    });

    async function show() {
      const mine = ++seq;
      let showLogs = false;
      let noRuns = false;
      const params = {};
      for (const group of groups) {
        const active = selected.get(group.id);
        const values = [];
        for (const option of group.options || []) {
          if (!active.has(option.id)) continue;
          if (option.source === 'logs') {
            showLogs = true;
            continue;
          }
          values.push(option.id);
        }
        if (!values.length) {
          if (group.empty === 'none') noRuns = true;
          continue;
        }
        params[group.id] = values;
      }
      const rows = [];
      if (!noRuns) {
        const runs = await api.runs(params);
        if (mine !== seq) return;
        rows.push(...runs.map(runRow));
      }
      if (showLogs) {
        const logs = await api.logs(params);
        if (mine !== seq) return;
        rows.push(...logs.map((log) => logRow(log, prefixes)));
      }
      rows.sort((left, right) => Number(right.modified || 0) - Number(left.modified || 0));
      tableHolder.replaceChildren(
        rows.length
          ? table(
              COLUMNS,
              rows.map((row) => rowCells(row, open, prefixes)),
              {
                defaultSort: { column: 5, direction: 'desc' },
                filterColumns: ['Type', 'Area', 'Media', 'Path', 'Status'],
              },
            )
          : el('p', { class: 'muted', text: 'No evidence' }),
      );
    }

    container.replaceChildren(
      card(
        'Evidence',
        el('div', { class: 'filter-bar' }, ...controls),
        el('div', { class: 'evidence-view' }, tableHolder, outputPane),
      ),
    );
    await show();
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
