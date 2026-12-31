import { api } from './api.js';
import { init as initSettings, refresh as refreshSettings, syncStatus as syncRuntimeStatus } from './settings.js';
import * as docs from './views/docs.js';
import * as evidence from './views/evidence.js';
import * as harnesses from './views/harnesses.js';
import * as images from './views/images.js';
import * as links from './views/links.js';
import * as models from './views/models.js';
import * as review from './views/review.js';
import { practice as practiceView, speechTest, comparison as comparisonView } from './views/tests.js';
import * as taxonomy from './views/taxonomy.js';

import { bytes, clearErrors, el, failure, reportError, setMemoryUnit, setPageQuery } from './components.js';

const RENDERERS = {
  harnesses: harnesses.render,
  links: links.render,
  models: models.render,
  evidence: evidence.render,
  docs: docs.render,
  review: review.render,
  practice: practiceView.render,
  fullstacktest: speechTest.render,
  comparison: comparisonView.render,
  images: images.render,
  taxonomy: taxonomy.render,
};

let views = [];
let viewsById = new Map();
let viewGroups = [];
let defaultView = '';
let tabs = [];
const view = document.getElementById('view');
const pageSearch = document.getElementById('page-search');
const modelsInstalled = document.getElementById('models-installed');
const workbenchPlatform = document.getElementById('workbench-platform');
const lanStatus = document.getElementById('lan-status');
const listenerCount = document.getElementById('listener-count');
const addToken = document.getElementById('add-token');
const removeToken = document.getElementById('remove-token');
const tokenConfirm = document.getElementById('token-confirm');
const tokenConfirmCancel = document.getElementById('token-confirm-cancel');
const tokenConfirmRemove = document.getElementById('token-confirm-remove');
const refreshButton = document.getElementById('refresh-workbench');
const loadingbar = document.getElementById('loadingbar');
const memoryUnitButton = document.getElementById('memory-unit-toggle');
let memoryUnit = 'GiB';
if (pageSearch) pageSearch.addEventListener('input', () => setPageQuery(pageSearch.value));

function syncMemoryUnitButton() {
  if (!(memoryUnitButton instanceof HTMLButtonElement)) return;
  memoryUnitButton.textContent = memoryUnit;
  memoryUnitButton.title = `Memory unit: ${memoryUnit}`;
}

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
  const navs = [
    document.getElementById('tabs'),
    document.getElementById('datatabs'),
    document.getElementById('testtabs'),
  ];
  const anchor = navs[2] || navs[1] || navs[0];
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
    const groupViews = views.filter((item) => item.group === group.id && !item.topbar);
    const entries = groupViews.map(navButton);
    const duplicate = groupViews.some((item) => item.label === group.label);
    const label = group.label && !duplicate ? el('span', { class: 'muted', text: group.label }) : null;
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
  memoryUnit = ui.memory_unit === 'GB' ? 'GB' : 'GiB';
  setMemoryUnit(memoryUnit);
  syncMemoryUnitButton();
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
    view.replaceChildren(failure(new Error('No workbench views')));
    return;
  }
  selectTab(selected.id);
  if (pageSearch) pageSearch.value = '';
  setPageQuery('');
  loadingbar.hidden = false;
  const loading = document.createElement('p');
  loading.className = 'muted';
  loading.textContent = `Loading ${selected.label}...`;
  view.replaceChildren(loading);
  const renderer = RENDERERS[selected.id];
  if (!renderer) {
    loadingbar.hidden = true;
    view.replaceChildren(failure(new Error(`No renderer: ${selected.id}`)));
    return;
  }
  const holder = document.createElement('div');
  await renderer(holder, selected.id, selected.label);
  if (seq !== renderSeq) return;
  view.replaceChildren(...holder.childNodes);
  loadingbar.hidden = true;
}

function memorySummary(name, used, total, free) {
  if (total === null || total === undefined) return `${name} unavailable`;
  const parts = [used, total].filter((value) => value !== null && value !== undefined).map((value) => bytes(value));
  return `${name} ${parts.join(' / ')} used${free === null || free === undefined ? '' : ` · ${bytes(free)} free`}`;
}

