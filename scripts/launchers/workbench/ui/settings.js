import { api } from './api.js';
import { el } from './components.js';

let stageBusy = false;
let stageSelects = [];
let stagePrioritySelects = [];
let stageModelSelects = [];
let combinationSelect;
let loadCombinationButton;
let resetButton;
let lastLifecycle = null;
let modelCatalog = null;
let uiMetadata = null;
let selectedCombination = '';
const IMAGE_KEY = 'workbench-image-on-demand';
const embeds = [];

const busy = () => stageBusy;

function syncImageAvailability(lifecycle) {
  const value = (lifecycle?.stages?.image?.mode || 'load_on_first') === 'unloaded' ? '0' : '1';
  try {
    if (localStorage.getItem(IMAGE_KEY) !== value) localStorage.setItem(IMAGE_KEY, value);
  } catch {
    // Storage unavailable: the backend still blocks unloaded image requests.
  }
}

function syncStageModes(lifecycle) {
  if (lifecycle) lastLifecycle = lifecycle;
  for (const select of stageSelects) {
    const info = lastLifecycle?.stages?.[select.dataset.stage];
    if (!info) {
      select.disabled = true;
      continue;
    }
    select.value = info.mode || 'load_on_first';
    select.disabled = busy() || info.state === 'loading';
  }
  for (const select of stagePrioritySelects) {
    const info = lastLifecycle?.stages?.[select.dataset.stage];
    if (!info) {
      select.disabled = true;
      continue;
    }
    select.value = String(info.priority || 3);
    select.disabled = busy() || info.state === 'loading';
  }
  for (const select of stageModelSelects) {
    select.disabled = busy() || !select.options.length;
  }
  if (combinationSelect) {
    combinationSelect.value = selectedCombination;
    combinationSelect.disabled = busy() || !(uiMetadata?.combinations?.length);
  }
  if (loadCombinationButton) loadCombinationButton.disabled = busy() || !selectedCombination;
  if (resetButton) resetButton.disabled = busy() || !modelCatalog;
  syncImageAvailability(lastLifecycle);
}

function option(row, selectedId) {
  const choice = el('option', { value: row.id, text: row.label + (row.available ? '' : ' (unavailable)') });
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
    select.disabled = busy() || !rows.length;
  }
}

function clearCombination() {
  selectedCombination = '';
  if (combinationSelect) combinationSelect.value = '';
  if (loadCombinationButton) loadCombinationButton.disabled = true;
}

function syncCombinations() {
  if (!combinationSelect) return;
  const names = uiMetadata?.combinations || [];
  combinationSelect.replaceChildren(
    new Option('Default', ''),
    ...names.map((name) => new Option(name, name)),
  );
  combinationSelect.value = selectedCombination;
  combinationSelect.disabled = busy() || !names.length;
  if (loadCombinationButton) loadCombinationButton.disabled = busy() || !selectedCombination;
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

async function changeStagePriority(select) {
  if (busy()) return;
  const stage = select.dataset.stage;
  const priority = Number(select.value);
  stageBusy = true;
  syncStageModes();
  try {
    await api.speechStagePriority(stage, priority);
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

async function loadCombination() {
  if (busy() || !selectedCombination) return;
  stageBusy = true;
  syncStageModes();
  try {
    await api.speechLoadCombination(selectedCombination);
  } catch (error) {
    if (loadCombinationButton) {
      loadCombinationButton.title = error instanceof Error ? error.message : String(error);
    }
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
    if (resetButton) resetButton.title = error instanceof Error ? error.message : String(error);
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
    syncHeaderModels(catalog);
    syncCombinations();
    syncStageModes(lifecycle);
  } catch (error) {
    for (const select of [...stageSelects, ...stagePrioritySelects, ...stageModelSelects]) select.disabled = true;
    if (combinationSelect) {
      combinationSelect.disabled = true;
      combinationSelect.title = error instanceof Error ? error.message : String(error);
    }
    if (loadCombinationButton) loadCombinationButton.disabled = true;
    if (resetButton) resetButton.disabled = true;
  }
}

function initStageSwitches() {
  stageSelects = [...document.querySelectorAll('.stage-mode[data-stage]')];
  stagePrioritySelects = [...document.querySelectorAll('.stage-priority[data-stage]')];
  stageModelSelects = [...document.querySelectorAll('.stage-model[data-stage]')];
  combinationSelect = document.getElementById('combination-select');
  loadCombinationButton = document.getElementById('load-combination');
  resetButton = document.getElementById('reset-models');
  for (const select of stageSelects) select.addEventListener('change', () => void changeStageMode(select));
  for (const select of stagePrioritySelects) {
    select.addEventListener('change', () => void changeStagePriority(select));
  }
  for (const select of stageModelSelects) {
    select.addEventListener('change', () => void changeStageModel(select));
  }
  combinationSelect?.addEventListener('change', () => void changeCombination(combinationSelect));
  loadCombinationButton?.addEventListener('click', () => void loadCombination());
  resetButton?.addEventListener('click', () => void resetModels());
  void loadHeader();
  void refreshStageModes();
  setInterval(() => void refreshStageModes(), 5000);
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
    const ui = uiMetadata || await api.ui();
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
  for (const [id, routeKey] of [['speech-settings', 'speech_settings']]) {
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
