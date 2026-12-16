import { api } from '../api.js';
import { card, el, failure, modelText } from '../components.js';
import * as videoView from './video.js';

export async function render(container, viewId) {
  const root = el('div', { class: 'not-in-use' });
  const codingHost = el('div');
  container.replaceChildren(root);
  await videoView.render(root, 'video');

  let busy = false;
  let note = '';
  let coding = null;
  let services = [];
  let states = [];

  const drawCoding = () => {
    if (!coding) {
      codingHost.replaceChildren(
        card('Coding LLM', el('p', { class: 'muted', text: 'Coding LLM is not configured.' })),
      );
      return;
    }
    const service = services.find((item) => item.id === coding.service_id);
    const state = states.find((item) => item.id === coding.service_id);
    const actions = state?.actions || [];
    const status = !service ? 'unknown' : service.ready ? 'ready' : service.listening ? 'listening' : 'not ready';
    const start = el('button', {
      type: 'button',
      text: 'Start',
      disabled: busy || !actions.includes('start') ? '' : null,
      onclick: () => void run('start'),
    });
    const stop = el('button', {
      type: 'button',
      text: 'Stop',
      disabled: busy || !actions.includes('stop') || !state?.owned ? '' : null,
      onclick: () => void run('stop'),
    });
    codingHost.replaceChildren(
      card(
        coding.title || 'Coding LLM',
        el('p', { class: 'muted', text: modelText(coding.model, coding.framework) }),
        el('p', { class: 'muted', text: `Status: ${status}` }),
        el('div', { class: 'actions' }, start, stop),
        note ? el('p', { class: 'muted', role: 'status', text: note }) : null,
      ),
    );
  };

  const reloadCoding = async () => {
    const [serviceRows, stateRows, ui] = await Promise.all([api.services(), api.actions(), api.ui()]);
    services = serviceRows;
    states = stateRows;
    coding = ui.coding || null;
    drawCoding();
  };

  const run = async (action) => {
    if (busy || !coding) return;
    const serviceId = coding.service_id;
    busy = true;
    note = `${action} ${serviceId}...`;
    drawCoding();
    try {
      await api.action(serviceId, action);
      note = `${action} ${serviceId}: done`;
    } catch (error) {
      note = `${action} ${serviceId}: ${error instanceof Error ? error.message : String(error)}`;
    } finally {
      busy = false;
      try {
        await reloadCoding();
      } catch (error) {
        codingHost.replaceChildren(failure(error));
      }
    }
  };

  root.append(codingHost);
  try {
    await reloadCoding();
  } catch (error) {
    codingHost.replaceChildren(failure(error));
  }
}
