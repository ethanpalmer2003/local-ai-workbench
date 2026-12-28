import { api } from '../api.js';
import { card, el, failure, sortCell, table } from '../components.js';

export async function render(container) {
  try {
    const payload = await api.docs();
    const documents = Array.isArray(payload.documents) ? payload.documents : [];
    const categories = Array.isArray(payload.categories) ? payload.categories : [];
    const evaluation = payload.evaluation || {};
    const merges = Array.isArray(evaluation.merge_candidates) ? evaluation.merge_candidates : [];
    const summary = payload.summary || {};
    const labels = new Map(categories.map((category) => [category.id, category.label]));
    const note = el('p', { class: 'muted', text: 'Select a document' });
    const preview = el('pre', { class: 'log-output', text: '' });
    const tableHolder = el('div', {});
    let active = 'all';

    const open = (path) => {
      const document = documents.find((item) => item.path === path);
      note.textContent = document
        ? `${document.path} - ${document.reason} · ${document.inbound_links} inbound links`
        : 'Select a document';
      preview.textContent = document?.text || '(empty file)';
    };

    const documentCells = (document) => [
      sortCell(
        el('button', {
          type: 'button',
          class: 'link-button',
          text: document.path,
          onclick: () => open(document.path),
        }),
        document.path,
      ),
      labels.get(document.category) || document.category || '-',
      document.action_label || document.action || '-',
      sortCell(String(document.inbound_links ?? 0), document.inbound_links ?? 0),
      sortCell(String(document.lines), document.lines),
      sortCell(String(document.words), document.words),
    ];

    const drawTable = () => {
      const shown = active === 'all' ? documents : documents.filter((document) => document.category === active);
      tableHolder.replaceChildren(
        shown.length
          ? table(['document', 'category', 'eval', 'links', 'lines', 'words'], shown.map(documentCells), {
              defaultSort: { column: 4, direction: 'desc' },
            })
          : el('p', { class: 'muted', text: 'No documents in this category' }),
      );
    };

    const visibleCategories = categories.filter((category) => category.id === 'all' || category.count > 0);
    const filters = visibleCategories.map((category) => {
      const button = el('button', {
        type: 'button',
        class: 'filter-toggle',
        text: `${category.label} ${category.count}`,
        'aria-pressed': String(category.id === active),
      });
      button.addEventListener('click', () => {
        active = category.id;
        for (const item of filters) {
          item.setAttribute('aria-pressed', String(item === button));
        }
        drawTable();
      });
      return button;
    });

    const evalNote = `Keep ${evaluation.keep ?? 0} · Review ${evaluation.review ?? 0} · Unlinked ${evaluation.unlinked ?? 0} · Merge candidates ${merges.length}`;
    const mergeRows = merges.map((merge) => {
      const [left, right] = merge.documents || [];
      return [
        sortCell(el('span', { class: 'mono', text: left || '-' }), left || ''),
        sortCell(el('span', { class: 'mono', text: right || '-' }), right || ''),
        sortCell(String(merge.shared_lines ?? 0), merge.shared_lines ?? 0),
        sortCell(Number(merge.similarity ?? 0).toFixed(2), merge.similarity ?? 0),
        merge.reason || '-',
      ];
    });
    const noteText = `${summary.total ?? documents.length} documents · ${summary.lines ?? 0} lines · ${summary.words ?? 0} words`;
    drawTable();
    container.replaceChildren(
      card(
        'Markdown review',
        el('p', { class: 'muted', text: noteText }),
        el('p', { class: 'muted', text: evalNote }),
        filters.length ? el('div', { class: 'filter-bar' }, ...filters) : null,
        documents.length
          ? el('div', { class: 'logs-view' }, tableHolder, el('div', {}, note, preview))
          : el('p', { class: 'muted', text: 'No Markdown documents' }),
      ),
      merges.length
        ? card(
            'Merge candidates',
            table(['document a', 'document b', 'shared lines', 'similarity', 'reason'], mergeRows, {
              defaultSort: { column: 3, direction: 'desc' },
            }),
          )
        : null,
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
