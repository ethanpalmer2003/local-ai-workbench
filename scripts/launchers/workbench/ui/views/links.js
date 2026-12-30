import { api } from '../api.js';
import { badge, card, el, failure, resourceTable, serviceActionButtons, serviceTone, sortCell } from '../components.js';

function linkCell(href) {
  if (!href) return el('span', { class: 'muted', text: '-' });
  const text = href.startsWith('/') ? href : href.replace(/^https?:\/\//, '');
  return el('a', { href, target: '_blank', rel: 'noopener', text });
}

function addressCell(entries) {
  const rows = entries
    .filter(([, href]) => href)
    .map(([label, href]) =>
      el('div', { class: 'link-row' }, el('span', { class: 'muted', text: `${label} ` }), linkCell(href)),
    );
  return rows.length ? el('div', { class: 'link-list' }, ...rows) : el('span', { class: 'muted', text: '-' });
}

export async function render(container) {
  const holder = el('div');
  const message = el('p', { class: 'muted', text: '' });

  const run = async (serviceId, action) => {
    message.textContent = `${action} ${serviceId}...`;
    try {
      await api.action(serviceId, action);
      message.textContent = `${action} ${serviceId}: done`;
    } catch (error) {
      message.textContent = `${action} ${serviceId}: ${error instanceof Error ? error.message : String(error)}`;
    }
    await load();
  };

  const load = async () => {
    try {
      const [ui, statusPayload, states] = await Promise.all([api.ui(), api.status(), api.actions()]);
      const services = new Map(statusPayload.services.map((row) => [row.id, row]));
      const statesById = new Map(states.map((row) => [row.id, row]));
      const gatewayLabel = statusPayload.workbench?.lan_bound ? 'Gateway (LAN)' : 'Gateway (PC)';
      const links = [
        ...ui.links.workbench.map((row) => ({ ...row, kind: 'Workbench UIs' })),
        ...ui.links.services.map((row) => ({ ...row, kind: 'Framework UIs' })),
      ];
      const rows = links.map((row) => {
        const service = row.service ? services.get(row.service) : null;
        const state = row.service ? statesById.get(row.service) : null;
        const detail = el(
          'div',
          {},
          el('div', { text: row.kind }),
          row.note ? el('span', { class: 'muted', text: row.note }) : null,
        );
        const address =
          row.kind === 'Framework UIs' || row.gateway || row.proxy || row.direct
            ? addressCell([
                [gatewayLabel, row.gateway],
                ['Proxy (PC)', row.proxy],
                ['Direct (PC)', row.direct],
              ])
            : addressCell([['Open', row.href]]);
        const status = service
          ? sortCell(
              badge(service.ready ? 'ready' : service.listening ? 'listening' : 'not started', serviceTone(service)),
              service.ready ? 2 : service.listening ? 1 : 0,
            )
          : el('span', { class: 'muted', text: '-' });
        const controls =
          service && state
            ? serviceActionButtons(service, state, run, { load: false })
            : el('span', { class: 'muted', text: 'external launcher' });
        return [sortCell(row.label, row.label), detail, address, status, controls];
      });
      holder.replaceChildren(resourceTable(rows));
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.replaceChildren(card('Links', holder, message));
  await load();
}
