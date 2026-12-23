import { api } from '../api.js';
import { card, el, failure } from '../components.js';

function fitFrame(view) {
  const document = view.contentDocument;
  const body = document.body;
  const root = document?.documentElement;
  if (!body || !root) return;
  const height = Math.ceil(Math.max(body.scrollHeight, root.scrollHeight));
  if (height > 0 && view.style.height !== `${height}px`) view.style.height = `${height}px`;
}

function observeFrame(view) {
  fitFrame(view);
  const document = view.contentDocument;
  if (!document?.body || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(() => {
    if (!view.isConnected) {
      observer.disconnect();
      return;
    }
    fitFrame(view);
  });
  observer.observe(document.body);
  observer.observe(document.documentElement);
}

function frame(container, src, label) {
  const loading = el('span', { class: 'frame-loading', text: `Loading ${label}...` });
  const view = el('iframe', { class: 'frame', src, title: src });
  view.addEventListener('load', () => {
    loading.remove();
    observeFrame(view);
  });
  container.replaceChildren(el('div', { class: 'frame-wrap' }, loading, view));
}

async function renderFrame(container, routeKey, label) {
  try {
    const ui = await api.ui();
    frame(container, ui.routes[routeKey], label);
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

export const langPractice = {
  render: (container, _viewId, label) => renderFrame(container, 'practice', label),
};
export const practicePage = {
  render: (container, _viewId, label) => renderLink(container, label, 'practice_page'),
};
export const speechTest = {
  render: (container, _viewId, label) => renderFrame(container, 'speech_test', label),
};
export const ttsTest = {
  render: (container, _viewId, label) => renderFrame(container, 'tts_comparison', label),
};
export const llamaUi = { render: (container, _viewId, label) => renderLink(container, label, 'llama_ui') };
export const openWebUi = { render: (container, _viewId, label) => renderLink(container, label, 'open_webui') };
export const koboldLite = { render: (container, _viewId, label) => renderLink(container, label, 'kobold_lite') };
