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

export async function render(container) {
  const status = el('p', { class: 'muted', text: 'Actions run against this workbench or the service that owns the model.' });
  const host = el('div');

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
    try {
      await load();
    } catch (error) {
      host.replaceChildren(failure(error));
    }
  };

  const load = async () => {
    const [services, states] = await Promise.all([api.services(), api.actions()]);
    const byId = new Map(states.map((state) => [state.id, state]));
    host.replaceChildren(
      table(
        ['Service', 'Role', 'Port', 'Internal', 'State', 'PID', 'Controls'],
        services.map((service) => [
          service.label,
          service.role,
          String(service.port),
          service.internal_port === null ? '-' : String(service.internal_port),
          badge(service.ready ? 'ready' : service.listening ? 'listening' : 'down', serviceTone(service)),
          service.pid ? String(service.pid) : '-',
          controls(service, byId.get(service.id), run),
        ]),
      ),
    );
  };

  try {
    await load();
    container.replaceChildren(
      card(
        'Configured services',
        el(
          'p',
          { class: 'muted' },
          'Start and stop only services this workbench started. Load and unload use the model route of the service that owns the model. A service started by a batch stays external and is never stopped here.',
        ),
        status,
        host,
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
