// Shared chat behavior for the conversation-only practice route and detailed test route.
const $ = (id) => document.getElementById(id);
const query = new URLSearchParams(globalThis.location?.search || '');
const practiceView = document.documentElement?.dataset.view === 'practice';
const testMode = query.get('mode');
const asrOnly = !practiceView && testMode === 'asr';
const llmOnly = !practiceView && testMode === 'llm';
const noStages = !practiceView && testMode === 'off';
const { checked, wav } = SpeechTools;
const speechClient = new SpeechClient();
for (const id of ['enable-asr', 'enable-llm', 'enable-tts', 'auto-send', 'assistant-practice-toggle'])
  SpeechTools.toggle($(id));
const preferencesKey = SpeechTools.preferencesKey;
const hostedView = document.documentElement?.dataset?.hosted === 'true';
const standalonePractice = practiceView && !hostedView;
const modelScope = standalonePractice ? 'practice' : 'workbench';
function readPreferences() {
  try {
    const value = JSON.parse(globalThis.localStorage?.getItem(preferencesKey) || '{}');
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  } catch (_) {
    return {};
  }
}
let preferences = readPreferences();
let selectedSpeaker = typeof preferences.speaker === 'string' ? preferences.speaker : '';
function savedRouteModels() {
  const models = preferences.models;
  if (!models || typeof models !== 'object' || Array.isArray(models)) return {};
  const scoped = models[modelScope];
  return scoped && typeof scoped === 'object' && !Array.isArray(scoped) ? scoped : {};
}
function savePreferences() {
  const scopes = {};
  for (const name of ['practice', 'workbench']) {
    const scope = preferences.models?.[name];
    if (scope && typeof scope === 'object' && !Array.isArray(scope)) scopes[name] = scope;
  }
  scopes[modelScope] = { asr: resolvedAsr()?.id, llm: $('llm-model').value, tts: $('tts-model').value };
  preferences = {
    ...preferences,
    language: $('language').value || preferences.language,
    assistantMode: $('assistant-practice-toggle').checked ? 'practice' : 'default',
    speechStart: $('speech-start').value,
    speaker: selectedSpeaker,
    level: $('learning-level').value,
    corrections: $('correction-mode').value,
    autoSend: $('auto-send').checked,
    models: scopes,
  };
  try {
    globalThis.localStorage?.setItem(preferencesKey, JSON.stringify(preferences));
  } catch (_) {}
}
let capabilities,
  serviceReady = false,
  llmModel,
  stageInfo = {},
  speakerProfiles = [],
  defaultSpeaker = '';
function fixedDisplay(id, text) {
  const element = $(id);
  if (!element) return;
  element.textContent = text || 'Not set';
  element.title = text || '';
}
function renderStageInfo() {
  const selected = modelCatalog?.selected || {};
  const asr = modelCatalog?.asr?.find((row) => row.id === (resolvedAsr()?.id || selected.asr));
  if (asr) {
    fixedDisplay('asr-runtime', asr.framework);
    fixedDisplay('asr-model-display', asr.label);
  }
  const llm = modelCatalog?.llm?.find((row) => row.id === ($('llm-model')?.value || selected.llm));
  if (llm) fixedDisplay('llm-model-display', llm.label);
  const ttsId = $('tts-model')?.value || selected.tts;
  const tts = modelCatalog?.tts?.find((row) => row.id === ttsId);
  if (tts) {
    fixedDisplay('tts-runtime', 'AudioCpp');
    fixedDisplay('tts-model-display', tts.label);
  }
  for (const stage of ['image', 'video']) {
    if (!stageInfo[stage]) continue;
    fixedDisplay(`${stage}-runtime`, stageInfo[stage].runtime);
    fixedDisplay(`${stage}-model-display`, stageInfo[stage].model);
  }
  for (const [kind, prefix] of [
    ['image', 'image'],
    ['videogen', 'video'],
  ]) {
    const choice = modelCatalog?.[kind]?.find((row) => row.id === modelCatalog.selected?.[kind]);
    if (!choice) continue;
    fixedDisplay(`${prefix}-runtime`, choice.runtime);
    fixedDisplay(`${prefix}-model-display`, choice.label);
  }
}
let pendingTtsDefault = null;
let imageMode = 'off';
const IMAGE_MODE_LABELS = { off: 'Off', user: 'User', llm: 'LLM' };
function setImageMode(mode) {
  imageMode = Object.hasOwn(IMAGE_MODE_LABELS, mode) ? mode : 'off';
  const button = $('enable-image');
  if (!button) return;
  const label = `Image: ${IMAGE_MODE_LABELS[imageMode]}`;
  button.textContent = label;
  button.dataset.imageMode = imageMode;
  button.setAttribute?.('aria-label', `Image source: ${IMAGE_MODE_LABELS[imageMode]}`);
  button.title = `Image source: ${IMAGE_MODE_LABELS[imageMode]}`;
  button.ariaPressed = String(imageMode !== 'off');
}
function cycleImageMode() {
  const button = $('enable-image');
  if (button.disabled) return;
  const next = imageMode === 'off' ? 'user' : imageMode === 'user' ? 'llm' : 'off';
  setImageMode(next);
  return stagesChanged('enable-image');
}
$('enable-asr').checked = !llmOnly && !noStages;
$('enable-llm').checked = !asrOnly && !noStages;
$('enable-tts').checked = !asrOnly && !llmOnly && !noStages;
setImageMode(!asrOnly && !noStages ? 'llm' : 'off');
$('auto-send').checked = preferences.autoSend ?? true;
const savedCorrection =
  preferences.corrections === true ? 'brief' : preferences.corrections === false ? 'none' : preferences.corrections;
