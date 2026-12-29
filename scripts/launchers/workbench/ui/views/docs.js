import { api } from '../api.js';
import { card, el, failure, sortCell, table } from '../components.js';
import { renderMarkdown } from '../markdown.js';

const DOCUMENT_COLUMNS = ['document', 'category', 'eval', 'links', 'lines', 'words'];
const MERGE_COLUMNS = ['document a', 'document b', 'shared lines', 'similarity', 'reason'];

export async function render(container) {
  try {
    const payload = await api.docs();
    const documents = Array.isArray(payload.documents) ? payload.documents : [];
    const categories = Array.isArray(payload.categories) ? payload.categories : [];
    const evaluation = payload.evaluation || {};
    const merges = Array.isArray(evaluation.merge_candidates) ? evaluation.merge_candidates : [];
    const summary = payload.summary || {};
    const labels = new Map(categories.map((category) => [category.id, category.label]));
    const known = new Set(documents.map((item) => item.path));
    const note = el('p', { class: 'muted', text: 'Select a document' });
    const rawToggle = el('button', { type: 'button', class: 'link-button', text: 'Raw', hidden: '' });
    const rendered = el('div', { class: 'markdown-body log-output', hidden: '' });
    const raw = el('pre', { class: 'log-output', hidden: '' });
    const preview = el(
      'div',
      { class: 'preview-panel' },
      el('div', { class: 'preview-header' }, note, rawToggle),
      rendered,
      raw,
    );
    const tableHolder = el('div', {});
    let active = 'all';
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
        note.textContent = 'Select a document';
        rawToggle.hidden = true;
        rendered.hidden = true;
        raw.hidden = true;
        return;
      }
      note.textContent = `${document.path} - ${document.reason} - ${document.inbound_links} inbound links`;
      rawToggle.hidden = false;
      rendered.innerHTML = renderMarkdown(document.text, (href) => resolveLink(document.path, href));
      for (const link of rendered.querySelectorAll('a[data-doc]')) {
        link.addEventListener('click', (event) => {
          event.preventDefault();
          open(link.getAttribute('data-doc'));
        });
      }
      raw.textContent = document.text || '(empty file)';
      setRawMode(rawMode);
    };

    rawToggle.addEventListener('click', () => setRawMode(!rawMode));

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
          ? table(DOCUMENT_COLUMNS, shown.map(documentCells), {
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
    const sections = [
      card(
        'Markdown review',
        el('p', { class: 'muted', text: noteText }),
        el('p', { class: 'muted', text: evalNote }),
        filters.length ? el('div', { class: 'filter-bar' }, ...filters) : null,
        documents.length
          ? el('div', { class: 'logs-view' }, tableHolder, el('div', {}, note, preview))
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
