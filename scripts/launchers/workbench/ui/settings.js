import { api } from './api.js';
import * as memoryView from './views/memory.js';
import * as subusageView from './views/nonlocal.js';
import { actionButtons, el, refreshTable, reportError, sortCell, table, toggleButton } from './components.js';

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
let runtimeTable = null;
let runtimeServices = new Map();
let actionStates = new Map();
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

function stageRuntime(stage, services, metadataOverride = null) {
  const info = lastLifecycle?.stages?.[stage] || {};
  const owner = info.owner || info.group || '';
  const metadata = metadataOverride || (uiMetadata?.stages || []).find((item) => item.id === stage) || {};
  const listenerService = metadata.listener_service || metadata.service_id || owner;
  const service = services.get(listenerService) || services.get(owner);
  const selectedChoice = (metadata.models || []).find((item) => item.id === metadata.model) || null;
  const catalogRow = selectedChoice?.framework
    ? { framework: selectedChoice.framework }
    : metadata.framework_from_catalog
      ? selectedCatalogRow(stage)
      : null;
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
    listenerActive: Boolean(service?.ready || service?.listening),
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
    listenerActive: Boolean(service?.ready || service?.listening),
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
    listenerActive: Boolean(service?.ready || service?.listening),
    listenerKind: service?.listener_kind || 'built',
    frameworkLoaded,
    modelState: state,
  };
}

function listenerState(runtime) {
  const state = runtime.listenerActive ? 'active' : 'inactive';
  return runtime.listenerKind === 'built' ? state : `${state}-proxy`;
}

function fillRuntime(ref, runtime) {
  const frameworkState = runtime.frameworkActive ? 'active' : 'inactive';
  const listenerText = listenerState(runtime);
  const optionCount = ref.frameworkOptions > 1 ? ` (${ref.frameworkOptions})` : '';
  ref.framework.textContent = `${runtime.framework}${optionCount}`;
  ref.framework.dataset.state = runtime.frameworkLoaded === 'loaded' ? 'loaded' : 'inactive';
  ref.framework.title = runtime.frameworkLoaded === 'loaded' ? 'Stop framework' : 'Start framework';
  ref.listener.dataset.state = listenerText;
  ref.listener.textContent = listenerText;
  ref.listener.title = runtime.listenerActive ? 'Turn listener off' : 'Turn listener on';
  if (ref.model) ref.model.dataset.state = runtime.modelState;
  ref.purpose.dataset.framework = frameworkState;
  ref.purpose.dataset.model = runtime.modelState;
  const frameworkLoadedText = FRAMEWORK_STATE_LABELS[runtime.frameworkLoaded] || runtime.frameworkLoaded;
  const modelText = MODEL_STATE_LABELS[runtime.modelState] || runtime.modelState;
  ref.purpose.title = `${runtime.framework}; listener ${listenerText}; framework ${frameworkLoadedText}; model ${modelText}`;
}

async function toggleFramework(ref) {
  const action = ref.runtime?.frameworkLoaded === 'loaded' ? 'stop' : 'start';
  await runRuntimeAction(ref.serviceId, action);
}

async function toggleListener(ref) {
  const action = ref.runtime?.listenerActive ? 'listener-stop' : 'listener-start';
  await runRuntimeAction(ref.serviceId, action);
}

