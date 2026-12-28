import { api } from './api.js';
import { init as initSettings, refresh as refreshSettings } from './settings.js';
import * as benchmarks from './views/benchmarks.js';
import * as evidence from './views/evidence.js';
import * as harnesses from './views/harnesses.js';
import * as images from './views/images.js';
import * as links from './views/links.js';
import * as models from './views/models.js';
import * as services from './views/services.js';
import { langPractice, speechTest, ttsTest } from './views/tests.js';

import { el, failure } from './components.js';

const RENDERERS = {
  services: services.render,
  harnesses: harnesses.render,
  links: links.render,
  models: models.render,
  evidence: evidence.render,
  benchmarks: benchmarks.render,
  langpractice: langPractice.render,
  fullstacktest: speechTest.render,
  ttstest: ttsTest.render,
  images: images.render,
};

let views = [];
let viewsById = new Map();
let viewGroups = [];
let defaultView = '';
let tabs = [];
const view = document.getElementById('view');
const connection = document.getElementById('connection');
const removeToken = document.getElementById('remove-token');
const refreshButton = document.getElementById('refresh-workbench');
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
  const navs = [document.getElementById('tabs'), document.getElementById('testtabs')];
  const anchor = navs[1] || navs[0];
  const buttons = [];
  viewGroups.forEach((group, index) => {
    let nav = navs[index];
    if (!nav && anchor) {
      nav = document.createElement('nav');
      nav.id = `view-group-${group.id}`;
      nav.setAttribute('aria-label', group.label || group.id);
      anchor.after(nav);
    }
    if (!nav) return;
    const label = group.label ? el('span', { class: 'muted', text: group.label }) : null;
    const entries = views.filter((item) => item.group === group.id).map(navButton);
    nav.replaceChildren(...(label ? [label] : []), ...entries);
    buttons.push(...entries);
  });
  return buttons;
}

async function loadChrome() {
  const ui = await api.ui();
  views = Array.isArray(ui.views) ? ui.views : [];
  viewGroups = Array.isArray(ui.view_groups) ? ui.view_groups : [];
  defaultView = ui.default_view || (views[0]?.id ?? '');
  viewsById = new Map(views.map((item) => [item.id, item]));
  tabs = buildTabs();
  return ui;
}

function currentView() {
  const name = location.hash.replace('#', '') || defaultView;
  return viewsById.has(name) ? name : defaultView;
}

function selectTab(name) {
  for (const tab of tabs) tab.setAttribute('aria-selected', String(tab.getAttribute('data-view') === name));
}

let renderSeq = 0;

async function render(name = currentView()) {
  if (!views.length) await loadChrome();
  const seq = ++renderSeq;
  const selected = viewsById.get(name) ?? viewsById.get(defaultView) ?? views[0];
  if (!selected) {
    loadingbar.hidden = true;
    view.replaceChildren(failure(new Error('No workbench views are configured.')));
    return;
  }
  selectTab(selected.id);
  loadingbar.hidden = false;
  const loading = document.createElement('p');
  loading.className = 'muted';
  loading.textContent = `Loading ${selected.label}...`;
  view.replaceChildren(loading);
  const renderer = RENDERERS[selected.id];
  if (!renderer) {
    loadingbar.hidden = true;
    view.replaceChildren(failure(new Error(`No renderer for view ${selected.id}.`)));
    return;
  }
  const holder = document.createElement('div');
  await renderer(holder, selected.id, selected.label);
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

async function refreshWorkbench() {
  if (!(refreshButton instanceof HTMLButtonElement)) return;
  refreshButton.disabled = true;
  try {
    api.refresh();
    await loadChrome();
    await refreshSettings();
    await refreshConnection();
    await render(currentView());
  } catch (error) {
    view.replaceChildren(failure(error));
  } finally {
    refreshButton.disabled = false;
  }
}

refreshButton?.addEventListener('click', () => void refreshWorkbench());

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
  try {
    await loadChrome();
  } catch (error) {
    view.replaceChildren(failure(error));
    return;
  }
  if (location.hash) return render();
  try {
    await api.status({ silent401: true });
  } catch {
    // The view renderer asks for the workbench token when status is unauthorized.
  }
  return render(defaultView);
}

initSettings();
void initialRender();
void refreshConnection();
