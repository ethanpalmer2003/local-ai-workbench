import { api } from '../api.js';
import { card, clipCell, el, failure, frameworkStatus, resourceTable, sortCell, toggleButton } from '../components.js';

const LINK_COLUMNS = ['name', 'lan', 'proxy', 'direct', 'fw'];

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
        const status = frameworkStatus(service, state);
        const framework =
          service && state
            ? sortCell(
                toggleButton(status.text, status.active, status.active ? 'Stop framework' : 'Start framework', () =>
                  run(service.id, status.active ? 'stop' : 'start'),
                ),
                status.rank,
              )
            : el('span', { class: 'muted', text: '-' });
        const lan = lanUrl(row, workbench);
        const proxy = absoluteUrl(row.proxy, workbench);
        const direct = absoluteUrl(row.direct, workbench);
        return [
          sortCell(clipCell(row.label), row.label),
          sortCell(linkAnchor('LAN', lan), lan),
          sortCell(linkAnchor('Proxy', proxy), proxy),
          sortCell(linkAnchor('Direct', direct), direct),
          framework,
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
