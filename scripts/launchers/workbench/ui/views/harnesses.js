import { api } from '../api.js';
import { badge, el, failure, sortCell, table } from '../components.js';

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '::1']);
const ACTION_LABELS = {
  start_local: 'Start local',
  start_nonlocal: 'Start nonlocal',
  stop: 'Stop',
  restart: 'Restart',
};

function localNetworkLink(row, host) {
  if (!row.browser) return el('span', { class: 'muted', text: '-' });
  const href = `${location.protocol}//${host}:${row.gateway_port}${row.path || '/'}`;
  return el('a', {
    href,
    target: '_blank',
    rel: 'noopener',
    text: `${location.protocol}//${host}:${row.gateway_port}/`,
  });
}

export async function render(container) {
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
      const local = LOCAL_HOSTS.has(location.hostname);
      const host = payload.lan_bound
        ? local
          ? payload.lan_ip || location.hostname
          : location.hostname
        : location.hostname;
      const parts = [];
      const rows = payload.harnesses.map((row) => {
        const actions = Array.isArray(row.actions) ? row.actions : [];
        const running = row.running ?? row.listening;
        const route = row.route ? ` (${row.route})` : '';
        const buttons = actions.map((action) =>
          el('button', {
            type: 'button',
            text: ACTION_LABELS[action] || action,
            onclick: () => void act(row.id, action),
          }),
        );
        const restart = el('button', {
          type: 'button',
          text: ACTION_LABELS.restart,
          onclick: () => void act(row.id, 'restart'),
        });
        restart.disabled = !running;
        buttons.push(restart);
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
          ...defaultRoutes.flatMap((route) => [' ', badge(`default ${route}`, 'neutral')]),
        );
        return [
          sortCell(label, row.label),
          row.interface,
          localNetworkLink(row, host),
          status,
          row.note || '-',
          buttons.length ? el('div', { class: 'actions' }, ...buttons) : el('span', { class: 'muted', text: '-' }),
        ];
      });
      parts.push(
        table(['Harness', 'Interface', 'Local network address', 'Status', 'How it runs', ''], rows, {
          defaultSort: { column: 0, direction: 'asc' },
        }),
      );
      holder.replaceChildren(...parts);
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.append(holder, message);
  await load();
}
