import { api } from './api.js';
import { el } from './components.js';

let stageBusy = false;
let stageSelects = [];
let stageModelSelects = [];
let stageRowRefs = [];
let lastStatus = null;
let evictionOrderList;
let evictionOrderSummary;
let combinationSelect;
let lastLifecycle = null;
let modelCatalog = null;
let uiMetadata = null;
let selectedCombination = '';
let stageSignature = '';
let runtimeSort = { key: 'framework', direction: 'asc' };
const IMAGE_KEY = 'workbench-image-on-demand';
const embeds = [];
const STAGE_ACTIVE_STATES = new Set(['loaded', 'external', 'shared resident', 'loading']);
const STAGE_MODEL_STATES = {
  loaded: 'loaded',
  external: 'loaded',
  'shared resident': 'loaded',
  loading: 'loading',
  failed: 'failed',
  unloaded: 'unloaded',
};
const MODEL_STATE_LABELS = {
  loaded: 'loaded',
  loading: 'loading',
  failed: 'failed',
  unloaded: 'unloaded',
  unknown: 'unknown',
  none: 'no model',
};
const FRAMEWORK_STATE_LABELS = {
  loaded: 'loaded',
  loading: 'loading',
  unloaded: 'unloaded',
  unknown: 'unknown',
  none: 'no framework',
};

const busy = () => stageBusy;
const defaultMode = () => uiMetadata?.default_mode || '';

function syncImageAvailability(lifecycle) {
  const value = (lifecycle?.stages?.image?.mode || defaultMode()) === 'unloaded' ? '0' : '1';
  try {
    if (localStorage.getItem(IMAGE_KEY) !== value) localStorage.setItem(IMAGE_KEY, value);
  } catch {
    // Storage unavailable: the backend still blocks unloaded image requests.
  }
}

function stageTitle(stage) {
  const row = (uiMetadata?.stages || []).find((item) => item.id === stage);
  return row?.title || stage.toUpperCase();
}

function orderedStages(lifecycle) {
  const stages = lifecycle?.stages || {};
  return Object.keys(stages).sort((left, right) =>
    stageTitle(left).localeCompare(stageTitle(right), undefined, { numeric: true, sensitivity: 'base' }),
  );
}

function selectedCatalogRow(stage) {
  const selected = modelCatalog?.selected?.[stage];
  return (modelCatalog?.[stage] || []).find((item) => item.id === selected) || null;
}

function stageRuntime(stage, services) {
  const info = lastLifecycle?.stages?.[stage] || {};
  const owner = info.owner || info.group || '';
  const metadata = (uiMetadata?.stages || []).find((item) => item.id === stage) || {};
  const listenerService = metadata.listener_service || metadata.service_id || owner;
  const service = services.get(listenerService) || services.get(owner);
  const catalogRow = metadata.framework_from_catalog ? selectedCatalogRow(stage) : null;
  const loaded = service?.loaded;
  const lifecycleState = STAGE_MODEL_STATES[info.state] || 'unloaded';
  const state =
    typeof loaded === 'boolean'
      ? loaded
        ? 'loaded'
        : 'unloaded'
      : service?.framework_loaded === true
        ? 'unknown'
        : lifecycleState;
  const frameworkLoaded =
    typeof service?.framework_loaded === 'boolean'
      ? service.framework_loaded
        ? 'loaded'
        : 'unloaded'
      : STAGE_MODEL_STATES[info.state] || 'unloaded';
  const active = Boolean(service?.ready || service?.listening) || STAGE_ACTIVE_STATES.has(info.state);
  const fallback = catalogRow?.framework || owner;
  const label = catalogRow?.framework || (uiMetadata?.service_labels || {})[owner] || fallback;
  const port = service?.port || catalogRow?.port;
  return {
    framework: port ? `${label} :${port}` : label || 'none',
    frameworkActive: active,
    listenerKind: service?.listener_kind || 'proxy',
    frameworkLoaded,
    modelState: state,
  };
}

