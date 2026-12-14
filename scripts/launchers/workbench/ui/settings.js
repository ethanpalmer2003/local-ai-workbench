import { api } from './api.js';
import { el } from './components.js';

let panel, body, backdrop, toggle;
let opened = false;

function open() {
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

function option(row, selectedId) {
  const choice = el('option', { value: row.id, text: row.label + (row.available ? '' : ' (missing)') });
  if (!row.available) choice.disabled = true;
  if (row.id === selectedId) choice.selected = true;
  return choice;
}

async function load() {
  try {
    const [catalog, lifecycle] = await Promise.all([api.speechModels(), api.speechLifecycle()]);
    renderSettings(catalog, lifecycle);
  } catch (error) {
    body.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
  }
}

function renderSettings(catalog, lifecycle) {
  const selected = catalog.selected || {};
  const fields = [];
  for (const kind of ['asr', 'tts', 'llm']) {
    const rows = catalog[kind];
    if (!rows?.length) continue;
    const select = el('select', { id: `wb-${kind}-model` });
    for (const row of rows) select.append(option(row, selected[kind]));
    fields.push(el('label', { text: kind.toUpperCase() }, select));
  }
  const apply = el('button', {
    type: 'button',
    text: 'Apply model choices',
    onclick: async () => {
      apply.disabled = true;
      try {
        await api.speechSelect({
          asr: document.getElementById('wb-asr-model')?.value,
          tts: document.getElementById('wb-tts-model')?.value,
          llm: document.getElementById('wb-llm-model')?.value,
        });
        await load();
      } catch (error) {
        body.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
      } finally {
        apply.disabled = false;
      }
    },
  });
  const stages = [];
  for (const [stage, label] of [['asr', 'ASR'], ['tts', 'TTS'], ['llm', 'LLM'], ['image', 'Image'], ['all', 'All']]) {
    stages.push(
      el('button', {
        type: 'button',
        text: `Load ${label}`,
        onclick: () => void stageAction(stage, 'load'),
      }),
      el('button', {
        type: 'button',
        text: `Unload ${label}`,
        onclick: () => void stageAction(stage, 'unload'),
      }),
    );
  }
  body.replaceChildren(
    ...fields,
    el('p', { class: 'actions' }, apply),
    el('p', { class: 'actions' }, ...stages),
    el('p', { class: 'muted', text: lifecycleText(lifecycle) }),
  );
}

function lifecycleText(lifecycle) {
  const stages = lifecycle.stages;
  if (stages && typeof stages === 'object') {
    const parts = Object.entries(stages).map(([name, value]) => `${name.toUpperCase()} ${value.state || value}`);
    if (parts.length) return parts.join(' · ');
  }
  return lifecycle.summary || JSON.stringify(lifecycle);
}

async function stageAction(stage, action) {
  try {
    await api.speechStage(stage, action);
  } catch (error) {
    body.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
    return;
  }
  await load();
}

export function init() {
  panel = document.getElementById('settings-panel');
  body = document.getElementById('settings-body');
  backdrop = document.getElementById('settings-backdrop');
  toggle = document.getElementById('settings-toggle');
  toggle.addEventListener('click', () => (opened ? close() : open()));
  document.getElementById('settings-close').addEventListener('click', close);
  backdrop.addEventListener('click', close);
}
