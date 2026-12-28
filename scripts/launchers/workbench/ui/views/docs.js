import { api } from '../api.js';
import { card, el, failure, sortCell, table } from '../components.js';

export async function render(container) {
  try {
    const payload = await api.docs();
    const documents = Array.isArray(payload.documents) ? payload.documents : [];
    const summary = payload.summary || {};
    const preview = el('pre', { class: 'log-output', text: 'Select a document' });
    const open = (path) => {
      const document = documents.find((item) => item.path === path);
      preview.textContent = document?.text || '(empty file)';
    };
    const rows = documents.map((document) => [
      sortCell(
        el('button', {
          type: 'button',
          class: 'link-button',
          text: document.path,
          onclick: () => open(document.path),
        }),
        document.path,
      ),
      document.role || '-',
      sortCell(String(document.lines), document.lines),
      sortCell(String(document.words), document.words),
      document.folder || '-',
    ]);
    const roles = Object.entries(summary.roles || {})
      .sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0]))
      .map(([role, count]) => `${role}: ${count}`)
      .join(' · ');
    const note = `${summary.total ?? documents.length} documents · ${summary.lines ?? 0} lines · ${summary.words ?? 0} words`;
    container.replaceChildren(
      card(
        'Markdown review',
        el('p', { class: 'muted', text: roles ? `${note} · ${roles}` : note }),
        documents.length
          ? el(
              'div',
              { class: 'logs-view' },
              table(['document', 'role', 'lines', 'words', 'folder'], rows, {
                defaultSort: { column: 2, direction: 'desc' },
              }),
              preview,
            )
          : el('p', { class: 'muted', text: 'No Markdown documents' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