function codingRuntime(coding, services) {
  const service = coding?.service_id ? services.get(coding.service_id) : null;
  const state = service?.loaded === true ? 'loaded' : service?.loaded === false ? 'unloaded' : 'unknown';
  const frameworkLoaded =
    service?.framework_loaded === true ? 'loaded' : service?.framework_loaded === false ? 'unloaded' : 'unknown';
  const label = (uiMetadata?.service_labels || {})[coding?.service_id] || coding?.service_id || 'Coding';
  return {
    framework: service ? `${label} :${service.port}` : label,
    frameworkActive: Boolean(service?.ready || service?.listening),
    listenerKind: service?.listener_kind || 'proxy',
    frameworkLoaded,
    modelState: state,
  };
}

function listenerRuntime(listener, services) {
  const service = listener?.service_id ? services.get(listener.service_id) : null;
  const state =
    listener?.model_state || (service?.loaded === true ? 'loaded' : service?.loaded === false ? 'unloaded' : 'none');
  const frameworkLoaded =
    service?.framework_loaded === true ? 'loaded' : service?.framework_loaded === false ? 'unloaded' : 'none';
  const label = (uiMetadata?.service_labels || {})[listener?.service_id] || listener?.title || '';
  return {
    framework: service ? `${label} :${service.port}` : label,
    frameworkActive: Boolean(service?.ready || service?.listening),
    listenerKind: service?.listener_kind || 'built',
    frameworkLoaded,
    modelState: state,
  };
}

function listenerState(runtime) {
  const state = runtime.frameworkActive ? 'active' : 'inactive';
  return runtime.listenerKind === 'built' ? state : `${state}-proxy`;
}

function fillRuntime(ref, runtime) {
  const frameworkState = runtime.frameworkActive ? 'active' : 'inactive';
  const listenerText = listenerState(runtime);
  ref.framework.textContent = runtime.framework;
  ref.listener.dataset.state = listenerText;
  ref.listener.textContent = listenerText;
  ref.frameworkLoaded.dataset.state = runtime.frameworkLoaded;
  ref.frameworkLoaded.textContent = FRAMEWORK_STATE_LABELS[runtime.frameworkLoaded] || runtime.frameworkLoaded;
  ref.modelState.dataset.state = runtime.modelState;
  ref.modelState.textContent = MODEL_STATE_LABELS[runtime.modelState] || runtime.modelState;
  ref.element.dataset.framework = frameworkState;
  ref.element.dataset.model = runtime.modelState;
  const frameworkLoadedText = FRAMEWORK_STATE_LABELS[runtime.frameworkLoaded] || runtime.frameworkLoaded;
  const modelText = MODEL_STATE_LABELS[runtime.modelState] || runtime.modelState;
  ref.element.title = `${runtime.framework}; listener ${listenerText}; framework ${frameworkLoadedText}; model ${modelText}`;
}

function syncStageStatuses() {
  if (!stageRowRefs.length) return;
  const services = new Map((lastStatus?.services || []).map((row) => [row.id, row]));
  for (const ref of stageRowRefs) {
    const runtime =
      ref.kind === 'stage'
        ? stageRuntime(ref.id, services)
        : ref.kind === 'multilingual'
          ? stageRuntime(ref.spec.stage, services)
          : ref.kind === 'listener'
            ? listenerRuntime(ref.spec, services)
            : codingRuntime(ref.spec, services);
    ref.runtime = runtime;
    fillRuntime(ref, runtime);
  }
  sortStageRows();
}

export function syncStatus(status) {
  lastStatus = status;
  syncStageStatuses();
}

