import { api } from '../api.js';
import { badge, card, el, failure, resourceTable, serviceActionButtons, serviceTone, sortCell } from '../components.js';

const LINK_COLUMNS = ['Resource', 'LAN', 'Proxy', 'Direct', 'Status', 'Controls'];

function absoluteUrl(href, workbench) {
  if (!href) return '';
  if (!href.startsWith('/')) return href;
  const base = workbench?.lan_bound && workbench.lan_url ? workbench.lan_url : window.location.origin;
  return new URL(href, base).href;
}

function lanUrl(row, workbench) {
  const path = row.gateway || (String(row.href || '').startsWith('/') ? row.href : '');
  return path ? absoluteUrl(path, workbench) : '';
}

function linkAnchor(label, href) {
  if (!href) return el('span', { class: 'muted', text: '-' });
  return el('a', { href, title: href, target: '_blank', rel: 'noopener', text: label });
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
      const workbench = statusPayload.workbench || {};
      const links = [...ui.links.workbench, ...ui.links.services];
      const rows = links.map((row) => {
        const service = row.service ? services.get(row.service) : null;
        const state = row.service ? statesById.get(row.service) : null;
        const status = service
          ? sortCell(
              badge(service.ready ? 'ready' : service.listening ? 'listening' : 'not started', serviceTone(service)),
              service.ready ? 2 : service.listening ? 1 : 0,
            )
          : el('span', { class: 'muted', text: '-' });
        const controls =
          service && state ? serviceActionButtons(service, state, run) : el('span', { class: 'muted', text: '-' });
        const lan = lanUrl(row, workbench);
        const proxy = absoluteUrl(row.proxy, workbench);
        const direct = absoluteUrl(row.direct, workbench);
        return [
          sortCell(row.label, row.label),
          sortCell(linkAnchor('LAN', lan), lan),
          sortCell(linkAnchor('Proxy', proxy), proxy),
          sortCell(linkAnchor('Direct', direct), direct),
          status,
          controls,
        ];
      });
      holder.replaceChildren(resourceTable(rows, { columns: LINK_COLUMNS }));
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.replaceChildren(card('Links', holder, message));
  await load();
}
