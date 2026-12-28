import { api } from '../api.js';
import { card, el, failure, table } from '../components.js';

function linkCell(href) {
  if (!href) return el('span', { class: 'muted', text: '-' });
  const text = href.startsWith('/') ? href : href.replace(/^https?:\/\//, '');
  return el('a', { href, target: '_blank', rel: 'noopener', text });
}

export async function render(container) {
  try {
    const ui = await api.ui();
    const links = ui.links;
    const workbenchRows = links.workbench.map((row) => [row.label, linkCell(row.href), row.note || '-']);
    const serviceRows = links.services.map((row) => [
      row.label,
      linkCell(row.gateway),
      linkCell(row.proxy),
      linkCell(row.direct),
      row.note || '-',
    ]);
    container.replaceChildren(
      card(
        'Workbench UIs',
        table(['UI', 'Link', 'Notes'], workbenchRows, {
          defaultOrder: links.workbench.map((row) => row.label).join(' → '),
        }),
      ),
      card(
        'Framework UIs',
        table(['Framework', 'Gateway (phone)', 'Proxy (PC)', 'Direct (PC)', 'Notes'], serviceRows, {
          defaultOrder: 'framework link order',
        }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