function orderedEvictionStages() {
  const stageOrder = (uiMetadata?.stages || []).map((row) => row.id);
  return Object.entries(lastLifecycle?.stages || {})
    .sort(([leftStage, left], [rightStage, right]) => {
      const priority = (left.priority ?? 3) - (right.priority ?? 3);
      if (priority) return priority;
      const leftIndex = stageOrder.indexOf(leftStage);
      const rightIndex = stageOrder.indexOf(rightStage);
      return (leftIndex < 0 ? stageOrder.length : leftIndex) - (rightIndex < 0 ? stageOrder.length : rightIndex);
    })
    .map(([stage]) => stage);
}

function syncEvictionOrder() {
  if (!evictionOrderList) return;
  const stages = orderedEvictionStages();
  const locked = busy() || stages.some((stage) => lastLifecycle?.stages?.[stage]?.state === 'loading');
  const signature = `${stages.join(',')}|${locked}`;
  if (evictionOrderList.dataset.signature === signature) return;
  evictionOrderList.dataset.signature = signature;
  const titles = stages.map(stageTitle);
  if (evictionOrderSummary) {
    evictionOrderSummary.textContent = stages.length ? `Eviction: ${titles.join(' > ')}` : 'Eviction order';
    evictionOrderSummary.title = stages.length
      ? `Eviction order, evicted first to kept longest: ${titles.join(' > ')}`
      : 'Eviction order';
  }
  evictionOrderList.replaceChildren(
    ...stages.map((stage, index) => {
      const title = titles[index];
      const up = el('button', {
        type: 'button',
        class: 'eviction-move',
        'aria-label': `Move ${title} closer to evicted first`,
        title: 'Evict sooner',
        text: 'Up',
      });
      const down = el('button', {
        type: 'button',
        class: 'eviction-move',
        'aria-label': `Move ${title} closer to kept longest`,
        title: 'Stay longer',
        text: 'Down',
      });
      up.disabled = locked || index === 0;
      down.disabled = locked || index === stages.length - 1;
      up.addEventListener('click', () => void moveEvictionStage(stage, -1));
      down.addEventListener('click', () => void moveEvictionStage(stage, 1));
      return el(
        'div',
        { class: 'eviction-row', role: 'listitem', 'data-stage': stage },
        el('span', { class: 'eviction-rank', text: String(index + 1) }),
        el('span', { class: 'eviction-stage', text: title }),
        up,
        down,
      );
    }),
  );
}

async function moveEvictionStage(stage, offset) {
  if (busy()) return;
  const order = orderedEvictionStages();
  const position = order.indexOf(stage);
  const target = position + offset;
  if (position < 0 || target < 0 || target >= order.length) return;
  [order[position], order[target]] = [order[target], order[position]];
  stageBusy = true;
  syncStageModes();
  try {
    syncStageModes(await api.speechPriorityOrder(order));
    clearCombination();
  } catch (error) {
    if (evictionOrderSummary) evictionOrderSummary.title = error instanceof Error ? error.message : String(error);
  } finally {
    stageBusy = false;
    syncStageModes();
    await refreshStageModes();
  }
}

const runtimeCollator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
const STAGE_COLUMNS = [
  ['purpose', 'Purpose'],
  ['model', 'Model'],
  ['mode', 'Mode'],
  ['framework', 'Framework'],
  ['listener', 'Listener'],
  ['framework_loaded', 'Framework loaded'],
  ['model_state', 'Model state'],
];

function sortHeaderCell(key, label) {
  const indicator = el('span', { class: 'sort-indicator', 'aria-hidden': 'true' });
  const button = el(
    'button',
    { type: 'button', class: 'sort-button', 'data-sort': key, title: `Sort by ${label}` },
    label,
    indicator,
  );
  button.addEventListener('click', () => {
    runtimeSort = { key, direction: runtimeSort.key === key && runtimeSort.direction === 'asc' ? 'desc' : 'asc' };
    sortStageRows();
  });
  return el('span', { class: 'stage-column', role: 'columnheader', 'data-sort': key }, button);
}