async function refreshConnection() {
  const gpuMemory = document.getElementById('gpu-memory');
  const ramMemory = document.getElementById('ram-memory');
  try {
    const status = await api.status({ silent401: true });
    const serviceRows = Array.isArray(status.services)
      ? [...status.services].sort((left, right) => String(left.id).localeCompare(String(right.id)))
      : [];
    const modelCounts = status.models || {};
    if (modelsInstalled) {
      modelsInstalled.textContent = `Models installed ${modelCounts.installed ?? 0}/${modelCounts.total ?? 0}`;
      modelsInstalled.title = `Models installed: ${modelCounts.installed ?? 0} of ${modelCounts.total ?? 0}`;
    }
    if (workbenchPlatform) {
      workbenchPlatform.textContent = status.workbench?.platform || 'Workbench';
      workbenchPlatform.title = status.workbench?.platform
        ? `Workbench ${status.workbench.platform}`
        : 'Workbench platform';
    }
    const workbench = status.workbench || {};
    if (lanStatus) {
      if (workbench.lan_bound) {
        const address = `${workbench.lan_ip || workbench.bind_host}:${workbench.port}`;
        const publicText = (workbench.public_routes || []).join(', ');
        lanStatus.textContent = publicText ? `LAN ${address} (public ${publicText})` : `LAN ${address}`;
        lanStatus.title = `LAN ${workbench.bind_host}:${workbench.port}; public ${publicText || 'none'}; gateways token-gated`;
      } else {
        lanStatus.textContent = 'LAN off';
        lanStatus.title = `Loopback only ${workbench.host || '127.0.0.1'}:${workbench.port || 5099}`;
      }
    }
    const listeners = [
      ...(status.workbench?.port
        ? [{ id: 'workbench', port: status.workbench.port, ready: true, listening: true }]
        : []),
      ...serviceRows,
    ];
    const inactiveListeners = listeners.filter((service) => !(service.ready || service.listening));
    const activeListeners = listeners.length - inactiveListeners.length;
    if (listenerCount) {
      listenerCount.textContent = `Listeners ${activeListeners}/${listeners.length}`;
      listenerCount.title = inactiveListeners.length
        ? `Active service listeners: ${activeListeners} of ${listeners.length}; not listening: ${inactiveListeners.map((service) => service.id).join(', ')}`
        : `Active service listeners: ${activeListeners} of ${listeners.length}`;
    }
    syncRuntimeStatus(status);
    const gpu = status.gpu;
    if (gpuMemory) {
      gpuMemory.textContent = gpu
        ? memorySummary(
            'GPU',
            gpu.used_mb * 1024 ** 2,
            gpu.total_mb === null || gpu.total_mb === undefined ? null : gpu.total_mb * 1024 ** 2,
            gpu.available_mb === null || gpu.available_mb === undefined ? null : gpu.available_mb * 1024 ** 2,
          )
        : 'GPU unavailable';
      gpuMemory.title = gpu ? `Adapter ${gpu.adapter_id ?? 'unknown'}` : '';
    }
    const ram = status.ram;
    if (ramMemory) {
      ramMemory.textContent = ram
        ? memorySummary('RAM', ram.used_bytes, ram.total_bytes, ram.available_bytes)
        : 'RAM unavailable';
      ramMemory.title = ram ? `RAM total ${bytes(ram.total_bytes)}` : '';
    }
  } catch (error) {
    reportError(error, 'connection');
    if (listenerCount) listenerCount.textContent = 'Listeners unavailable';
    if (modelsInstalled) modelsInstalled.textContent = 'Models unavailable';
    if (workbenchPlatform) workbenchPlatform.textContent = 'Workbench unavailable';
    if (lanStatus) lanStatus.textContent = 'LAN unavailable';
    if (gpuMemory) gpuMemory.textContent = 'GPU unavailable';
    if (ramMemory) ramMemory.textContent = 'RAM unavailable';
  }
}

async function refreshWorkbench() {
  if (!(refreshButton instanceof HTMLButtonElement)) return;
  refreshButton.disabled = true;
  clearErrors();
  try {
    api.refresh();
    await loadChrome();
    await refreshSettings();
    await refreshConnection();
    await render(currentView());
  } catch (error) {
    reportError(error, 'refresh');
    view.replaceChildren(failure(error));
  } finally {
    refreshButton.disabled = false;
  }
}

refreshButton?.addEventListener('click', () => void refreshWorkbench());
async function toggleMemoryUnit() {
  if (!(memoryUnitButton instanceof HTMLButtonElement)) return;
  const next = memoryUnit === 'GiB' ? 'GB' : 'GiB';
  memoryUnitButton.disabled = true;
  try {
    const result = await api.setMemoryUnit(next);
    memoryUnit = result.unit === 'GB' ? 'GB' : 'GiB';
    setMemoryUnit(memoryUnit);
    syncMemoryUnitButton();
    await refreshConnection();
    await render(currentView());
  } catch (error) {
    reportError(error, 'memory unit');
    memoryUnitButton.title = error instanceof Error ? error.message : String(error);
  } finally {
    memoryUnitButton.disabled = false;
  }
}

memoryUnitButton?.addEventListener('click', () => void toggleMemoryUnit());

function showTokenConfirm(show) {
  if (!tokenConfirm) return;
  tokenConfirm.hidden = !show;
  if (show) tokenConfirmCancel?.focus();
  else removeToken?.focus();
}

function closeTokenConfirm() {
  showTokenConfirm(false);
}

addToken?.addEventListener('click', async () => {
  if (!(addToken instanceof HTMLButtonElement)) return;
  const token = (prompt('Workbench token (WORKBENCH_TOKEN on the PC):') ?? '').trim();
  if (!token) return;
  addToken.disabled = true;
  try {
    await api.setToken(token);
    addToken.textContent = 'Token saved';
    setTimeout(() => {
      addToken.textContent = 'Add token';
    }, 2000);
  } catch (error) {
    reportError(error, 'token');
    if (listenerCount) {
      listenerCount.textContent = 'Token save failed';
      listenerCount.title = error instanceof Error ? error.message : String(error);
    }
  } finally {
    addToken.disabled = false;
  }
});
removeToken?.addEventListener('click', () => showTokenConfirm(true));
tokenConfirmCancel?.addEventListener('click', closeTokenConfirm);
tokenConfirm?.addEventListener('click', (event) => {
  if (event.target === tokenConfirm) closeTokenConfirm();
});
window.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && tokenConfirm && !tokenConfirm.hidden) closeTokenConfirm();
});

tokenConfirmRemove?.addEventListener('click', async () => {
  if (!(tokenConfirmRemove instanceof HTMLButtonElement)) return;
  tokenConfirmRemove.disabled = true;
  try {
    await api.clearToken();
    location.reload();
  } catch (error) {
    reportError(error, 'token');
    if (listenerCount) {
      listenerCount.textContent = 'Token clear failed';
      listenerCount.title = error instanceof Error ? error.message : String(error);
    }
    closeTokenConfirm();
    if (tokenConfirmRemove instanceof HTMLButtonElement) tokenConfirmRemove.disabled = false;
  }
});
window.addEventListener('hashchange', () => void render());
window.addEventListener('error', (event) => reportError(event.error ?? event.message, 'script'));
window.addEventListener('unhandledrejection', (event) => reportError(event.reason, 'promise'));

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
