import { api } from '../api.js';
import { badge, card, el, empty, failure, serviceTone, table } from '../components.js';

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

const GATEWAY_LINKS = {
  koboldcpp: ['Kobold Lite', '/gateway/koboldcpp/'],
  practice: ['Speech practice', '/gateway/practice/test/'],
  sdcpp: ['sd.cpp API', '/gateway/sdcpp/v1/models'],
  llamacpp: ['llama.cpp models', '/gateway/llamacpp/v1/models'],
};

function gatewayCell(service) {
  const link = GATEWAY_LINKS[service.id];
  return link ? el('a', { href: link[1], text: link[0] }) : el('span', { class: 'muted', text: '-' });
}

export async function render(container) {
  const host = el('div');
  const configHost = el('div');
  const selected = new Set();
  const startSelected = el('button', { type: 'button', text: 'Start selected (0)', disabled: '' });

  const syncStartSelected = () => {
    startSelected.textContent = `Start selected (${selected.size})`;
    startSelected.disabled = selected.size === 0;
  };

  const reload = async () => {
    try {
      await load();
    } catch (error) {
      host.replaceChildren(failure(error));
    }
  };

  const run = async (serviceId, action) => {
    status.textContent = `${action} ${serviceId}...`;
    status.dataset.tone = 'warning';
    try {
      await api.action(serviceId, action);
      status.textContent = `${action} ${serviceId}: done`;
      status.dataset.tone = 'success';
    } catch (error) {
      status.textContent = `${action} ${serviceId}: ${error instanceof Error ? error.message : String(error)}`;
      status.dataset.tone = 'error';
    }
    await reload();
  };

  const runStartMany = async () => {
    const ids = [...selected];
    if (!ids.length) return;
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
    }
    selected.clear();
    syncStartSelected();
    await reload();
  };

  startSelected.addEventListener('click', () => void runStartMany());

  const load = async () => {
    const [services, states] = await Promise.all([api.services(), api.actions()]);
    const byId = new Map(states.map((state) => [state.id, state]));
    for (const id of [...selected]) {
      const service = services.find((candidate) => candidate.id === id);
      if (!service || !selectable(service, byId.get(id))) selected.delete(id);
    }
    syncStartSelected();
    host.replaceChildren(
      table(
        ['', 'Service', 'State', 'PID', 'Controls'],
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
            box,
            service.label,
            badge(service.ready ? 'ready' : service.listening ? 'listening' : 'down', serviceTone(service)),
            service.pid ? String(service.pid) : '-',
            controls(service, state, run),
          ];
        }),
      ),
    );
    configHost.replaceChildren(
      table(
        ['Service', 'Role', 'Port', 'Internal', 'Load', 'Gateway'],
        services.map((service) => [
          service.label,
          service.role,
          String(service.port),
          service.internal_port === null ? '-' : String(service.internal_port),
          launchHint(service),
          gatewayCell(service),
        ]),
      ),
    );
  };

  try {
    await load();
    container.replaceChildren(
      card(
        'Live state',
        el('div', { class: 'toolbar' }, startSelected),
        host,
      ),
      card(
        'Configuration',
        configHost,
      ),
      card(
        'Not managed here',
        empty('KoboldCpp, Strata and the speech practice page start from their own launchers.'),
        el(
          'div',
          { class: 'grid' },
          ...['bat/browser/launch_kobold.bat', 'bat/browser/launch_sdcpp.bat', 'bat/browser/launch_test.bat'].map(
            (command) => el('code', { class: 'command', text: command }),
          ),
        ),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
