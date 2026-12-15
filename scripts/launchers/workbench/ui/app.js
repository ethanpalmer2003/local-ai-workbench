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

/** @type {{ id: string, label: string, group: 'main' | 'tests', render: (container: HTMLElement, viewId: string, label: string) => unknown }[]} */
const VIEWS = [
  { id: 'overview', label: 'Overview', group: 'main', render: overview.render },
  { id: 'models', label: 'Models', group: 'main', render: models.render },
  { id: 'services', label: 'Services', group: 'main', render: services.render },
  { id: 'images', label: 'Images', group: 'main', render: images.render },
  { id: 'video', label: 'Video', group: 'main', render: video.render },
  { id: 'benchmarks', label: 'Benchmarks', group: 'main', render: benchmarks.render },
  { id: 'logs', label: 'Logs', group: 'main', render: logs.render },
  { id: 'langpractice', label: 'Language practice', group: 'tests', render: langPractice.render },
  { id: 'speechtest', label: 'Speech test', group: 'tests', render: speechTest.render },
  { id: 'ttstest', label: 'TTS comparison', group: 'tests', render: ttsTest.render },
  { id: 'llamaui', label: 'Llama UI', group: 'tests', render: llamaUi.render },
];
const viewsById = new Map(VIEWS.map((view) => [view.id, view]));
const view = document.getElementById('view');
const connection = document.getElementById('connection');
const removeToken = document.getElementById('remove-token');
const refresh = document.getElementById('refresh');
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
  const name = location.hash.replace('#', '') || 'overview';
  return viewsById.has(name) ? name : 'overview';
}

function selectTab(name) {
  for (const tab of tabs) tab.setAttribute('aria-selected', String(tab.getAttribute('data-view') === name));
}

let renderSeq = 0;

async function render(name = currentView()) {
  const seq = ++renderSeq;
  const selected = viewsById.get(name) ?? viewsById.get('overview');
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

refresh.addEventListener('click', () => {
  void render();
  void refreshConnection();
});
removeToken.addEventListener('click', async (event) => {
  const button = event.currentTarget;
  if (!(button instanceof HTMLButtonElement)) return;
  button.disabled = true;
  try {
    await api.clearToken();
    connection.textContent = 'token removed';
    connection.dataset.tone = 'neutral';
    connection.title = 'Saved workbench token cleared from this browser';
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
    return render('overview');
  } catch {
    return render('langpractice');
  }
}

initSettings();
void initialRender();
void refreshConnection();
setInterval(refreshConnection, 10000);
