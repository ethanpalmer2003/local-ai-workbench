import { api } from './api.js';
import { init as initSettings, refresh as refreshSettings, syncStatus as syncRuntimeStatus } from './settings.js';
import * as docs from './views/docs.js';
import * as engines from './views/engines.js';
import * as evidence from './views/evidence.js';
import * as harnesses from './views/harnesses.js';
import * as images from './views/images.js';
import * as links from './views/links.js';
import * as models from './views/models.js';
import * as otherEngines from './views/other_engines.js';
import * as review from './views/review.js';
import { speech as speechView } from './views/tests.js';
import * as taxonomy from './views/taxonomy.js';

import {
  bytes,
  clearErrors,
  el,
  failure,
  memoryValue,
  reportError,
  setMemoryUnit,
  setPageQuery,
} from './components.js';

const RENDERERS = {
  harnesses: harnesses.render,
  links: links.render,
  llmengines: engines.render,
  otherengines: otherEngines.render,
  models: models.render,
  evidence: evidence.render,
  docs: docs.render,
  review: review.render,
  speech: speechView.render,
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
const viewDisplayTime = document.getElementById('view-display-time');
const lanStatus = document.getElementById('lan-status');
const dataMountStatus = document.getElementById('data-mount');
const mountDataButton = document.getElementById('mount-data');
const listenerCount = document.getElementById('listener-count');
const addToken = document.getElementById('add-token');
const removeToken = document.getElementById('remove-token');
const refreshButton = document.getElementById('refresh-workbench');
const loadingbar = document.getElementById('loadingbar');
const memoryUnitButton = document.getElementById('memory-unit-toggle');
let memoryUnit = 'GiB';
if (pageSearch instanceof HTMLInputElement) pageSearch.addEventListener('input', () => setPageQuery(pageSearch.value));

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
    document.getElementById('referencetabs'),
    document.getElementById('reviewtabs'),
    document.getElementById('testtabs'),
  ];
  const anchor = navs[4] || navs[3] || navs[2] || navs[1] || navs[0];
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

function applyHeaderSliders(ui) {
  for (const row of ui.header_sliders || []) {
    const label = String(row.label || '');
    const toggle = document.getElementById(`${row.id}-toggle`);
    if (toggle) toggle.textContent = label;
    const panel = document.getElementById(`${row.id}-panel`);
    if (!panel) continue;
    panel.setAttribute('aria-label', label);
    const heading = panel.querySelector('.panel-head h2');
    if (heading) heading.textContent = label;
  }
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
  applyHeaderSliders(ui);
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
let firstRender = true;

async function render(name = currentView()) {
  const started = firstRender ? 0 : performance.now();
  firstRender = false;
  if (!views.length) await loadChrome();
  const seq = ++renderSeq;
  const selected = viewsById.get(name) ?? viewsById.get(defaultView) ?? views[0];
  if (!selected) {
    loadingbar.hidden = true;
    view.replaceChildren(failure(new Error('No workbench views')));
    return;
  }
  selectTab(selected.id);
  if (pageSearch instanceof HTMLInputElement) pageSearch.value = '';
  setPageQuery('');
  loadingbar.hidden = false;
  const loading = document.createElement('p');
  loading.className = 'muted';
  loading.textContent = `Loading ${selected.label}...`;
  view.replaceChildren(loading);
  const renderer = RENDERERS[selected.renderer || selected.id];
  if (!renderer) {
    loadingbar.hidden = true;
    view.replaceChildren(failure(new Error(`No renderer: ${selected.id}`)));
    return;
  }
  const holder = document.createElement('div');
  const live = selected.renderer === 'speech';
  const rendering = renderer(holder, selected.id, selected.label);
  if (live) view.replaceChildren(holder);
  await rendering;
  if (seq !== renderSeq) return;
  if (!live) view.replaceChildren(...holder.childNodes);
  loadingbar.hidden = true;
  await new Promise((resolve) => requestAnimationFrame(() => resolve(undefined)));
  if (seq !== renderSeq) return;
  const elapsed = Math.round(performance.now() - started);
  if (viewDisplayTime) {
    viewDisplayTime.textContent = `Displayed ${elapsed} ms`;
    viewDisplayTime.title = `${selected.label} displayed in ${elapsed} ms`;
  }
  document.documentElement.dataset.viewDisplayMs = String(elapsed);
}

function updateDataMount(mount) {
  if (!dataMountStatus) return;
  if (!mount) {
    dataMountStatus.textContent = 'Data unavailable';
    dataMountStatus.title = 'Data volume status unavailable';
    if (mountDataButton instanceof HTMLButtonElement) mountDataButton.hidden = true;
    return;
  }
  const mounted = Boolean(mount.mounted);
  dataMountStatus.textContent = `Data: ${mounted ? 'Mounted' : 'Unmounted'}`;
  dataMountStatus.title = `Data volume ${mounted ? 'mounted' : 'unmounted'} at ${mount.path}`;
  if (mountDataButton instanceof HTMLButtonElement) {
    mountDataButton.hidden = mounted;
    mountDataButton.disabled = !mount.mountable;
    mountDataButton.title = mount.mountable ? `Mount ${mount.path}` : 'Data volume is not mountable';
  }
}

function memorySummary(name, used, total, free) {
  if (total === null || total === undefined) return `${name} unavailable`;
  const usedText = used === null || used === undefined ? '-' : memoryValue(used);
  const freeText = free === null || free === undefined ? '' : ` · ${memoryValue(free)} free`;
  return `${name} ${usedText} / ${bytes(total)}${freeText}`;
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
    updateDataMount(status.data_mount);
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
    updateDataMount(null);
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
mountDataButton?.addEventListener('click', async () => {
  if (!(mountDataButton instanceof HTMLButtonElement)) return;
  mountDataButton.disabled = true;
  try {
    await api.mountData();
    await refreshConnection();
  } catch (error) {
    reportError(error, 'data mount');
    await refreshConnection();
  } finally {
    mountDataButton.disabled = false;
  }
});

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
removeToken?.addEventListener('click', async () => {
  if (!(removeToken instanceof HTMLButtonElement)) return;
  if (!confirm('Remove token?')) return;
  removeToken.disabled = true;
  try {
    await api.clearToken();
    location.reload();
  } catch (error) {
    reportError(error, 'token');
    if (listenerCount) {
      listenerCount.textContent = 'Token clear failed';
      listenerCount.title = error instanceof Error ? error.message : String(error);
    }
    removeToken.disabled = false;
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
