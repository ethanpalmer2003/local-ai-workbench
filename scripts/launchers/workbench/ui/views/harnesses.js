import { api } from '../api.js';
import { badge, el, failure, table } from '../components.js';

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '::1']);
const ACTION_LABELS = {
  start_local: 'Start local',
  start_nonlocal: 'Start nonlocal',
  stop: 'Stop',
  restart: 'Restart',
};

function phoneLink(row, host) {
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
      if (!payload.lan_bound) {
        parts.push(
          el('p', {
            class: 'error',
            text: 'Workbench is bound to loopback. Restart it with --host 0.0.0.0 to reach these gateways from the phone.',
          }),
        );
      } else if (local && payload.lan_ip) {
        parts.push(
          el('p', {
            class: 'muted',
            text: `On the phone open http://${payload.lan_ip}:${payload.workbench_port}/#harnesses, sign in with the workbench token, then open a harness.`,
          }),
        );
      }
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
          label,
          row.interface,
          phoneLink(row, host),
          status,
          row.note || '-',
          buttons.length ? el('div', { class: 'actions' }, ...buttons) : el('span', { class: 'muted', text: '-' }),
        ];
      });
      parts.push(
        table(['Harness', 'Interface', 'Phone address', 'Status', 'How it runs', ''], rows, {
          defaultOrder: 'configured harness order',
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
