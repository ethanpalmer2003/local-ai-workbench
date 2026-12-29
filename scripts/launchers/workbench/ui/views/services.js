import { api } from '../api.js';
import {
  badge,
  card,
  el,
  failure,
  resourceTable,
  serviceActionButtons,
  serviceTone,
  sortCell,
  stat,
} from '../components.js';

function selectable(service, state) {
  return Boolean(state && state.actions.includes('start') && !service.listening);
}

export async function render(container) {
  const stats = el('section', { class: 'grid' });
  const host = el('div');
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
    const [statusPayload, states] = await Promise.all([api.status(), api.actions()]);
    const services = statusPayload.services;
    const up = services.filter((service) => service.ready).length;
    const installed = statusPayload.models.installed;
    const byId = new Map(states.map((state) => [state.id, state]));
    for (const id of [...selected]) {
      const service = services.find((candidate) => candidate.id === id);
      if (!service || !selectable(service, byId.get(id))) selected.delete(id);
    }
    syncStartSelected();
    stats.replaceChildren(
      stat('Services ready', `${up} / ${services.length}`, 'configured endpoints'),
      stat(
        'Models installed',
        `${installed} / ${statusPayload.models.total}`,
        `${statusPayload.models.total - installed} not installed`,
      ),
      stat('Workbench', statusPayload.workbench.platform),
    );
    const rows = services.map((service) => {
      const state = byId.get(service.id);
      const box = selectable(service, state)
        ? el('input', {
            type: 'checkbox',
            'aria-label': `Start ${service.id}`,
            checked: selected.has(service.id) ? '' : null,
            onchange: (event) => {
              if (event.currentTarget.checked) selected.add(service.id);
              else selected.delete(service.id);
              syncStartSelected();
            },
          })
        : el('span', { class: 'muted', text: '-' });
      const category = Array.isArray(service.category) ? service.category.join(', ') : service.category || '-';
      const detail = el(
        'div',
        {},
        el('div', { text: category }),
        service.launch ? el('span', { class: 'mono muted', text: service.launch }) : null,
      );
      const address = el(
        'span',
        {},
        `:${service.port}`,
        service.internal_port === null ? null : ` / ${service.internal_port}`,
        service.pid ? ` / pid ${service.pid}` : '',
      );
      const stateBadge = el(
        'div',
        { class: 'actions' },
        badge(service.ready ? 'ready' : 'not ready', serviceTone(service)),
        badge(service.listening ? 'listening' : 'stopped', service.listening ? 'success' : 'neutral'),
      );
      return [
        sortCell(el('span', { class: 'resource-name' }, box, el('span', { text: service.id })), service.id),
        detail,
        address,
        sortCell(stateBadge, service.ready ? 2 : service.listening ? 1 : 0),
        serviceActionButtons(service, state, run),
      ];
    });
    host.replaceChildren(resourceTable(rows));
  };

  try {
    await load();
    container.replaceChildren(stats, card('Services', el('div', { class: 'toolbar' }, startSelected, status), host));
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
