import { api } from '../api.js';
import { card, el, failure, sortCell, table } from '../components.js';

export async function render(container) {
  try {
    const payload = await api.docs();
    const documents = Array.isArray(payload.documents) ? payload.documents : [];
    const categories = Array.isArray(payload.categories) ? payload.categories : [];
    const summary = payload.summary || {};
    const labels = new Map(categories.map((category) => [category.id, category.label]));
    const preview = el('pre', { class: 'log-output', text: 'Select a document' });
    const tableHolder = el('div', {});
    let active = 'all';

    const open = (path) => {
      const document = documents.find((item) => item.path === path);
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
      sortCell(String(document.lines), document.lines),
      sortCell(String(document.words), document.words),
      document.folder || '-',
    ];

    const drawTable = () => {
      const shown = active === 'all' ? documents : documents.filter((document) => document.category === active);
      tableHolder.replaceChildren(
        shown.length
          ? table(['document', 'category', 'lines', 'words', 'folder'], shown.map(documentCells), {
              defaultSort: { column: 2, direction: 'desc' },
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

    const note = `${summary.total ?? documents.length} documents · ${summary.lines ?? 0} lines · ${summary.words ?? 0} words`;
    drawTable();
    container.replaceChildren(
      card(
        'Markdown review',
        el('p', { class: 'muted', text: note }),
        filters.length ? el('div', { class: 'filter-bar' }, ...filters) : null,
        documents.length
          ? el('div', { class: 'logs-view' }, tableHolder, preview)
          : el('p', { class: 'muted', text: 'No Markdown documents' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