$('correction-mode').value = ['brief', 'full', 'none'].includes(savedCorrection) ? savedCorrection : 'brief';
$('learning-level').value = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'].includes(preferences.level) ? preferences.level : 'A2';
$('speech-start').value = preferences.speechStart === 'sentence' ? 'sentence' : 'full_reply';
$('assistant-practice-toggle').checked = preferences.assistantMode !== 'default';
$('asr-silence').oninput = () => {
  $('asr-silence-value').textContent = `${$('asr-silence').value} ms`;
};
function updateAssistantMode() {
  const practice = $('assistant-practice-toggle').checked;
  $('learning-level').disabled = !practice;
  $('correction-mode').disabled = !practice;
  renderPracticePrompt();
}
updateAssistantMode();
const pageView = document.documentElement?.dataset?.view;
const viewPages = globalThis.SPEECH_VIEWS || [];
const viewPage = viewPages.find((item) => item.view === pageView);
const viewTitle = viewPage?.label || '';
document.title = viewTitle;
$('workspace-title').textContent = viewTitle;
const practicePage = viewPages.find((item) => item.view === 'practice');
if (practicePage) {
  if ($('assistant-practice-toggle')) $('assistant-practice-toggle').textContent = `${practicePage.label} prompt`;
  if ($('language-settings-title')) $('language-settings-title').textContent = `${practicePage.label} prompt and supported languages`;
  if ($('practice-prompt-label')) $('practice-prompt-label').textContent = `${practicePage.label} prompt`;
}
if (pageView === 'comparison' && $('comparison-title')) $('comparison-title').textContent = viewTitle;
let lifecycleStages = null;
function lifecycleChanged(snapshot) {
  lifecycleStages = snapshot?.stages || null;
  if (document.documentElement?.dataset?.hosted !== 'true' || !lifecycleStages || pageView === 'test') {
    syncMessageActions();
    return;
  }
  for (const [stage, id] of [
    ['asr', 'enable-asr'],
    ['llm', 'enable-llm'],
    ['tts', 'enable-tts'],
  ]) {
    const info = lifecycleStages[stage];
    if (!info || !$(id)) continue;
    $(id).checked = (info.mode || 'load-on-first') !== 'unloaded';
  }
  if (capabilities) refreshLanguages();
  if (typeof refreshCaptureButton === 'function') refreshCaptureButton();
  syncMessageActions();
}
let measurementHistory = [];
const seconds = (milliseconds) => `${(milliseconds / 1000).toFixed(3)} s`;
function compactMeasurements() {
  const rows = [];
  for (let index = 0; index < measurementHistory.length;) {
    const current = measurementHistory[index],
      next = measurementHistory[index + 1];
    const turn = [current, next].find((row) => row?.stage === 'Turn including playback');
    const overlap = [current, next].find(
      (row) => row?.stage === 'TTS response' && row.result === 'reply pipeline including overlap',
    );
    if (
      turn &&
      overlap &&
      [current, next].every(
        (row) =>
          row?.stage === 'Turn including playback' ||
          (row?.stage === 'TTS response' && row.result === 'reply pipeline including overlap'),
      )
    ) {
      const failure = [turn, overlap].find((row) => String(row.result).startsWith('failed'));
      rows.push({ ...turn, result: failure?.result || 'complete · TTS response overlaps this turn' });
      index += 2;
      continue;
    }
    if (
      next &&
      current.model === next.model &&
      new Set([current.stage, next.stage]).size === 2 &&
      [current.stage, next.stage].includes('LLM request') &&
      [current.stage, next.stage].includes('LLM reply')
    ) {
      const server = current.stage === 'LLM request' ? current : next;
      const browser = current.stage === 'LLM reply' ? current : next;
      const failure = [server, browser].find((row) => String(row.result).startsWith('failed'));
      rows.push({
        stage: 'LLM',
        model: current.model,
        milliseconds: browser.milliseconds,
        result:
          failure?.result ||
          `1 request · server ${seconds(server.milliseconds)} · browser ${seconds(browser.milliseconds)}`,
      });
      index += 2;
      continue;
    }
    if (current.stage.endsWith(' request')) {
      let end = index + 1;
      while (
        end < measurementHistory.length &&
        measurementHistory[end].stage === current.stage &&
        measurementHistory[end].model === current.model
      )
        end++;
      const group = measurementHistory.slice(index, end);
      if (group.length > 1) {
        const breakdown = group.map((row) => seconds(row.milliseconds)).join(' + ');
        const outcomes = [...new Set(group.map((row) => row.result))].join(', ');
        rows.push({
          ...current,
          stage: `${current.stage} ×${group.length}`,
          milliseconds: group.reduce((total, row) => total + row.milliseconds, 0),
          result: `${group.length} requests · ${breakdown}${outcomes ? ` · ${outcomes}` : ''}`,
        });
        index = end;
        continue;
      }
    }
    rows.push(current);
    index++;
  }
  return rows;
}
function renderMeasurements() {
  $('measurement-rows').replaceChildren(
    ...compactMeasurements().map((value) => {
      const row = document.createElement('tr');
      if (String(value.result).includes('failed')) row.dataset.state = 'failed';
      else if (value.result === 'canceled') row.dataset.state = 'canceled';
      for (const text of [value.stage, value.model || 'Not recorded', seconds(value.milliseconds), value.result]) {
        const cell = document.createElement('td');
        cell.textContent = text;
        row.append(cell);
      }
      return row;
    }),
  );
}
function record(stage, milliseconds, result = 'complete', model = 'Not recorded') {
  measurementHistory.unshift({ stage, model: model || 'Not recorded', milliseconds, result });
  measurementHistory.length = Math.min(measurementHistory.length, 30);
  renderMeasurements();
}
function modelFor(stage) {
  const role = stage.toLowerCase().split(' ')[0];
  if (role === 'llm') return llmModel || 'Not recorded';
  if (role === 'tts') return modelCatalog?.selected.tts || capabilities?.tts.model || 'Not recorded';
  if (role === 'asr')
    return (
      modelCatalog?.asr.find((row) => row.id === modelCatalog.selected.asr)?.model_id ||
      capabilities?.asr.model ||
      'Not recorded'
    );
  if (role === 'image') return stageInfo.image?.model || 'Not recorded';
  if (role === 'video') return stageInfo.video?.model || 'Not recorded';
  return (
    ['llm', 'tts']
      .filter((key) => $(key === 'llm' ? 'enable-llm' : 'enable-tts').checked)
      .map(modelFor)
      .join(' → ') || 'No model'
  );
}
function cleanAssistantText(text) {
  return text.replace(/\s+([\p{Pe}\p{Pf},.;:!?...%‰])/gu, '$1');
}
const measured = (stage, operation) => {
  const model = modelFor(stage); // Capture before the request; model changes must not relabel history.
  return SpeechTools.measure(stage, operation, (name, elapsed, result) => record(name, elapsed, result, model));
};
$('clear-metrics').onclick = () => {
  measurementHistory = [];
  renderMeasurements();
};
let messages = [],
  audioContext,
  microphone,
  source,
  recorder,
  timer,
  chunks = [],
  recording = false;