function syncRuntimeControls(ref) {
  if (!ref.loadControls || !ref.unloadControls) return;
  if (!ref.hasModel) {
    ref.loadControls.textContent = '-';
    ref.unloadControls.textContent = '-';
    return;
  }
  const service = runtimeServices.get(ref.serviceId) || null;
  const state = actionStates.get(ref.serviceId) || null;
  const allowed = new Set(state && Array.isArray(state.actions) ? state.actions : []);
  const baseDisabled = stageBusy || !service?.listening;
  const selectedModel = () => (ref.model && 'value' in ref.model ? ref.model.value : '');
  const modelAction = (action) =>
    runRuntimeAction(ref.serviceId, action, {
      ...(ref.stage ? { stage: ref.stage } : {}),
      ...(ref.stage ? {} : { model: selectedModel() }),
    });
  const load = actionButtons([
    {
      label: 'Load',
      action: 'load',
      disabled: baseDisabled || !allowed.has('load'),
      onclick: () => void modelAction('load'),
    },
  ]);
  const unload = actionButtons([
    {
      label: 'Unload',
      action: 'unload',
      disabled: baseDisabled || !allowed.has('unload'),
      onclick: () => void modelAction('unload'),
    },
  ]);
  ref.loadControls.replaceChildren(load);
  ref.unloadControls.replaceChildren(unload);
}

function syncStageStatuses() {
  if (!stageRowRefs.length) return;
  const services = runtimeServices;
  for (const ref of stageRowRefs) {
    const runtime =
      ref.kind === 'stage'
        ? stageRuntime(ref.id, services)
        : ref.kind === 'multilingual'
          ? stageRuntime(ref.spec.stage, services, ref.spec)
          : ref.kind === 'listener'
            ? listenerRuntime(ref.spec, services)
            : codingRuntime(ref.spec, services);
    ref.runtime = runtime;
    fillRuntime(ref, runtime);
    syncRuntimeControls(ref);
  }
  if (runtimeTable) refreshTable(runtimeTable);
}

export function syncStatus(status) {
  lastStatus = status;
  runtimeServices = new Map((status?.services || []).map((row) => [row.id, row]));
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
    reportError(error, 'eviction order');
    if (evictionOrderSummary) evictionOrderSummary.title = error instanceof Error ? error.message : String(error);
  } finally {
    stageBusy = false;
    syncStageModes();
    await refreshStageModes();
  }
}

const STAGE_COLUMNS = [
  ['purpose', 'Purpose'],
  ['model', 'Model'],
  ['mode', 'Mode'],
  ['framework', 'Framework'],
  ['listener', 'Listener'],
  ['load', 'Load'],
  ['unload', 'Unload'],
];
/** @type {{ column: number, direction: 'asc' | 'desc' }} */
const STAGE_DEFAULT_SORT = { column: STAGE_COLUMNS.findIndex(([key]) => key === 'framework'), direction: 'asc' };

