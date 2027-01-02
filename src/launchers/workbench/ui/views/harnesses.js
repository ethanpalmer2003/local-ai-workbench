import { api } from '../api.js';
import { actionButtons, badge, card, el, failure, resourceRows, sortCell } from '../components.js';

const ACTION_LABELS = {
  'start-local': 'Start local',
  'start-nonlocal': 'Start nonlocal',
  stop: 'Stop',
  restart: 'Restart',
};
const ACTION_ORDER = ['start-local', 'start-nonlocal', 'stop', 'restart'];
const HARNESS_COLUMNS = [
  'Resource',
  'Detail',
  'Address',
  'Status',
  ...ACTION_ORDER.map((action) => ACTION_LABELS[action]),
];

function localNetworkLinks(row, payload) {
  if (!row.browser) return el('span', { class: 'muted', text: 'PC console' });
  const port = row.gateway_port;
  const path = row.path || '/';
  const localUrl = `${location.protocol}//localhost:${port}${path}`;
  const links = [el('a', { href: localUrl, title: localUrl, target: '_blank', rel: 'noopener', text: 'link' })];
  if (payload.lan_bound && payload.lan_ip) {
    const lanUrl = `${location.protocol}//${payload.lan_ip}:${port}${path}`;
    links.push(el('a', { href: lanUrl, title: lanUrl, target: '_blank', rel: 'noopener', text: 'link' }));
  } else {
    links.push(el('span', { class: 'muted', text: 'LAN off' }));
  }
  return el('div', { class: 'link-pair' }, ...links);
}

export async function render(container, _id, label) {
  const holder = el('div');
  const message = el('p', { class: 'muted', text: '' });

  const act = async (id, action) => {
    const label = ACTION_LABELS[action] || action;
    message.textContent = `${label} ${id}...`;
    try {
      await api.harnessAction(id, action);
      message.textContent = `${label} ${id}: done`;
    } catch (error) {
      message.textContent = `${label} ${id}: ${error instanceof Error ? error.message : String(error)}`;
    }
    await load();
  };

  const load = async () => {
    try {
      const payload = await api.harnesses();
      const entries = payload.harnesses.map((row) => {
        const active = row.active !== false;
        const actions = new Set(Array.isArray(row.actions) ? row.actions : []);
        const running = row.running ?? row.listening;
        const route = row.route ? ` (${row.route})` : '';
        const actionCell = (action) => {
          const available = actions.has(action) || (action === 'restart' && active);
          if (!available) return el('span', { class: 'muted', text: '-' });
          return actionButtons([
            {
              label: ACTION_LABELS[action] || action,
              action,
              disabled: action === 'restart' && !running,
              onclick: () => void act(row.id, action),
            },
          ]);
        };
        const status = row.browser
          ? badge(
              running ? `running${route}${row.managed ? ' (workbench)' : ''}` : 'not started',
              running ? 'success' : 'neutral',
            )
          : badge(running ? `running${route} on PC` : 'not started', running ? 'success' : 'neutral');
        const defaultRoutes = Array.isArray(row.default_routes) ? row.default_routes : [];
        const label = el(
          'span',
          {},
          row.label,
          ...defaultRoutes.flatMap((routeName) => [' ', badge(`default ${routeName}`, 'neutral')]),
        );
        const detail = el(
          'div',
          {},
          el('div', { text: row.interface }),
          row.note ? el('span', { class: 'muted', text: row.note }) : null,
        );
        return {
          active,
          running: Boolean(running),
          cells: [
            sortCell(label, row.label),
            detail,
            localNetworkLinks(row, payload),
            sortCell(status, running),
            ...ACTION_ORDER.map(actionCell),
          ],
        };
      });
      resourceRows(holder, entries, HARNESS_COLUMNS);
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.replaceChildren(card(label, holder, message));
  await load();
}
