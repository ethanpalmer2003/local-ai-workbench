import { api } from './api.js';
import { init as initSettings } from './settings.js';
import * as benchmarks from './views/benchmarks.js';
import * as evidence from './views/evidence.js';
import * as harnesses from './views/harnesses.js';
import * as images from './views/images.js';
import * as links from './views/links.js';
import * as models from './views/models.js';
import * as services from './views/services.js';
import { koboldLite, langPractice, llamaUi, openWebUi, practicePage, speechTest, ttsTest } from './views/tests.js';

/** @type {{ id: string, label: string, group: 'main' | 'tests', render: (container: HTMLElement, viewId: string, label: string) => unknown }[]} */
const VIEWS = [
  { id: 'services', label: 'Services', group: 'main', render: services.render },
  { id: 'harnesses', label: 'Harnesses', group: 'main', render: harnesses.render },
  { id: 'links', label: 'Links', group: 'main', render: links.render },
  { id: 'models', label: 'Models', group: 'main', render: models.render },
  { id: 'evidence', label: 'Evidence', group: 'main', render: evidence.render },
  { id: 'benchmarks', label: 'Benchmarks', group: 'main', render: benchmarks.render },
  { id: 'langpractice', label: 'Language practice', group: 'tests', render: langPractice.render },
  { id: 'practicepage', label: 'Language practice page', group: 'tests', render: practicePage.render },
  { id: 'fullstacktest', label: 'Full stack test', group: 'tests', render: speechTest.render },
  { id: 'ttstest', label: 'Compare voices and models', group: 'tests', render: ttsTest.render },
  { id: 'images', label: 'Images', group: 'tests', render: images.render },
  { id: 'llamaui', label: 'Llama UI', group: 'tests', render: llamaUi.render },
  { id: 'openwebui', label: 'Open WebUI', group: 'tests', render: openWebUi.render },
  { id: 'koboldlite', label: 'Kobold Lite', group: 'tests', render: koboldLite.render },
];
const viewsById = new Map(VIEWS.map((view) => [view.id, view]));
const view = document.getElementById('view');
const connection = document.getElementById('connection');
const removeToken = document.getElementById('remove-token');
const loadingbar = document.getElementById('loadingbar');

function navButton(item) {
  const button = document.createElement('button');
  button.type = 'button';
  button.dataset.view = item.id;
  button.textContent = item.label;
  button.addEventListener('click', () => {
    location.hash = item.id;
  });
  return button;
}

function buildTabs() {
  const mainNav = document.getElementById('tabs');
  const testNav = document.getElementById('testtabs');
  const main = VIEWS.filter((item) => item.group === 'main');
  const tests = VIEWS.filter((item) => item.group === 'tests');
  mainNav.replaceChildren(...main.map(navButton));
  const label = document.createElement('span');
  label.className = 'muted';
  label.textContent = 'Tests';
  testNav.replaceChildren(label, ...tests.map(navButton));
  return [...mainNav.children, ...testNav.querySelectorAll('button')];
}

const tabs = buildTabs();

function currentView() {
  const name = location.hash.replace('#', '') || 'services';
  return viewsById.has(name) ? name : 'services';
}

function selectTab(name) {
  for (const tab of tabs) tab.setAttribute('aria-selected', String(tab.getAttribute('data-view') === name));
}

let renderSeq = 0;

async function render(name = currentView()) {
  const seq = ++renderSeq;
  const selected = viewsById.get(name) ?? viewsById.get('services');
  selectTab(name);
  loadingbar.hidden = false;
  const loading = document.createElement('p');
  loading.className = 'muted';
  loading.textContent = `Loading ${selected.label}...`;
  view.replaceChildren(loading);
  const holder = document.createElement('div');
  await selected.render(holder, selected.id, selected.label);
  if (seq !== renderSeq) return;
  view.replaceChildren(...holder.childNodes);
  loadingbar.hidden = true;
}

async function refreshConnection() {
  const gpuMemory = document.getElementById('gpu-memory');
  try {
    const status = await api.status({ silent401: true });
    connection.textContent = 'connected';
    connection.dataset.tone = 'success';
    const gpu = status.gpu;
    if (gpuMemory) {
      gpuMemory.textContent = gpu
        ? `GPU ${(gpu.used_mb / 1024).toFixed(1)} GiB used${gpu.available_mb === null || gpu.available_mb === undefined ? '' : ` · ${(gpu.available_mb / 1024).toFixed(1)} GiB free`}`
        : 'GPU unavailable';
      gpuMemory.title = gpu ? `Adapter ${gpu.adapter_id ?? 'unknown'}` : '';
    }
  } catch (error) {
    connection.textContent = 'not connected';
    connection.dataset.tone = 'error';
    connection.title = error instanceof Error ? error.message : String(error);
    if (gpuMemory) gpuMemory.textContent = 'GPU unavailable';
  }
}

removeToken.addEventListener('click', async (event) => {
  const button = event.currentTarget;
  if (!(button instanceof HTMLButtonElement)) return;
  button.disabled = true;
  try {
    await api.clearToken();
    location.reload();
  } catch (error) {
    connection.textContent = 'token clear failed';
    connection.dataset.tone = 'error';
    connection.title = error instanceof Error ? error.message : String(error);
  } finally {
    button.disabled = false;
  }
});
window.addEventListener('hashchange', () => void render());

async function initialRender() {
  if (location.hash) return render();
  try {
    await api.status({ silent401: true });
    return render('services');
  } catch {
    return render('langpractice');
  }
}

initSettings();
void initialRender();
void refreshConnection();
setInterval(refreshConnection, 10000);
