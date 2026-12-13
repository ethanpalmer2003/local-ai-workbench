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

export async function render(container) {
  const status = el('p', { class: 'muted', text: 'Actions run against this workbench or the service that owns the model.' });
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
        ['Service', 'Role', 'Port', 'Internal', 'Load'],
        services.map((service) => [
          service.label,
          service.role,
          String(service.port),
          service.internal_port === null ? '-' : String(service.internal_port),
          launchHint(service),
        ]),
      ),
    );
  };

  try {
    await load();
    container.replaceChildren(
      card(
        'Live state',
        el(
          'p',
          { class: 'muted' },
          'Nothing is loaded until you start it. Tick services and start them together, or use a per-service button. Start and stop only apply to services this workbench started. Load and unload use the model route of the service that owns the model. A service started by a batch stays external and is never stopped here.',
        ),
        status,
        el('div', { class: 'toolbar' }, startSelected),
        host,
      ),
      card(
        'Configuration',
        el('p', { class: 'muted', text: 'Ports, roles and load routes. These rarely change, so this card is cached far longer than live state.' }),
        configHost,
      ),
      card(
        'Phone gateway',
        el(
          'p',
          { class: 'muted' },
          'Same-origin links through this server token gate. Backends stay on loopback; this page is the only thing a phone needs to reach.',
        ),
        el(
          'div',
          { class: 'grid' },
          ...[
            ['Kobold Lite', '/gateway/koboldcpp/'],
            ['Speech practice', '/gateway/practice/test/'],
            ['sd.cpp API', '/gateway/sdcpp/v1/models'],
            ['llama.cpp models', '/gateway/llamacpp/v1/models'],
          ].map(([label, href]) => el('a', { class: 'command', href, text: label })),
        ),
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