function stageRowCells(row, modes, ref) {
  ref.serviceId = String(row.listener_service || row.service_id || row.service || row.id || '');
  ref.stage = String(row.kind === 'stage' ? row.id : row.stage || '');
  ref.hasModel = row.kind !== 'listener';
  const purpose = el('span', { class: 'stage-purpose', text: row.title });
  ref.purpose = purpose;
  const cells = [purpose];
  if (row.kind === 'stage') {
    if (row.control === 'select') {
      const model = el('select', {
        class: 'stage-model',
        'data-stage': row.id,
        'data-framework-options': String(row.framework_options ?? 1),
        'aria-label': `${row.title} model`,
        disabled: '',
      });
      model.addEventListener('change', () => void changeStageModel(model));
      stageModelSelects.push(model);
      ref.model = model;
      cells.push(sortCell(model, () => model.selectedOptions?.[0]?.textContent || model.value));
    } else if (row.control === 'model' && row.model) {
      const display = el('span', {
        class: 'stage-model stage-model-display',
        title: String(row.model),
        text: String(row.model),
      });
      ref.model = display;
      cells.push(sortCell(display, () => String(row.model || '')));
    } else {
      cells.push('');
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
    cells.push(sortCell(mode, () => mode.selectedOptions?.[0]?.textContent || mode.value));
  } else if (row.kind === 'listener') {
    const model = el('span', { class: 'stage-cell', text: row.model || '' });
    ref.model = model;
    cells.push(model);
    cells.push(el('span', { class: 'stage-cell', text: row.mode || '' }));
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
      ...choices.map((item) => {
        const framework = Number(row.framework_options ?? 1) > 1 && item.framework ? ` (${item.framework})` : '';
        const unavailable = item.available === false ? ' (unavailable)' : '';
        return el('option', {
          value: item.id,
          text: item.label + framework + unavailable,
          disabled: item.available === false ? '' : null,
        });
      }),
    );
    if (row.model) model.value = row.model;
    ref.model = model;
    cells.push(sortCell(model, () => model.selectedOptions?.[0]?.textContent || model.value));
    const modeId = row.mode || defaultMode();
    const mode = el(
      'select',
      {
        class: 'stage-mode coding-mode',
        'data-coding': row.id,
        'aria-label': `${row.title} mode`,
        title: 'Models load on first harness request and unload after idle',
      },
      ...modes.map((item) => el('option', { value: item.id, text: item.title })),
    );
    mode.value = modeId;
    if (row.stage) {
      mode.dataset.stage = row.stage;
      mode.addEventListener('change', () => void changeStageMode(mode));
      stageSelects.push(mode);
    }
    cells.push(sortCell(mode, () => mode.selectedOptions?.[0]?.textContent || mode.value));
  }
  const framework = toggleButton('', false, '', () => void toggleFramework(ref));
  framework.classList.add('stage-cell', 'runtime-framework');
  const loadControls = el('span', { class: 'stage-cell runtime-controls' });
  const unloadControls = el('span', { class: 'stage-cell runtime-controls' });
  ref.loadControls = loadControls;
  ref.unloadControls = unloadControls;
  const listener = toggleButton('', false, '', () => void toggleListener(ref));
  listener.classList.add('stage-cell', 'runtime-state');
  listener.dataset.kind = 'framework';
  ref.framework = framework;
  ref.listener = listener;
  ref.frameworkOptions = Number(row.framework_options ?? 1);
  cells.push(
    sortCell(framework, () => ref.runtime?.framework || ''),
    sortCell(listener, () => (ref.runtime?.listenerActive ? 'active' : 'inactive')),
    sortCell(loadControls, ''),
    sortCell(unloadControls, ''),
  );
  return cells;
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
      return `${row.kind}:${row.id}:${row.title || row.label || ''}:${row.control || ''}:${row.model || ''}:${row.mode || ''}:${row.model_state || ''}:${models}`;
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
  const rows = entries.map((row) => {
    const ref = { id: row.id, kind: row.kind, spec: row, runtime: {} };
    stageRowRefs.push(ref);
    return stageRowCells(row, modes, ref);
  });
  runtimeTable = table(
    STAGE_COLUMNS.map(([, label]) => label),
    rows,
    { defaultSort: STAGE_DEFAULT_SORT },
  );
  holder.replaceChildren(runtimeTable);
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

function option(row, selectedId, showFramework) {
  const framework = showFramework ? row.framework || row.runtime || '' : '';
  const label = framework ? `${row.label} (${framework})` : row.label;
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
    const showFramework = Number(select.dataset.frameworkOptions || 1) > 1;
    select.replaceChildren(
      ...rows.map((row) => option(row, selected[select.dataset.stage] || select.value, showFramework)),
    );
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
  } catch (error) {
    reportError(error, 'speech models');
    for (const select of stageModelSelects) select.disabled = true;
  }
}

async function refreshStageModes() {
  if (stageBusy) return;
  try {
    syncStageModes(await api.speechLifecycle());
  } catch (error) {
    reportError(error, 'lifecycle');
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
    reportError(error, 'stage mode');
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
    reportError(error, 'stage model');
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
      reportError(error, 'combination load');
      select.title = error instanceof Error ? error.message : String(error);
    }
  } catch (error) {
    reportError(error, 'combination');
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
    reportError(error, 'default models');
    if (combinationSelect) combinationSelect.title = error instanceof Error ? error.message : String(error);
    await refreshHeaderModels();
  } finally {
    stageBusy = false;
    syncStageModes();
    await refreshStageModes();
  }
}

