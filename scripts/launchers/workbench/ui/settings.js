import { api } from './api.js';
import { el, modelText } from './components.js';

let panel, body, backdrop, toggle;
let speechPanel, speechBody, speechToggle, speechFrame;
let opened = false;
let speechOpened = false;

function open() {
  closeSpeechPanel();
  opened = true;
  panel.setAttribute('aria-hidden', 'false');
  toggle.setAttribute('aria-expanded', 'true');
  backdrop.hidden = false;
  void load();
}

function close() {
  opened = false;
  panel.setAttribute('aria-hidden', 'true');
  toggle.setAttribute('aria-expanded', 'false');
  backdrop.hidden = true;
}

function closeSpeechPanel() {
  speechOpened = false;
  speechPanel.setAttribute('aria-hidden', 'true');
  speechToggle.setAttribute('aria-expanded', 'false');
}

async function openSpeech() {
  close();
  speechOpened = true;
  speechPanel.setAttribute('aria-hidden', 'false');
  speechToggle.setAttribute('aria-expanded', 'true');
  backdrop.hidden = false;
  if (!speechFrame) {
    const loading = el('p', { class: 'muted', text: 'Loading...' });
    speechBody.replaceChildren(loading);
    try {
      const ui = await api.ui();
      speechFrame = document.createElement('iframe');
      speechFrame.className = 'speech-settings-frame';
      speechFrame.title = ui.routes.speech_settings;
      speechFrame.addEventListener('load', () => {
        loading.remove();
        try {
          speechFrame.contentDocument?.getElementById('settings-toggle')?.click();
        } catch {
          // Cross-origin or not ready: the framed page keeps its own Settings button.
        }
      });
      speechFrame.src = ui.routes.speech_settings;
      speechBody.replaceChildren(loading, speechFrame);
    } catch (error) {
      speechBody.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
    }
  }
}

function closeSpeech() {
  closeSpeechPanel();
  backdrop.hidden = true;
}

function showError(error) {
  body.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
}

function option(row, selectedId) {
  const choice = el('option', { value: row.id, text: row.label + (row.available ? '' : ' (missing)') });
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
    renderSettings(catalog, lifecycle, services, ui);
  } catch (error) {
    showError(error);
  }
}

function stageState(lifecycle, stage) {
  return lifecycle.stages?.[stage]?.state || 'unknown';
}

function serviceState(services, serviceId) {
  const row = (services || []).find((service) => service.id === serviceId);
  if (!row) return 'unknown';
  return row.ready ? 'ready' : row.listening ? 'listening' : 'down';
}

async function stageAction(stage, action) {
  try {
    await api.speechStage(stage, action);
  } catch (error) {
    showError(error);
    return;
  }
  await load();
}

async function combinationAction(name) {
  try {
    await api.speechCombination(name);
  } catch (error) {
    showError(error);
    return;
  }
  await load();
}

async function serviceAction(serviceId, action) {
  try {
    await api.action(serviceId, action);
  } catch (error) {
    showError(error);
    return;
  }
  await load();
}

function stageSection({ title, state, control, buttons }) {
  return el(
    'section',
    { class: 'settings-stage' },
    el('div', { class: 'stage-head' }, el('h3', { text: title }), el('span', { class: 'muted', text: state })),
    control,
    el('div', { class: 'stage-buttons' }, ...buttons),
  );
}

function loadButtons(stage, loadLabel = 'Load', unloadLabel = 'Unload') {
  return [
    el('button', { type: 'button', text: loadLabel, onclick: () => void stageAction(stage, 'load') }),
    el('button', { type: 'button', text: unloadLabel, onclick: () => void stageAction(stage, 'unload') }),
  ];
}

function renderSettings(catalog, lifecycle, services, ui) {
  const selected = catalog.selected || {};
  const sections = [];
  const selectStages = [];

  for (const stage of ui.stages) {
    if (stage.control === 'select') {
      const rows = catalog[stage.id];
      if (!rows?.length) continue;
      const select = el('select', { id: `wb-${stage.id}-model` });
      for (const row of rows) select.append(option(row, selected[stage.id]));
      sections.push(
        stageSection({
          title: stage.title,
          state: stageState(lifecycle, stage.id),
          control: el('label', { text: 'Model' }, select),
          buttons: loadButtons(stage.id),
        }),
      );
      selectStages.push(stage.id);
    } else {
      sections.push(
        stageSection({
          title: stage.title,
          state: stageState(lifecycle, stage.id),
          control: el('p', { class: 'muted', text: modelText(stage.model, stage.framework) }),
          buttons: loadButtons(stage.id),
        }),
      );
    }
  }

  const apply = el('button', {
    type: 'button',
    text: 'Apply model choices',
    class: 'apply-models',
    onclick: async () => {
      apply.disabled = true;
      try {
        const choices = Object.fromEntries(
          selectStages.map((stageId) => [stageId, formValue(`wb-${stageId}-model`)]),
        );
        await api.speechSelect(choices);
        await load();
      } catch (error) {
        showError(error);
      } finally {
        apply.disabled = false;
      }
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
}

export function init() {
  panel = document.getElementById('settings-panel');
  body = document.getElementById('settings-body');
  backdrop = document.getElementById('settings-backdrop');
  toggle = document.getElementById('settings-toggle');
  speechPanel = document.getElementById('speech-settings-panel');
  speechBody = document.getElementById('speech-settings-body');
  speechToggle = document.getElementById('speech-settings-toggle');
  toggle.addEventListener('click', () => (opened ? close() : open()));
  speechToggle.addEventListener('click', () => (speechOpened ? closeSpeech() : void openSpeech()));
  document.getElementById('settings-close').addEventListener('click', close);
  document.getElementById('speech-settings-close').addEventListener('click', closeSpeech);
  backdrop.addEventListener('click', () => {
    close();
    closeSpeech();
  });
}