function stageHeaderRow() {
  return el(
    'div',
    { class: 'stage-row stage-head' },
    ...STAGE_COLUMNS.map(([key, label]) => sortHeaderCell(key, label)),
  );
}

function runtimeSortText(ref, key) {
  if (key === 'purpose') return String(ref.spec.title || '');
  if (key === 'model') {
    const select = ref.element.querySelector('.stage-model');
    return select?.selectedOptions?.[0]?.textContent || select?.value || String(ref.spec.model || '');
  }
  if (key === 'mode') {
    const select = ref.element.querySelector('.stage-mode');
    return select?.selectedOptions?.[0]?.textContent || String(ref.spec.mode || '');
  }
  const runtime = ref.runtime || {};
  if (key === 'framework') return String(runtime.framework || '');
  if (key === 'listener') return runtime.frameworkActive ? 'active' : 'inactive';
  if (key === 'framework_loaded') return String(runtime.frameworkLoaded || '');
  if (key === 'model_state') return String(runtime.modelState || '');
  return '';
}

function sortStageRows() {
  const holder = document.getElementById('stage-rows');
  if (!holder || !stageRowRefs.length) return;
  const descending = runtimeSort.direction === 'desc';
  const ordered = [...stageRowRefs].sort((left, right) => {
    const result = runtimeCollator.compare(
      runtimeSortText(left, runtimeSort.key),
      runtimeSortText(right, runtimeSort.key),
    );
    if (result) return descending ? -result : result;
    const title = runtimeCollator.compare(String(left.spec.title || ''), String(right.spec.title || ''));
    return title || runtimeCollator.compare(String(left.id), String(right.id));
  });
  const header = holder.querySelector('.stage-head');
  const current = [...holder.querySelectorAll('.stage-row:not(.stage-head)')];
  if (ordered.some((ref, index) => current[index] !== ref.element)) {
    holder.replaceChildren(...(header ? [header] : []), ...ordered.map((ref) => ref.element));
  }
  for (const button of holder.querySelectorAll('.stage-head .sort-button')) {
    const sortKey = button.getAttribute('data-sort');
    const active = sortKey === runtimeSort.key;
    button.setAttribute('data-direction', active ? runtimeSort.direction : '');
    const label = STAGE_COLUMNS.find(([key]) => key === sortKey)?.[1] || 'column';
    button.setAttribute(
      'aria-label',
      active ? `Sort by ${label}, ${runtimeSort.direction === 'asc' ? 'ascending' : 'descending'}` : `Sort by ${label}`,
    );
  }
  alignStageColumns(holder);
}

function alignStageColumns(holder) {
  const rows = [...holder.querySelectorAll('.stage-row')].filter((row) => row instanceof HTMLElement);
  if (!rows.length) return;
  for (const row of rows) row.style.gridTemplateColumns = '';
  const templates = rows.map((row) =>
    getComputedStyle(row)
      .gridTemplateColumns.split(' ')
      .map((value) => parseFloat(value) || 0),
  );
  const count = templates[0].length;
  const widths = Array.from({ length: count }, (_, index) =>
    Math.max(...templates.map((values) => values[index] || 0)),
  );
  const template = widths.map((width) => `${width}px`).join(' ');
  for (const row of rows) row.style.gridTemplateColumns = template;
}