async function refreshRuntimeActions() {
  const [status, states] = await Promise.all([api.status({ silent401: true }), api.actions()]);
  lastStatus = status;
  runtimeServices = new Map((status?.services || []).map((row) => [row.id, row]));
  actionStates = new Map((states || []).map((row) => [row.id, row]));
  syncStageStatuses();
}

async function runRuntimeAction(serviceId, action, extra = {}) {
  if (stageBusy) return;
  stageBusy = true;
  syncStageModes();
  try {
    await api.action(serviceId, action, extra);
  } catch (error) {
    reportError(error, `action ${action}`);
  } finally {
    stageBusy = false;
    try {
      await refreshRuntimeActions();
    } catch (error) {
      reportError(error, 'actions refresh');
    }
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
    await refreshRuntimeActions();
  } catch (error) {
    reportError(error, 'workbench header');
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

function syncPanelScrollLock() {
  document.documentElement.classList.toggle('panel-open', embeds.some((embed) => embed.opened));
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
  syncPanelScrollLock();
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
  syncPanelScrollLock();
  const backdrop = document.getElementById('settings-backdrop');
  if (backdrop) backdrop.hidden = false;
  if (embed.renderer) {
    await embed.renderer(embed.body, embed.id, '');
    return;
  }
  if (embed.frame) return;
  const loading = el('p', { class: 'muted', text: 'Loading...' });
  embed.body.replaceChildren(loading);
  try {
    const ui = uiMetadata || (await api.ui());
    const routeKey =
      embed.routeKey || (ui.header_sliders || []).find((row) => row.id === embed.id)?.route_key || '';
    embed.frame = document.createElement('iframe');
    embed.frame.className = 'settings-embed-frame';
    embed.frame.title = ui.routes[routeKey];
    embed.frame.addEventListener('load', () => {
      loading.remove();
      const fit = () => {
        const content = embed.frame?.contentDocument;
        if (!content) return;
        const height = Math.max(content.body?.scrollHeight || 0, content.documentElement?.scrollHeight || 0);
        if (height) embed.frame.style.height = `${height}px`;
      };
      const content = embed.frame?.contentDocument;
      if (content) {
        fit();
        content.addEventListener(
          'wheel',
          (event) => {
            embed.panel.scrollBy({ top: event.deltaY, left: event.deltaX });
            event.preventDefault();
          },
          { passive: false },
        );
        if (typeof ResizeObserver !== 'undefined') {
          const observer = new ResizeObserver(fit);
          observer.observe(content.documentElement);
          if (content.body) observer.observe(content.body);
        }
      }
    });
    embed.frame.src = ui.routes[routeKey];
    embed.body.replaceChildren(loading, embed.frame);
  } catch (error) {
    embed.body.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
  }
}

export function init() {
  const backdrop = document.getElementById('settings-backdrop');
  const definitions = [
    { id: 'subusage', routeKey: '', renderer: subusageView.render },
    { id: 'model-settings', routeKey: '', renderer: null },
    { id: 'memory', routeKey: '', renderer: memoryView.render },
  ];
  for (const options of definitions) {
    const embed = {
      id: options.id,
      panel: document.getElementById(`${options.id}-panel`),
      body: document.getElementById(`${options.id}-body`),
      toggle: document.getElementById(`${options.id}-toggle`),
      routeKey: options.routeKey,
      renderer: options.renderer,
      opened: false,
      frame: null,
    };
    embeds.push(embed);
    embed.toggle.addEventListener('click', () => {
      if (embed.opened) closeAll();
      else void openEmbed(embed);
    });
    document.getElementById(`${options.id}-close`).addEventListener('click', closeAll);
  }
  backdrop?.addEventListener('click', closeAll);
  initStageSwitches();
}
