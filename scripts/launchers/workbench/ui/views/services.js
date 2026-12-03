import { api } from '../api.js';
import { badge, card, el, failure, serviceTone, table } from '../components.js';

export async function render(container) {
  try {
    const services = await api.services();
    container.replaceChildren(
      card(
        'Configured services',
        el(
          'p',
          { class: 'muted' },
          'Readiness is probed from each service endpoint. This view never starts or stops a process.',
        ),
        table(
          ['Service', 'Role', 'Port', 'Internal', 'State', 'PID'],
          services.map((service) => [
            service.label,
            service.role,
            String(service.port),
            service.internal_port === null ? '-' : String(service.internal_port),
            badge(service.ready ? 'ready' : service.listening ? 'listening' : 'down', serviceTone(service)),
            service.pid ? String(service.pid) : '-',
          ]),
        ),
      ),
      card(
        'Launchers',
        el('p', { class: 'muted', text: 'Use the existing batches for start and stop until the action layer lands.' }),
        el(
          'div',
          { class: 'grid' },
          ...['bat/browser/launch_test.bat', 'bat/browser/launch_kobold.bat', 'bat/browser/launch_sdcpp.bat'].map(
            (command) => el('code', { class: 'command', text: command }),
          ),
        ),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