function stageRowElement(row, modes) {
  const element = el('div', { class: 'stage-row', 'data-purpose': row.id });
  element.append(el('span', { class: 'stage-purpose', text: row.title }));
  if (row.kind === 'stage') {
    if (row.control === 'select') {
      const model = el('select', {
        class: 'stage-model',
        'data-stage': row.id,
        'aria-label': `${row.title} model`,
        disabled: '',
      });
      model.addEventListener('change', () => void changeStageModel(model));
      stageModelSelects.push(model);
      element.append(model);
    } else if (row.control === 'model' && row.model) {
      element.append(
        el('span', {
          class: 'stage-model stage-model-display',
          title: String(row.model),
          text: String(row.model),
        }),
      );
    }
    const mode = el(
      'select',
      {
        class: 'stage-mode',
        'data-stage': row.id,
        'aria-label': `${row.title} mode`,
        disabled: '',
      },
      ...modes.map((item) => el('option', { value: item.id, text: item.title })),
    );
    mode.addEventListener('change', () => void changeStageMode(mode));
    stageSelects.push(mode);
    element.append(mode);
  } else if (row.kind === 'listener') {
    element.append(el('span', { class: 'stage-cell', text: row.model || '' }));
    element.append(el('span', { class: 'stage-cell', text: row.mode || '' }));
  } else {
    const choices = row.models || [];
    const model = el(
      'select',
      {
        class: 'stage-model coding-model',
        'data-coding': row.id,
        'aria-label': `${row.title} model`,
        disabled: choices.length > 1 ? null : '',
      },
      ...choices.map((item) =>
        el('option', {
          value: item.id,
          text: item.label + (item.available === false ? ' (unavailable)' : ''),
          disabled: item.available === false ? '' : null,
        }),
      ),
    );
    if (row.model) model.value = row.model;
    element.append(model);
    const modeId = row.mode || defaultMode();
    const mode = el(
      'select',
      {
        class: 'stage-mode coding-mode',
        'data-coding': row.id,
        'aria-label': `${row.title} mode`,
        title: 'Models load on first harness request and unload after idle',
      },
      ...modes.filter((item) => item.id === modeId).map((item) => el('option', { value: item.id, text: item.title })),
    );
    element.append(mode);
  }
  const framework = el('span', { class: 'stage-cell runtime-framework' });
  const listener = el('span', { class: 'stage-cell runtime-state', 'data-kind': 'framework' });
  const frameworkLoaded = el('span', { class: 'stage-cell runtime-state', 'data-kind': 'framework-loaded' });
  const modelState = el('span', { class: 'stage-cell runtime-state', 'data-kind': 'model' });
  element.append(framework, listener, frameworkLoaded, modelState);
  return { element, framework, listener, frameworkLoaded, modelState };
}

function ensureStageSwitches(lifecycle) {
  const modes = uiMetadata?.stage_modes || [];
  const stageEntries = orderedStages(lifecycle).map((id) => {
    const row = (uiMetadata?.stages || []).find((item) => item.id === id) || { id, title: stageTitle(id) };
    return { ...row, kind: 'stage' };
  });
  const extraEntries = (uiMetadata?.coding || []).map((row) => ({ ...row, kind: 'coding' }));
  const multilingualEntries = (uiMetadata?.multilingual || []).map((row) => ({ ...row, kind: 'multilingual' }));
  const listenerEntries = (uiMetadata?.listeners || []).map((row) => ({ ...row, kind: 'listener' }));
  const entries = [...stageEntries, ...extraEntries, ...multilingualEntries, ...listenerEntries].sort((left, right) =>
    String(left.title).localeCompare(String(right.title), undefined, { numeric: true, sensitivity: 'base' }),
  );
  const stageKey = entries
    .map((row) => {
      const models = (row.models || []).map((item) => item.id).join(',');
      return `${row.kind}:${row.id}:${row.title}:${row.control || ''}:${row.model || ''}:${row.mode || ''}:${row.model_state || ''}:${models}`;
    })
    .join('|');
  const modeKey = modes.map((row) => `${row.id}:${row.title}`).join('|');
  const signature = `${stageKey}::${modeKey}`;
  if (signature === stageSignature) return;
  stageSignature = signature;
  stageSelects = [];
  stageModelSelects = [];
  stageRowRefs = [];
  const holder = document.getElementById('stage-rows');
  if (!holder) return;
  holder.replaceChildren(
    stageHeaderRow(),
    ...entries.map((row) => {
      const { element, framework, listener, frameworkLoaded, modelState } = stageRowElement(row, modes);
      stageRowRefs.push({
        id: row.id,
        kind: row.kind,
        spec: row,
        element,
        framework,
        listener,
        frameworkLoaded,
        modelState,
      });
      return element;
    }),
  );
  sortStageRows();
}

