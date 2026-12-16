import { api } from '../api.js';
import { badge, card, commandList, el, failure, serviceTone, sortCell, table } from '../components.js';

function controls(service, state, run) {
  if (!state) return el('span', { class: 'muted', text: 'external launcher' });
  const buttons = [];
  const allowed = new Set(state.actions);
  const add = (label, action) => {
    buttons.push(
      el('button', {
        type: 'button',
        text: label,
        'data-action': action,
        onclick: () => run(service.id, action),
      }),
    );
  };
  if (allowed.has('start') && !service.listening) add('Start', 'start');
  if (allowed.has('stop') && state.owned) add('Stop', 'stop');
  if (allowed.has('load') && service.listening) add('Load', 'load');
  if (allowed.has('unload') && service.listening) add('Unload', 'unload');
  return buttons.length ? el('div', { class: 'actions' }, ...buttons) : el('span', { class: 'muted', text: '-' });
}

function selectable(service, state) {
  return Boolean(state && state.actions.includes('start') && !service.listening);
}

function launchHint(service) {
  return service.launch
    ? el('code', { class: 'mono command', text: service.launch })
    : el('span', { class: 'muted', text: 'Start here' });
}

function gatewayCell(service, links) {
  const link = links[service.id];
  return link ? el('a', { href: link.href, text: link.label }) : el('span', { class: 'muted', text: '-' });
}

export async function render(container) {
  const host = el('div');
  const configHost = el('div');
  const selected = new Set();
  const startSelected = el('button', { type: 'button', text: 'Start selected (0)', disabled: '' });
  const status = el('span', { class: 'muted', text: '' });
  let busy = false;

  const setBusy = (value) => {
    busy = value;
    startSelected.disabled = value || selected.size === 0;
    for (const button of host.querySelectorAll('button')) button.disabled = value;
  };

  const syncStartSelected = () => {
    startSelected.textContent = `Start selected (${selected.size})`;
    startSelected.disabled = busy || selected.size === 0;
  };

  const reload = async () => {
    try {
      await load();
    } catch (error) {
      host.replaceChildren(failure(error));
    }
  };

  const run = async (serviceId, action) => {
    if (busy) return;
    setBusy(true);
    status.textContent = `${action} ${serviceId}...`;
    status.dataset.tone = 'warning';
    try {
      await api.action(serviceId, action);
      status.textContent = `${action} ${serviceId}: done`;
      status.dataset.tone = 'success';
    } catch (error) {
      status.textContent = `${action} ${serviceId}: ${error instanceof Error ? error.message : String(error)}`;
      status.dataset.tone = 'error';
    } finally {
      await reload();
      setBusy(false);
    }
  };

  const runStartMany = async () => {
    const ids = [...selected];
    if (!ids.length || busy) return;
    setBusy(true);
    status.textContent = `starting ${ids.join(', ')}...`;
    status.dataset.tone = 'warning';
    try {
      const payload = await api.startMany(ids);
      const failed = payload.results.filter((result) => result.error);
      const started = payload.results.length - failed.length;
      status.textContent = failed.length
        ? `start-many: ${started} started, ${failed.length} failed (${failed.map((result) => result.id).join(', ')})`
        : `start-many: ${started} started`;
      status.dataset.tone = failed.length ? 'error' : 'success';
    } catch (error) {
      status.textContent = `start-many: ${error instanceof Error ? error.message : String(error)}`;
      status.dataset.tone = 'error';
    } finally {
      selected.clear();
      syncStartSelected();
      await reload();
      setBusy(false);
    }
  };

  startSelected.addEventListener('click', () => void runStartMany());

  const load = async () => {
    const [services, states, ui] = await Promise.all([api.services(), api.actions(), api.ui()]);
    const byId = new Map(states.map((state) => [state.id, state]));
    for (const id of [...selected]) {
      const service = services.find((candidate) => candidate.id === id);
      if (!service || !selectable(service, byId.get(id))) selected.delete(id);
    }
    syncStartSelected();
    host.replaceChildren(
      table(
        ['Select', 'Service', 'State', 'PID', 'Controls'],
        services.map((service) => {
          const state = byId.get(service.id);
          const box = selectable(service, state)
            ? el('input', {
                type: 'checkbox',
                'aria-label': `Start ${service.label}`,
                checked: selected.has(service.id) ? '' : null,
                onchange: (event) => {
                  if (event.currentTarget.checked) selected.add(service.id);
                  else selected.delete(service.id);
                  syncStartSelected();
                },
              })
            : el('span', { class: 'muted', text: '-' });
          return [
            sortCell(box, service.label),
            service.label,
            badge(service.ready ? 'ready' : service.listening ? 'listening' : 'not ready', serviceTone(service)),
            sortCell(service.pid ? String(service.pid) : '-', service.pid ?? null),
            controls(service, state, run),
          ];
        }),
      ),
    );
    configHost.replaceChildren(
      table(
        ['Service', 'Role', 'Port', 'Internal port', 'Launch', 'Gateway'],
        services.map((service) => [
          service.label,
          service.role,
          sortCell(String(service.port), service.port),
          sortCell(
            service.internal_port === null ? '-' : String(service.internal_port),
            service.internal_port,
          ),
          launchHint(service),
          gatewayCell(service, ui.gateway_links),
        ]),
      ),
    );
    return ui;
  };

  try {
    const ui = await load();
    container.replaceChildren(
      card(
        'Live state',
        el('div', { class: 'toolbar' }, startSelected, status),
        host,
      ),
      card(
        'Configuration',
        configHost,
      ),
      card('Not managed here', el('p', { class: 'muted', text: 'Start these from their own launchers:' }), commandList(ui.commands.services)),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
