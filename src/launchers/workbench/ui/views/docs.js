import { api } from '../api.js';
import { card, el, failure, pathLink, sortCell, table } from '../components.js';
import { renderMarkdown } from '../markdown.js';
import { renderYaml } from '../yaml.js';

const DOCUMENT_COLUMNS = ['title', 'document', 'category', 'eval', 'links', 'lines', 'words'];
const MERGE_COLUMNS = ['document a', 'document b', 'shared lines', 'similarity', 'reason'];

export async function render(container, _id, label) {
  try {
    const payload = await api.docs();
    const documents = Array.isArray(payload.documents) ? payload.documents : [];
    const categories = Array.isArray(payload.categories) ? payload.categories : [];
    const evaluation = payload.evaluation || {};
    const merges = Array.isArray(evaluation.merge_candidates) ? evaluation.merge_candidates : [];
    const labels = new Map(categories.map((category) => [category.id, category.label]));
    const known = new Set(documents.map((item) => item.path));
    const note = el('span', { class: 'detail-title' }, el('span', { class: 'muted', text: 'Select a document' }));
    const rawToggle = el('button', { type: 'button', class: 'link-button', text: 'Raw', hidden: '' });
    const rendered = el('div', { class: 'markdown-body log-output', hidden: '' });
    const raw = el('pre', { class: 'log-output', hidden: '' });
    const preview = el(
      'div',
      { class: 'detail-pane' },
      el('div', { class: 'detail-head' }, note, rawToggle),
      rendered,
      raw,
    );
    const tableHolder = el('div', {});
    let rawMode = false;

    const resolveLink = (fromPath, href) => {
      const trimmed = href.trim();
      if (/^(https?:|mailto:)/i.test(trimmed)) return { href: trimmed };
      const target = trimmed.split('#')[0].split('?')[0];
      if (!target.endsWith('.md')) return {};
      const parts = fromPath.split('/').slice(0, -1);
      for (const piece of target.split('/')) {
        if (!piece || piece === '.') continue;
        if (piece === '..') parts.pop();
        else parts.push(piece);
      }
      const candidate = parts.join('/');
      return known.has(candidate) ? { doc: candidate } : {};
    };

    const setRawMode = (next) => {
      rawMode = next;
      rawToggle.textContent = rawMode ? 'Rendered' : 'Raw';
      rendered.hidden = rawMode;
      raw.hidden = !rawMode;
    };

    const open = (path) => {
      const document = documents.find((item) => item.path === path);
      if (!document) {
        note.replaceChildren(el('span', { class: 'muted', text: 'Select a document' }));
        rawToggle.hidden = true;
        rendered.hidden = true;
        raw.hidden = true;
        return;
      }
      note.replaceChildren(
        pathLink(document.path, () => open(document.path)),
        el('span', { text: ` - ${document.reason} - ${document.inbound_links} inbound links` }),
      );
      rawToggle.hidden = false;
      const reader = document.reader === 'yaml' ? renderYaml : renderMarkdown;
      rendered.className = document.reader === 'yaml' ? 'yaml-body log-output' : 'markdown-body log-output';
      rendered.innerHTML =
        document.reader === 'yaml'
          ? reader(document.text)
          : reader(document.text, (href) => resolveLink(document.path, href));
      if (document.reader !== 'yaml') {
        for (const link of rendered.querySelectorAll('a[data-doc]')) {
          link.addEventListener('click', (event) => {
            event.preventDefault();
            open(link.getAttribute('data-doc'));
          });
        }
      }
      raw.textContent = document.text || '(empty file)';
      setRawMode(rawMode);
    };

    rawToggle.addEventListener('click', () => setRawMode(!rawMode));

    const documentCells = (document) => [
      sortCell(document.title, document.title),
      sortCell(
        pathLink(document.path, () => open(document.path)),
        document.path,
      ),
      labels.get(document.category) || document.category || '-',
      document.action_label || document.action || '-',
      sortCell(String(document.inbound_links ?? 0), document.inbound_links ?? 0),
      sortCell(String(document.lines), document.lines),
      sortCell(String(document.words), document.words),
    ];

    const drawTable = () => {
      tableHolder.replaceChildren(
        documents.length
          ? table(DOCUMENT_COLUMNS, documents.map(documentCells), {
              defaultSort: { column: 5, direction: 'desc' },
            })
          : el('p', { class: 'muted', text: 'No Markdown documents' }),
      );
    };

    const mergeRows = merges.map((merge) => {
      const [left, right] = merge.documents || [];
      return [
        left
          ? sortCell(
              pathLink(left, () => open(left)),
              left,
            )
          : el('span', { class: 'muted', text: '-' }),
        right
          ? sortCell(
              pathLink(right, () => open(right)),
              right,
            )
          : el('span', { class: 'muted', text: '-' }),
        sortCell(String(merge.shared_lines ?? 0), merge.shared_lines ?? 0),
        sortCell(Number(merge.similarity ?? 0).toFixed(2), merge.similarity ?? 0),
        merge.reason || '-',
      ];
    });
    drawTable();
    const sections = [
      card(
        label,
        documents.length
          ? el('div', { class: 'list-detail' }, tableHolder, preview)
          : el('p', { class: 'muted', text: 'No Markdown documents' }),
      ),
    ];
    if (merges.length) {
      sections.push(
        card(
          'Merge candidates',
          table(MERGE_COLUMNS, mergeRows, {
            defaultSort: { column: 3, direction: 'desc' },
          }),
        ),
      );
    }
    container.replaceChildren(...sections);
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
