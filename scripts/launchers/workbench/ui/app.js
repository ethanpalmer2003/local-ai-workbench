import { api } from './api.js';
import { init as initSettings } from './settings.js';
import * as benchmarks from './views/benchmarks.js';
import * as images from './views/images.js';
import * as logs from './views/logs.js';
import * as models from './views/models.js';
import * as overview from './views/overview.js';
import * as services from './views/services.js';
import * as video from './views/video.js';
import { langPractice, llamaUi, speechTest, ttsTest } from './views/tests.js';

/** @type {Record<string, { render: (container: HTMLElement) => unknown }>} */
const views = { overview, models, services, images, video, benchmarks, logs, langpractice: langPractice, speechtest: speechTest, ttstest: ttsTest, llamaui: llamaUi };
const tabs = [...document.querySelectorAll('#tabs button, #testtabs button')];
const view = document.getElementById('view');
const connection = document.getElementById('connection');
const refresh = document.getElementById('refresh');
const loadingbar = document.getElementById('loadingbar');

function currentView() {
  const name = location.hash.replace('#', '') || 'overview';
  return name in views ? name : 'overview';
}

function selectTab(name) {
  for (const tab of tabs) tab.setAttribute('aria-selected', String(tab.getAttribute('data-view') === name));
}

let renderSeq = 0;

async function render(name = currentView()) {
  const seq = ++renderSeq;
  selectTab(name);
  loadingbar.hidden = false;
  const loading = document.createElement('p');
  loading.className = 'muted';
  loading.textContent = 'Loading...';
  view.replaceChildren(loading);
  // Render into a detached holder and attach only if this render is still the current one.
  // Views fetch asynchronously, and a slow stale load must never overwrite the tab the user
  // has since chosen. The loading bar and placeholder acknowledge the switch immediately.
  const holder = document.createElement('div');
  await views[name].render(holder);
  if (seq !== renderSeq) return;
  view.replaceChildren(...holder.childNodes);
  loadingbar.hidden = true;
}

async function refreshConnection() {
  try {
    await api.health();
    connection.textContent = 'connected';
    connection.dataset.tone = 'success';
  } catch (error) {
    connection.textContent = 'offline';
    connection.dataset.tone = 'error';
    connection.title = error instanceof Error ? error.message : String(error);
  }
}

for (const tab of tabs) {
  tab.addEventListener('click', () => {
    location.hash = tab.getAttribute('data-view') ?? '';
  });
}
refresh.addEventListener('click', () => {
  void render();
  void refreshConnection();
});
window.addEventListener('hashchange', () => void render());

async function initialRender() {
  if (location.hash) return render();
  try {
    await api.status({ silent401: true });
    return render('overview');
  } catch {
    return render('langpractice');
  }
}

initSettings();
void initialRender();
void refreshConnection();
setInterval(refreshConnection, 10000);
