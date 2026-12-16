import { api } from './api.js';
import { el, modelText } from './components.js';

let panel, body, backdrop, toggle, opened = false;
let actionBusy = false;
let stageBusy = false;
let stageSelects = [];
let stagePrioritySelects = [];
let lastLifecycle = null;
const IMAGE_KEY = 'workbench-image-on-demand';
const embeds = [];

function syncImageAvailability(lifecycle) {
  const value = (lifecycle?.stages?.image?.mode || 'on_demand_load') === 'unloaded' ? '0' : '1';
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
    select.value = info.mode || 'on_demand_load';
    select.disabled = stageBusy || actionBusy || info.state === 'loading';
  }
  for (const select of stagePrioritySelects) {
    const info = lastLifecycle?.stages?.[select.dataset.stage];
    if (!info) {
      select.disabled = true;
      continue;
    }
    select.value = String(info.priority || 3);
    select.disabled = stageBusy || actionBusy || info.state === 'loading';
  }
  syncImageAvailability(lastLifecycle);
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
  if (stageBusy || actionBusy) return;
  const stage = select.dataset.stage;
  const mode = select.value;
  stageBusy = true;
  syncStageModes();
  try {
    await api.speechStage(stage, mode);
  } catch (error) {
    select.title = error instanceof Error ? error.message : String(error);
  } finally {
    stageBusy = false;
    await refreshStageModes();
    if (opened) void load();
  }
}

async function changeStagePriority(select) {
  if (stageBusy || actionBusy) return;
  const stage = select.dataset.stage;
  const priority = Number(select.value);
  stageBusy = true;
  syncStageModes();
  try {
    await api.speechStagePriority(stage, priority);
  } catch (error) {
    select.title = error instanceof Error ? error.message : String(error);
  } finally {
    stageBusy = false;
    await refreshStageModes();
    if (opened) void load();
  }
}

function initStageSwitches() {
  stageSelects = [...document.querySelectorAll('.stage-mode[data-stage]')];
  stagePrioritySelects = [...document.querySelectorAll('.stage-priority[data-stage]')];
  for (const select of stageSelects) select.addEventListener('change', () => void changeStageMode(select));
  for (const select of stagePrioritySelects) {
    select.addEventListener('change', () => void changeStagePriority(select));
  }
  void refreshStageModes();
  setInterval(() => void refreshStageModes(), 5000);
}

function setActionBusy(busy) {
  actionBusy = busy;
  for (const button of body.querySelectorAll('button')) button.disabled = busy;
  syncStageModes();
}

async function runAction(action) {
  if (actionBusy) return;
  setActionBusy(true);
  try {
    await action();
    await load();
  } catch (error) {
    showError(error);
  } finally {
    setActionBusy(false);
  }
}

function setOpen(panelElement, toggleElement, open) {
  panelElement.setAttribute('aria-hidden', String(!open));
  toggleElement.setAttribute('aria-expanded', String(open));
}

function close() {
  opened = false;
  setOpen(panel, toggle, false);
  backdrop.hidden = true;
}

function open() {
  for (const embed of embeds) {
    embed.opened = false;
    setOpen(embed.panel, embed.toggle, false);
  }
  opened = true;
  setOpen(panel, toggle, true);
  backdrop.hidden = false;
  void load();
}