function syncStageModes(lifecycle) {
  if (lifecycle) lastLifecycle = lifecycle;
  ensureStageSwitches(lastLifecycle);
  for (const select of stageSelects) {
    const info = lastLifecycle?.stages?.[select.dataset.stage];
    if (!info) {
      select.disabled = true;
      continue;
    }
    select.value = info.mode || defaultMode();
    select.disabled = busy() || info.state === 'loading';
  }
  for (const select of stageModelSelects) {
    select.disabled = busy() || !select.options.length;
  }
  if (combinationSelect) {
    combinationSelect.value = selectedCombination;
    combinationSelect.disabled = busy() || !uiMetadata?.combinations?.length;
  }
  syncEvictionOrder();
  syncStageStatuses();
  syncImageAvailability(lastLifecycle);
}

function option(row, selectedId) {
  const label = row.framework ? `${row.label} (${row.framework})` : row.label;
  const choice = el('option', { value: row.id, text: label + (row.available ? '' : ' (unavailable)') });
  if (!row.available) choice.disabled = true;
  if (row.id === selectedId) choice.selected = true;
  return choice;
}

function syncHeaderModels(catalog) {
  if (catalog) modelCatalog = catalog;
  const selected = modelCatalog?.selected || {};
  for (const select of stageModelSelects) {
    const rows = modelCatalog?.[select.dataset.stage] || [];
    select.replaceChildren(...rows.map((row) => option(row, selected[select.dataset.stage] || select.value)));
    select.disabled = busy() || rows.length <= 1;
  }
}

function clearCombination() {
  selectedCombination = '';
  if (combinationSelect) combinationSelect.value = '';
}

function syncCombinations() {
  if (!combinationSelect) return;
  const names = uiMetadata?.combinations || [];
  combinationSelect.replaceChildren(new Option('Default', ''), ...names.map((name) => new Option(name, name)));
  combinationSelect.value = selectedCombination;
  combinationSelect.disabled = busy() || !names.length;
}

async function refreshHeaderModels() {
  try {
    syncHeaderModels(await api.speechModels());
  } catch {
    for (const select of stageModelSelects) select.disabled = true;
  }
}

async function refreshStageModes() {
  if (stageBusy) return;
  try {
    syncStageModes(await api.speechLifecycle());
  } catch {
    // Leave the last known stage modes when lifecycle status is unavailable.
  }
}

async function changeStageMode(select) {
  if (busy()) return;
  const stage = select.dataset.stage;
  const mode = select.value;
  stageBusy = true;
  syncStageModes();
  try {
    await api.speechStage(stage, mode);
    clearCombination();
  } catch (error) {
    select.title = error instanceof Error ? error.message : String(error);
  } finally {
    stageBusy = false;
    syncStageModes();
    await refreshStageModes();
  }
}

async function changeStageModel(select) {
  if (busy()) return;
  const choices = Object.fromEntries(stageModelSelects.map((item) => [item.dataset.stage, item.value]));
  stageBusy = true;
  syncStageModes();
  try {
    const catalog = await api.speechSelect(choices);
    clearCombination();
    syncHeaderModels(catalog);
  } catch (error) {
    select.title = error instanceof Error ? error.message : String(error);
    await refreshHeaderModels();
  } finally {
    stageBusy = false;
    syncStageModes();
    await refreshStageModes();
  }
}

