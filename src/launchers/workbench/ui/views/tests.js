import { api } from '../api.js';
import { card, el, failure } from '../components.js';

function fitFrame(view) {
  const document = view.contentDocument;
  if (!document) return;
  const body = document.body;
  const root = document.documentElement;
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
  const ready = new Promise((resolve) => {
    let settled = false;
    let timer = 0;
    const finish = () => {
      if (settled) return;
      settled = true;
      window.removeEventListener('message', onMessage);
      window.clearTimeout(timer);
      loading.remove();
      observeFrame(view);
      resolve(undefined);
    };
    const onMessage = (event) => {
      if (event.source !== view.contentWindow || event.origin !== location.origin) return;
      if (event.data?.type !== 'speech-display-ready') return;
      finish();
    };
    window.addEventListener('message', onMessage);
    timer = window.setTimeout(finish, 15000);
  });
  container.replaceChildren(el('div', { class: 'frame-wrap' }, loading, view));
  return ready;
}

async function renderFrame(container, routeKey, label) {
  const holder = el('div');
  container.replaceChildren(card(label, holder));
  try {
    const ui = await api.ui();
    const route = ui.routes[routeKey];
    await frame(holder, `${route}?embed=workbench`, label);
  } catch (error) {
    holder.replaceChildren(failure(error));
  }
}

export const speech = {
  render: (container, viewId, label) => renderFrame(container, viewId, label),
};