let playbackUrl,
  turnController,
  captureEpoch = 0,
  captureStarting = false;
const MESSAGE_ICON_NS = 'http://www.w3.org/2000/svg';
function messageIcon(kind) {
  if (typeof document.createElementNS !== 'function') return null;
  const svg = document.createElementNS(MESSAGE_ICON_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  const shapes =
    kind === 'tts'
      ? [
          ['path', { d: 'M4 9v6h4l5 4V5L8 9H4z' }],
          ['path', { d: 'M16 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11' }],
        ]
      : [
          ['rect', { x: '3', y: '4', width: '18', height: '16', rx: '2' }],
          ['circle', { cx: '8', cy: '9', r: '1.5' }],
          ['path', { d: 'm21 15-5-5L5 20' }],
        ];
  for (const [tag, attributes] of shapes) {
    const shape = document.createElementNS(MESSAGE_ICON_NS, tag);
    for (const [name, value] of Object.entries(attributes)) shape.setAttribute(name, value);
    svg.append(shape);
  }
  return svg;
}
function stageAvailable(stage) {
  const info = lifecycleStages?.[stage];
  return !info || (info.mode || 'load-on-first') !== 'unloaded';
}
function messageTtsEnabled() {
  return stageAvailable('tts');
}
function messageImageEnabled() {
  if (!stageAvailable('image')) return false;
  if (typeof globalThis.SpeechMedia?.imageEnabled === 'function') return globalThis.SpeechMedia.imageEnabled();
  return typeof globalThis.SpeechMedia?.generateImage === 'function';
}
function wantsOutput() {
  return $('enable-llm').checked || $('enable-tts').checked || imageRequestEnabled();
}
function imageRequestEnabled() {
  if (
    pageView !== 'test' ||
    imageMode === 'off' ||
    !messageImageEnabled() ||
    typeof globalThis.SpeechMedia?.generateImage !== 'function'
  )
    return false;
  return imageMode === 'user' || $('enable-llm').checked;
}
function syncMessageActions() {
  const history = $('history');
  if (!history || typeof history.querySelectorAll !== 'function') return;
  for (const button of history.querySelectorAll('.message-actions button')) {
    button.disabled = busy || (button.dataset?.action === 'tts' ? !messageTtsEnabled() : !messageImageEnabled());
  }
}
function renderConversation(entries = messages) {
  const history = $('history');
  if (!history) return;
  const nodes = entries.map((message) => {
    const wrap = document.createElement('div');
    wrap.className = 'msg';
    wrap.dataset.role = message.role;
    const row = document.createElement('div');
    row.className = 'msg-row';
    const role = document.createElement('span');
    role.className = 'msg-role';
    const assistant = pageView === 'test' ? selectedSpeakerProfile()?.label || 'Speaker' : 'Tutor';
    role.textContent = `${message.role === 'user' ? 'You' : assistant}: `;
    const text = document.createElement('div');
    text.className = 'text';
    text.textContent = message.content;
    row.append(role, text);
    if (pageView === 'test') {
      const actions = document.createElement('div');
      actions.className = 'message-actions';
      actions.setAttribute?.('role', 'group');
      actions.setAttribute?.('aria-label', 'Message actions');
      const ttsButton = document.createElement('button');
      ttsButton.type = 'button';
      ttsButton.className = 'icon-button';
      ttsButton.setAttribute?.('aria-label', 'Generate TTS');
      ttsButton.title = 'Generate TTS';
      ttsButton.dataset.action = 'tts';
      ttsButton.onclick = () => generateMessageTts(message);
      const ttsIcon = messageIcon('tts');
      if (ttsIcon) ttsButton.append(ttsIcon);
      const imageButton = document.createElement('button');
      imageButton.type = 'button';
      imageButton.className = 'icon-button';
      imageButton.setAttribute?.('aria-label', 'Generate image');
      imageButton.title = 'Generate image';
      imageButton.dataset.action = 'image';
      imageButton.onclick = () => generateMessageImage(message);
      const imageIcon = messageIcon('image');
      if (imageIcon) imageButton.append(imageIcon);
      actions.append(ttsButton, imageButton);
      row.append(actions);
    }
    wrap.append(row);
    if (message.image) {
      const image = document.createElement('img');
      image.className = 'message-image';
      image.src = message.image;
      image.alt = 'Generated image';
      wrap.append(image);
    }
    return wrap;
  });
  history.replaceChildren(...nodes);
  syncMessageActions();
}
async function generateMessageTts(message) {
  if (busy || !messageTtsEnabled()) return;
  let profile;
  try {
    profile = selectedLanguage();
  } catch (error) {
    status(error.message);
    return;
  }
  const controller = new AbortController();
  turnController = controller;
  setBusy(true);
  globalThis.SpeechLifecycle?.loading?.('tts');
  status('Generating TTS...');
  try {
    await measured('TTS response', () =>
      speechClient.say(message.content, profile, controller.signal, speechOptions()),
    );
    status('Ready.');
  } catch (error) {
    status(error.name === 'AbortError' ? 'Response canceled.' : error.message);
  } finally {
    if (turnController === controller) turnController = null;
    setBusy(false);
    globalThis.SpeechLifecycle?.refresh?.().catch(() => {});
  }
}
async function generateMessageImage(message) {
  if (busy || !messageImageEnabled() || typeof globalThis.SpeechMedia?.generateImage !== 'function') return;
  const controller = new AbortController();
  turnController = controller;
  setBusy(true);
  globalThis.SpeechLifecycle?.loading?.('image');
  status('Generating image...');
  const image = imageRequestFor(message.content);
  try {
    await measured('Image request', () =>
      globalThis.SpeechMedia.generateImage({
        signal: controller.signal,
        prompt: image.prompt,
        loras: image.loras,
        onImage: (src) => {
          message.image = src;
        },
      }),
    );
    renderConversation();
    status('Ready.');
  } catch (error) {
    status(error.name === 'AbortError' ? 'Response canceled.' : error.message);
  } finally {
    if (turnController === controller) turnController = null;
    setBusy(false);
    globalThis.SpeechLifecycle?.refresh?.().catch(() => {});
  }
}
function buttonLabel(button, label) {
  button.ariaLabel = label;
  button.title = label;
}
function refreshCaptureButton() {
  const active = recording || captureStarting;
  buttonLabel($('record'), active ? 'Stop microphone' : automatic ? 'Start listening' : 'Record a turn');
  $('record').ariaPressed = String(active);
  $('record').disabled = !active && (busy || replaying || !serviceReady || !$('enable-asr').checked);
  const replay = $('upload-turns');
  if (replay) replay.disabled = replaying || busy || !automatic || !serviceReady || !$('enable-asr').checked;
}
function selectedLanguage() {
  const profile = languageProfiles[$('language').value];
  if (!profile) throw new Error('Choose an available language for enabled stages');
  return profile;
}
function practicePrompt() {
  const language = selectedLanguage().label;
  const correction =
    {
      brief: 'Offer at most one brief correction when useful.',
      full: 'Correct my language fully: list each mistake and show the corrected sentence.',
      none: 'Do not correct my language unless I ask.',
    }[$('correction-mode').value] || '';
  return `Help me practice conversation in ${language === 'Detect automatically' ? 'the language I use' : language}. Use CEFR ${$('learning-level').value || 'A2'} vocabulary and grammar. Keep replies to one or two short sentences and ask one follow-up question. ${correction}`;
}
function renderPracticePrompt() {
  if (!$('practice-prompt')) return;
  let shown = 'Uses model default prompt';
  if ($('assistant-practice-toggle').checked) {
    try {
      shown = practicePrompt();
    } catch (_) {
      shown = 'Choose an available speech language';
    }
  }
  const promptBox = $('practice-prompt');
  promptBox.value = shown;
  if (promptBox.style) promptBox.style.height = 'auto';
  if (promptBox.scrollHeight > 0) promptBox.style.height = `${promptBox.scrollHeight}px`;
}
