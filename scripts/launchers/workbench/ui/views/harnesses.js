import { api } from '../api.js';
import { actionButtons, badge, card, el, failure, inactiveFolder, resourceTable, sortCell } from '../components.js';

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '::1']);
const ACTION_LABELS = {
  start_local: 'Start local',
  start_nonlocal: 'Start nonlocal',
  stop: 'Stop',
  restart: 'Restart',
};

function localNetworkLink(row, host) {
  if (!row.browser) return el('span', { class: 'muted', text: 'PC console' });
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
      const entries = payload.harnesses.map((row) => {
        const active = row.active !== false;
        const actions = Array.isArray(row.actions) ? row.actions : [];
        const running = row.running ?? row.listening;
        const route = row.route ? ` (${row.route})` : '';
        const buttons = actions.map((action) => ({
          label: ACTION_LABELS[action] || action,
          action,
          onclick: () => void act(row.id, action),
        }));
        if (active) {
          buttons.push({
            label: ACTION_LABELS.restart,
            action: 'restart',
            disabled: !running,
            onclick: () => void act(row.id, 'restart'),
          });
        }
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
          cells: [
            sortCell(label, row.label),
            detail,
            localNetworkLink(row, host),
            sortCell(status, running),
            actionButtons(buttons),
          ],
        };
      });
      const rows = entries.filter((entry) => entry.active).map((entry) => entry.cells);
      const inactive = entries.filter((entry) => !entry.active).map((entry) => entry.cells);
      holder.replaceChildren(resourceTable(rows));
      if (inactive.length) holder.append(inactiveFolder(inactive));
    } catch (error) {
      holder.replaceChildren(failure(error));
    }
  };

  container.replaceChildren(card('Harnesses', holder, message));
  await load();
}