async function openEmbed(embed) {
  close();
  for (const other of embeds) {
    other.opened = false;
    setOpen(other.panel, other.toggle, false);
  }
  embed.opened = true;
  setOpen(embed.panel, embed.toggle, true);
  backdrop.hidden = false;
  if (embed.frame) return;
  const loading = el('p', { class: 'muted', text: 'Loading...' });
  embed.body.replaceChildren(loading);
  try {
    const ui = await api.ui();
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

function closeAll() {
  close();
  for (const embed of embeds) {
    embed.opened = false;
    setOpen(embed.panel, embed.toggle, false);
  }
  backdrop.hidden = true;
}

function showError(error) {
  body.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
}

function option(row, selectedId) {
  const choice = el('option', { value: row.id, text: row.label + (row.available ? '' : ' (unavailable)') });
  if (!row.available) choice.disabled = true;
  if (row.id === selectedId) choice.selected = true;
  return choice;
}

function formValue(id) {
  const element = document.getElementById(id);
  return element instanceof HTMLInputElement || element instanceof HTMLSelectElement ? element.value : undefined;
}

async function load() {
  body.replaceChildren(el('p', { class: 'muted', text: 'Loading...' }));
  try {
    const [catalog, lifecycle, services, ui] = await Promise.all([
      api.speechModels(),
      api.speechLifecycle(),
      api.services(),
      api.ui(),
    ]);
    syncStageModes(lifecycle);
    renderSettings(catalog, services, ui);
  } catch (error) {
    showError(error);
  }
}

function serviceState(services, serviceId) {
  const row = (services || []).find((service) => service.id === serviceId);
  if (!row) return 'unknown';
  return row.ready ? 'ready' : row.listening ? 'listening' : 'not ready';
}

function combinationAction(name) {
  return runAction(() => api.speechCombination(name));
}

function serviceAction(serviceId, action) {
  return runAction(() => api.action(serviceId, action));
}

function stageSection({ title, state = '', control, buttons = [] }) {
  return el(
    'section',
    { class: 'settings-stage' },
    el('div', { class: 'stage-head' }, el('h3', { text: title }), ...(state ? [el('span', { class: 'muted', text: state })] : [])),
    control,
    ...(buttons.length ? [el('div', { class: 'stage-buttons' }, ...buttons)] : []),
  );
}

function renderSettings(catalog, services, ui) {
  const selected = catalog.selected || {};
  const sections = [];
  const selectStages = [];

  for (const stage of ui.stages) {
    if (stage.control === 'select') {
      const rows = catalog[stage.id];
      if (!rows?.length) continue;
      const select = el('select', { id: `wb-${stage.id}-model` });
      for (const row of rows) select.append(option(row, selected[stage.id]));
      sections.push(stageSection({ title: stage.title, control: el('label', { text: 'Model' }, select) }));
      selectStages.push(stage.id);
    } else {
      sections.push(
        stageSection({
          title: stage.title,
          control: el('p', { class: 'muted', text: modelText(stage.model, stage.framework) }),
        }),
      );
    }
  }

  const apply = el('button', {
    type: 'button',
    text: 'Apply model choices',
    class: 'apply-models',
    onclick: () => {
      const choices = Object.fromEntries(
        selectStages.map((stageId) => [stageId, formValue(`wb-${stageId}-model`)]),
      );
      void runAction(() => api.speechSelect(choices));
    },
  });

  const coding = stageSection({
    title: ui.coding.title,
    state: serviceState(services, ui.coding.service_id),
    control: el('p', { class: 'muted', text: modelText(ui.coding.model, ui.coding.framework) }),
    buttons: [
      el('button', {
        type: 'button',
        text: 'Start',
        onclick: () => void serviceAction(ui.coding.service_id, 'start'),
      }),
      el('button', {
        type: 'button',
        text: 'Stop',
        onclick: () => void serviceAction(ui.coding.service_id, 'stop'),
      }),
    ],
  });

  const combination = stageSection({
    title: 'Combination',
    state: '',
    control: el(
      'div',
      { class: 'stage-buttons' },
      ...ui.combinations.map((name) =>
        el('button', { type: 'button', text: name, onclick: () => void combinationAction(name) }),
      ),
    ),
    buttons: [],
  });

  body.replaceChildren(
    combination,
    el('div', { class: 'settings-group' }, ...sections, el('p', { class: 'actions' }, apply)),
    coding,
  );
  if (actionBusy) for (const button of body.querySelectorAll('button')) button.disabled = true;
}

export function init() {
  panel = document.getElementById('settings-panel');
  body = document.getElementById('settings-body');
  backdrop = document.getElementById('settings-backdrop');
  toggle = document.getElementById('settings-toggle');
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
  toggle.addEventListener('click', () => (opened ? closeAll() : open()));
  document.getElementById('settings-close').addEventListener('click', closeAll);
  backdrop.addEventListener('click', closeAll);
  initStageSwitches();
}