async function changeCombination(select) {
  if (busy()) return;
  if (!select.value) {
    await resetModels();
    return;
  }
  const name = select.value;
  stageBusy = true;
  syncStageModes();
  try {
    await api.speechCombination(name);
    selectedCombination = name;
    await refreshHeaderModels();
    try {
      await api.speechLoadCombination(name);
    } catch (error) {
      select.title = error instanceof Error ? error.message : String(error);
    }
  } catch (error) {
    select.title = error instanceof Error ? error.message : String(error);
    clearCombination();
    await refreshHeaderModels();
  } finally {
    stageBusy = false;
    syncStageModes();
    await refreshStageModes();
  }
}

async function resetModels() {
  if (busy()) return;
  stageBusy = true;
  syncStageModes();
  try {
    const catalog = await api.speechDefault();
    clearCombination();
    syncHeaderModels(catalog);
  } catch (error) {
    if (combinationSelect) combinationSelect.title = error instanceof Error ? error.message : String(error);
    await refreshHeaderModels();
  } finally {
    stageBusy = false;
    syncStageModes();
    await refreshStageModes();
  }
}

async function loadHeader() {
  try {
    const [catalog, lifecycle, ui] = await Promise.all([api.speechModels(), api.speechLifecycle(), api.ui()]);
    modelCatalog = catalog;
    uiMetadata = ui;
    ensureStageSwitches(lifecycle);
    syncHeaderModels(catalog);
    syncCombinations();
    syncStageModes(lifecycle);
  } catch (error) {
    for (const select of [...stageSelects, ...stageModelSelects]) select.disabled = true;
    if (combinationSelect) {
      combinationSelect.disabled = true;
      combinationSelect.title = error instanceof Error ? error.message : String(error);
    }
  }
}

function initStageSwitches() {
  evictionOrderList = document.getElementById('eviction-order-list');
  evictionOrderSummary = document.getElementById('eviction-order-summary');
  combinationSelect = document.getElementById('combination-select');
  combinationSelect?.addEventListener('change', () => void changeCombination(combinationSelect));
  void loadHeader();
}

export async function refresh() {
  await loadHeader();
}

function setOpen(panelElement, toggleElement, open) {
  panelElement.setAttribute('aria-hidden', String(!open));
  toggleElement.setAttribute('aria-expanded', String(open));
}

function closeAll() {
  for (const embed of embeds) {
    embed.opened = false;
    setOpen(embed.panel, embed.toggle, false);
  }
  const backdrop = document.getElementById('settings-backdrop');
  if (backdrop) backdrop.hidden = true;
}

async function openEmbed(embed) {
  for (const other of embeds) {
    other.opened = false;
    setOpen(other.panel, other.toggle, false);
  }
  embed.opened = true;
  setOpen(embed.panel, embed.toggle, true);
  const backdrop = document.getElementById('settings-backdrop');
  if (backdrop) backdrop.hidden = false;
  if (embed.frame) return;
  const loading = el('p', { class: 'muted', text: 'Loading...' });
  embed.body.replaceChildren(loading);
  try {
    const ui = uiMetadata || (await api.ui());
    embed.frame = document.createElement('iframe');
    embed.frame.className = 'settings-embed-frame';
    embed.frame.title = ui.routes[embed.routeKey];
    embed.frame.addEventListener('load', () => loading.remove());
    embed.frame.src = ui.routes[embed.routeKey];
    embed.body.replaceChildren(loading, embed.frame);
  } catch (error) {
    embed.body.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
  }
}

export function init() {
  const backdrop = document.getElementById('settings-backdrop');
  for (const [id, routeKey] of [['model-settings', 'modelsettings']]) {
    const embed = {
      panel: document.getElementById(`${id}-panel`),
      body: document.getElementById(`${id}-body`),
      toggle: document.getElementById(`${id}-toggle`),
      routeKey,
      opened: false,
      frame: null,
    };
    embeds.push(embed);
    embed.toggle.addEventListener('click', () => {
      if (embed.opened) closeAll();
      else void openEmbed(embed);
    });
    document.getElementById(`${id}-close`).addEventListener('click', closeAll);
  }
  backdrop?.addEventListener('click', closeAll);
  initStageSwitches();
}
