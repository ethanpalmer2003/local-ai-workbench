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
  const holder = el('div');
  container.replaceChildren(card(label, holder));
  try {
    const ui = await api.ui();
    const route = ui.routes[routeKey];
    frame(holder, `${route}?embed=workbench`, label);
  } catch (error) {
    holder.replaceChildren(failure(error));
  }
}

export const practice = {
  render: (container, _viewId, label) => renderFrame(container, 'practice', label),
};
export const speechTest = {
  render: (container, _viewId, label) => renderFrame(container, 'fullstacktest', label),
};
export const comparison = {
  render: (container, _viewId, label) => renderFrame(container, 'comparison', label),
};
