import { api } from './api.js';
import { el } from './components.js';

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

function openSpeech() {
  close();
  speechOpened = true;
  speechPanel.setAttribute('aria-hidden', 'false');
  speechToggle.setAttribute('aria-expanded', 'true');
  backdrop.hidden = false;
  if (!speechFrame) {
    const loading = el('p', { class: 'muted', text: 'Loading...' });
    speechFrame = document.createElement('iframe');
    speechFrame.className = 'speech-settings-frame';
    speechFrame.title = '/test/?embed=settings';
    speechFrame.addEventListener('load', () => {
      loading.remove();
      try {
        speechFrame.contentDocument?.getElementById('settings-toggle')?.click();
      } catch {
        // Cross-origin or not ready: the framed page keeps its own Settings button.
      }
    });
    speechFrame.src = '/test/?embed=settings';
    speechBody.replaceChildren(loading, speechFrame);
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

function modelText(name, framework) {
  return name ? `${name} (${framework})` : framework;
}

function formValue(id) {
  const element = document.getElementById(id);
  return element instanceof HTMLInputElement || element instanceof HTMLSelectElement ? element.value : undefined;
}

async function load() {
  body.replaceChildren(el('p', { class: 'muted', text: 'Loading...' }));
  try {
    const [catalog, lifecycle, services] = await Promise.all([
      api.speechModels(),
      api.speechLifecycle(),
      api.services(),
    ]);
    renderSettings(catalog, lifecycle, services);
  } catch (error) {
    showError(error);
  }
}

function stageState(lifecycle, stage) {
  return lifecycle.stages?.[stage]?.state || 'unknown';
}

function strataState(services) {
  const row = (services || []).find((service) => service.id === 'strata');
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

const COMBINATIONS = [
  'language_llm_tts_asr',
  'llm_tts_asr',
  'llm_tts',
  'llm_tts_image',
  'llm_image',
  'llm_tts_on_demand_image',
  'llm_on_demand_tts',
  'llm_on_demand_image',
  'video',
];

async function combinationAction(name) {
  try {
    await api.speechCombination(name);
  } catch (error) {
    showError(error);
    return;
  }
  await load();
}

async function serviceAction(action) {
  try {
    await api.action('strata', action);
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

function renderSettings(catalog, lifecycle, services) {
  const selected = catalog.selected || {};
  const models = lifecycle.models || {};
  const sections = [];

  for (const kind of ['asr', 'tts', 'llm']) {
    const rows = catalog[kind];
    if (!rows?.length) continue;
    const select = el('select', { id: `wb-${kind}-model` });
    for (const row of rows) select.append(option(row, selected[kind]));
    sections.push(
      stageSection({
        title: kind.toUpperCase(),
        state: stageState(lifecycle, kind),
        control: el('label', { text: 'Model' }, select),
        buttons: loadButtons(kind),
      }),
    );
  }

  sections.push(
    stageSection({
      title: 'Image',
      state: stageState(lifecycle, 'image'),
      control: el('p', { class: 'muted', text: modelText(models.image, 'sd.cpp') }),
      buttons: loadButtons('image'),
    }),
    stageSection({
      title: 'Video',
      state: stageState(lifecycle, 'video'),
      control: el('p', { class: 'muted', text: modelText(models.video, 'ComfyUI') }),
      buttons: loadButtons('video'),
    }),
  );

  const apply = el('button', {
    type: 'button',
    text: 'Apply model choices',
    class: 'apply-models',
    onclick: async () => {
      apply.disabled = true;
      try {
        await api.speechSelect({
          asr: formValue('wb-asr-model'),
          tts: formValue('wb-tts-model'),
          llm: formValue('wb-llm-model'),
        });
        await load();
      } catch (error) {
        showError(error);
      } finally {
        apply.disabled = false;
      }
    },
  });

  const coding = stageSection({
    title: 'Coding LLM',
    state: strataState(services),
    control: el('p', { class: 'muted', text: modelText(lifecycle.coding_model, 'Strata') }),
    buttons: [
      el('button', { type: 'button', text: 'Start', onclick: () => void serviceAction('start') }),
      el('button', { type: 'button', text: 'Stop', onclick: () => void serviceAction('stop') }),
    ],
  });

  const combination = stageSection({
    title: 'Combination',
    state: '',
    control: el(
      'div',
      { class: 'stage-buttons' },
      ...COMBINATIONS.map((name) =>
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
  speechToggle.addEventListener('click', () => (speechOpened ? closeSpeech() : openSpeech()));
  document.getElementById('settings-close').addEventListener('click', close);
  document.getElementById('speech-settings-close').addEventListener('click', closeSpeech);
  backdrop.addEventListener('click', () => {
    close();
    closeSpeech();
  });
}
