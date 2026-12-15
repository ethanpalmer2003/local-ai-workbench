import { api } from '../api.js';
import { card, el, failure } from '../components.js';

function frame(container, src) {
  const loading = el('span', { class: 'frame-loading', text: 'Loading...' });
  const view = el('iframe', { class: 'frame', src, title: src });
  view.addEventListener('load', () => loading.remove());
  container.replaceChildren(el('div', { class: 'frame-wrap' }, loading, view));
}

async function renderFrame(container, routeKey) {
  try {
    const ui = await api.ui();
    frame(container, ui.routes[routeKey]);
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}

async function renderLink(container, label, routeKey) {
  try {
    const ui = await api.ui();
    container.replaceChildren(
      card(
        label,
        el(
          'p',
          {},
          el('a', {
            href: ui.routes[routeKey],
            target: '_blank',
            rel: 'noopener',
            text: `Open ${label} in a new tab`,
          }),
        ),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}

export const langPractice = { render: (container) => renderFrame(container, 'practice') };
export const speechTest = { render: (container) => renderFrame(container, 'speech_test') };
export const ttsTest = { render: (container) => renderFrame(container, 'tts_comparison') };
export const llamaUi = { render: (container, _viewId, label) => renderLink(container, label, 'llama_ui') };
