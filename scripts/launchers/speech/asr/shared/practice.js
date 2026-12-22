// Shared chat behavior for the conversation-only practice route and detailed test route.
const $ = id => document.getElementById(id);
const query = new URLSearchParams(globalThis.location?.search || '');
const practiceView = document.documentElement?.dataset.view === 'practice';
const testMode = query.get('mode');
const asrOnly = !practiceView && testMode === 'asr';
const llmOnly = !practiceView && testMode === 'llm';
const noStages = !practiceView && testMode === 'off';
const {checked, wav} = SpeechTools;
const speechClient = new SpeechClient();
for (const id of ['enable-asr', 'enable-llm', 'enable-tts', 'auto-send', 'assistant-practice-toggle']) SpeechTools.toggle($(id));
const preferencesKey = SpeechTools.preferencesKey;
const hostedView = document.documentElement?.dataset?.hosted === 'true';
const standalonePractice = practiceView && !hostedView;
const modelScope = standalonePractice ? 'practice' : 'workbench';
function readPreferences() {
    try {
        const value = JSON.parse(globalThis.localStorage?.getItem(preferencesKey) || '{}');
        return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    } catch (_) { return {}; }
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
    scopes[modelScope] = {asr: resolvedAsr()?.id, llm: $('llm-model').value, tts: $('tts-model').value};
    preferences = {...preferences, language: $('language').value || preferences.language,
        assistantMode: $('assistant-practice-toggle').checked ? 'practice' : 'default',
        speechStart: $('speech-start').value, speaker: selectedSpeaker,
        level: $('learning-level').value, corrections: $('correction-mode').value,
        autoSend: $('auto-send').checked, models: scopes};
    try { globalThis.localStorage?.setItem(preferencesKey, JSON.stringify(preferences)); } catch (_) {}
}
let capabilities, serviceReady = false, llmModel, stageInfo = {}, speakerProfiles = [], defaultSpeaker = '';
function fixedDisplay(id, text) {
    const element = $(id);
    if (!element) return;
    element.textContent = text || 'Not set';
    element.title = text || '';
}
function renderStageInfo() {
    const selected = modelCatalog?.selected || {};
    const asr = modelCatalog?.asr?.find(row => row.id === (resolvedAsr()?.id || selected.asr));
    if (asr) {
        fixedDisplay('asr-runtime', asr.framework);
        fixedDisplay('asr-model-display', asr.label);
    }
    const llm = modelCatalog?.llm?.find(row => row.id === ($('llm-model')?.value || selected.llm));
    if (llm) fixedDisplay('llm-model-display', llm.label);
    const ttsId = $('tts-model')?.value || selected.tts;
    const tts = modelCatalog?.tts?.find(row => row.id === ttsId);
    if (tts) {
        fixedDisplay('tts-runtime', 'AudioCpp');
        fixedDisplay('tts-model-display', tts.label);
    }
    for (const stage of ['image', 'video']) {
        if (!stageInfo[stage]) continue;
        fixedDisplay(`${stage}-runtime`, stageInfo[stage].runtime);
        fixedDisplay(`${stage}-model-display`, stageInfo[stage].model);
    }
}
let pendingTtsDefault = null;
let imageMode = 'off';
const IMAGE_MODE_LABELS = {off: 'Off', user: 'User', llm: 'LLM'};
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
const savedCorrection = preferences.corrections === true ? 'brief' : preferences.corrections === false ? 'none' : preferences.corrections;
$('correction-mode').value = ['brief', 'full', 'none'].includes(savedCorrection) ? savedCorrection : 'brief';
$('learning-level').value = ['A1','A2','B1','B2','C1','C2'].includes(preferences.level) ? preferences.level : 'A2';
$('speech-start').value = preferences.speechStart === 'sentence' ? 'sentence' : 'full_reply';
$('assistant-practice-toggle').checked = preferences.assistantMode !== 'default';
$('asr-silence').oninput = () => { $('asr-silence-value').textContent = `${$('asr-silence').value} ms`; };
function updateAssistantMode() {
    const practice = $('assistant-practice-toggle').checked;
    $('learning-level').disabled = !practice;
    $('correction-mode').disabled = !practice;
    renderPracticePrompt();
}
updateAssistantMode();
const pageView = document.documentElement?.dataset?.view;
document.title = practiceView ? 'Language practice'
    : pageView === 'settings' ? 'Model settings'
    : pageView === 'comparison' ? 'Compare voices and models' : 'Full stack test';
$('workspace-title').textContent = practiceView ? 'Language practice' : 'Full stack test';
let lifecycleStages = null;
function lifecycleChanged(snapshot) {
    lifecycleStages = snapshot?.stages || null;
    if (document.documentElement?.dataset?.hosted !== 'true' || !lifecycleStages || pageView === 'test') {
        syncMessageActions();
        return;
    }
    for (const [stage, id] of [['asr', 'enable-asr'], ['llm', 'enable-llm'], ['tts', 'enable-tts']]) {
        const info = lifecycleStages[stage];
        if (!info || !$(id)) continue;
        $(id).checked = (info.mode || 'load_on_first') !== 'unloaded';
    }
    if (capabilities) refreshLanguages();
    if (typeof refreshCaptureButton === 'function') refreshCaptureButton();
    syncMessageActions();
}
let measurementHistory = [];
const seconds = milliseconds => `${(milliseconds / 1000).toFixed(3)} s`;
function compactMeasurements() {
    const rows = [];
    for (let index = 0; index < measurementHistory.length;) {
        const current = measurementHistory[index], next = measurementHistory[index + 1];
        const turn = [current, next].find(row => row?.stage === 'Turn including playback');
        const overlap = [current, next].find(row => row?.stage === 'TTS response' && row.result === 'reply pipeline including overlap');
        if (turn && overlap && [current, next].every(row => row?.stage === 'Turn including playback'
            || (row?.stage === 'TTS response' && row.result === 'reply pipeline including overlap'))) {
            const failure = [turn, overlap].find(row => String(row.result).startsWith('failed'));
            rows.push({...turn, result: failure?.result || 'complete · TTS response overlaps this turn'});
            index += 2;
            continue;
        }
        if (next && current.model === next.model
            && new Set([current.stage, next.stage]).size === 2
            && [current.stage, next.stage].includes('LLM request')
            && [current.stage, next.stage].includes('LLM reply')) {
            const server = current.stage === 'LLM request' ? current : next;
            const browser = current.stage === 'LLM reply' ? current : next;
            const failure = [server, browser].find(row => String(row.result).startsWith('failed'));
            rows.push({stage: 'LLM', model: current.model, milliseconds: browser.milliseconds,
                result: failure?.result || `1 request · server ${seconds(server.milliseconds)} · browser ${seconds(browser.milliseconds)}`});
            index += 2;
            continue;
        }
        if (current.stage.endsWith(' request')) {
            let end = index + 1;
            while (end < measurementHistory.length && measurementHistory[end].stage === current.stage
                && measurementHistory[end].model === current.model) end++;
            const group = measurementHistory.slice(index, end);
            if (group.length > 1) {
                const breakdown = group.map(row => seconds(row.milliseconds)).join(' + ');
                const outcomes = [...new Set(group.map(row => row.result))].join(', ');
                rows.push({...current, stage: `${current.stage} ×${group.length}`,
                    milliseconds: group.reduce((total, row) => total + row.milliseconds, 0),
                    result: `${group.length} requests · ${breakdown}${outcomes ? ` · ${outcomes}` : ''}`});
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
    $('measurement-rows').replaceChildren(...compactMeasurements().map(value => {
        const row = document.createElement('tr');
        if (String(value.result).includes('failed')) row.dataset.state = 'failed';
        else if (value.result === 'canceled') row.dataset.state = 'canceled';
        for (const text of [value.stage, value.model || 'Not recorded', seconds(value.milliseconds), value.result]) {
            const cell = document.createElement('td'); cell.textContent = text; row.append(cell);
        }
        return row;
    }));
}
function record(stage, milliseconds, result = 'complete', model = 'Not recorded') {
    measurementHistory.unshift({stage, model: model || 'Not recorded', milliseconds, result});
    measurementHistory.length = Math.min(measurementHistory.length, 30);
    renderMeasurements();
}
function modelFor(stage) {
    const role = stage.toLowerCase().split(' ')[0];
    if (role === 'llm') return llmModel || 'Not recorded';
    if (role === 'tts') return modelCatalog?.selected.tts || capabilities?.tts.model || 'Not recorded';
    if (role === 'asr') return modelCatalog?.asr.find(row => row.id === modelCatalog.selected.asr)?.model_id || capabilities?.asr.model || 'Not recorded';
    if (role === 'image') return stageInfo.image?.model || 'Not recorded';
    if (role === 'video') return stageInfo.video?.model || 'Not recorded';
    return ['llm', 'tts'].filter(key => $(key === 'llm' ? 'enable-llm' : 'enable-tts').checked).map(modelFor).join(' → ') || 'No model';
}
function cleanAssistantText(text) {
    return text.replace(/\s+([\p{Pe}\p{Pf},.;:!?...%‰])/gu, '$1');
}
const measured = (stage, operation) => {
    const model = modelFor(stage); // Capture before the request; model changes must not relabel history.
    return SpeechTools.measure(stage, operation, (name, elapsed, result) => record(name, elapsed, result, model));
};
$('clear-metrics').onclick = () => { measurementHistory = []; renderMeasurements(); };
let messages = [], audioContext, microphone, source, recorder, timer, chunks = [], recording = false;
let playbackUrl, turnController, captureEpoch = 0, captureStarting = false;
const MESSAGE_ICON_NS = 'http://www.w3.org/2000/svg';
function messageIcon(kind) {
    if (typeof document.createElementNS !== 'function') return null;
    const svg = document.createElementNS(MESSAGE_ICON_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    const shapes = kind === 'tts'
        ? [['path', {d: 'M4 9v6h4l5 4V5L8 9H4z'}],
           ['path', {d: 'M16 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11'}]]
        : [['rect', {x: '3', y: '4', width: '18', height: '16', rx: '2'}],
           ['circle', {cx: '8', cy: '9', r: '1.5'}],
           ['path', {d: 'm21 15-5-5L5 20'}]];
    for (const [tag, attributes] of shapes) {
        const shape = document.createElementNS(MESSAGE_ICON_NS, tag);
        for (const [name, value] of Object.entries(attributes)) shape.setAttribute(name, value);
        svg.append(shape);
    }
    return svg;
}
function stageAvailable(stage) {
    const info = lifecycleStages?.[stage];
    return !info || (info.mode || 'load_on_first') !== 'unloaded';
}
function messageTtsEnabled() { return stageAvailable('tts'); }
function messageImageEnabled() {
    if (!stageAvailable('image')) return false;
    if (typeof globalThis.SpeechMedia?.imageEnabled === 'function') return globalThis.SpeechMedia.imageEnabled();
    return typeof globalThis.SpeechMedia?.generateImage === 'function';
}
function wantsOutput() { return $('enable-llm').checked || $('enable-tts').checked || imageRequestEnabled(); }
function imageRequestEnabled() {
    if (pageView !== 'test' || imageMode === 'off' || !messageImageEnabled()
        || typeof globalThis.SpeechMedia?.generateImage !== 'function') return false;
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
    const nodes = entries.map(message => {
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
    try { profile = selectedLanguage(); } catch (error) { status(error.message); return; }
    const controller = new AbortController();
    turnController = controller;
    setBusy(true);
    globalThis.SpeechLifecycle?.loading?.('tts');
    status('Generating TTS...');
    try {
        await measured('TTS response', () => speechClient.say(message.content, profile, controller.signal, speechOptions()));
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
        await measured('Image request', () => globalThis.SpeechMedia.generateImage({
            signal: controller.signal, prompt: image.prompt, loras: image.loras,
            onImage: src => { message.image = src; }
        }));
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
function buttonLabel(button, label) { button.ariaLabel = label; button.title = label; }
function refreshCaptureButton() {
    const active = recording || captureStarting;
    buttonLabel($('record'), active ? 'Stop microphone' : automatic ? 'Start listening' : 'Record a turn');
    $('record').ariaPressed = String(active);
    $('record').disabled = !active && (busy || replaying || !serviceReady || !$('enable-asr').checked);
    const replay = $('upload-turns');
    if (replay) replay.disabled = replaying || busy || !automatic || !serviceReady || !$('enable-asr').checked;
}
let languageProfiles = {};
let modelCatalog;
function modelOption(label, value, available = true, reason = '') {
    const option = new Option(label + (available ? '' : ' - unavailable'), value);
    option.disabled = !available; option.title = reason; return option;
}
// Explicit Auto policy for the shared Nemotron model; never depend on catalog order.
const nemotronRuntimes = ['audiocpp-nemotron', 'nemo-speechcpp', 'parakeetcpp-nemotron-streaming'];
function asrFamily(row) { return nemotronRuntimes.includes(row.id) ? 'nemotron-3.5-streaming-0.6b' : row.id; }
function asrChoices() {
    const row = modelCatalog.asr.find(row => row.id === $('asr-model').value);
    return row ? modelCatalog.asr.filter(item => asrFamily(item) === asrFamily(row))
        .sort((a, b) => (nemotronRuntimes.indexOf(a.id) < 0 ? 100 : nemotronRuntimes.indexOf(a.id))
                     - (nemotronRuntimes.indexOf(b.id) < 0 ? 100 : nemotronRuntimes.indexOf(b.id))) : [];
}
function resolvedAsr() {
    const choices = asrChoices();
    return choices.find(row => row.id === $('asr-framework').value && row.available)
        || choices.find(row => row.available);
}
function fillAsrRuntimes() {
    const choices = asrChoices(), automatic = choices.find(row => row.available);
    const family = choices[0] && asrFamily(choices[0]);
    const preferred = preferences.asrRuntimes?.[family] || 'auto';
    $('asr-framework').replaceChildren(new Option(`Auto${automatic ? ' - ' + automatic.framework : ''}`, 'auto'),
        ...choices.map(row => modelOption(row.framework, row.id, row.available, row.reason)));
    $('asr-framework').value = choices.some(row => row.id === preferred && row.available) ? preferred : 'auto';
    $('asr-framework').title = resolvedAsr()?.model_id || '';
}
function fillAsrModels(preferred) {
    const families = new Map();
    for (const row of modelCatalog.asr) if (!families.has(asrFamily(row))) families.set(asrFamily(row), row);
    const selected = modelCatalog.asr.find(row => row.id === preferred);
    $('asr-model').replaceChildren(...[...families.values()].map(row => modelOption(row.label, row.id,
        modelCatalog.asr.some(item => asrFamily(item) === asrFamily(row) && item.available), row.reason)));
    $('asr-model').value = selected ? families.get(asrFamily(selected)).id : [...families.values()][0]?.id || '';
    fillAsrRuntimes();
}
const catalogCacheKey = 'speech-workspace.catalog.v1';
function defaultModelPicks() {
    const selected = modelCatalog?.selected || {};
    if (!standalonePractice && !(pageView === 'practice' && hostedView)) return selected;
    const practice = modelCatalog?.defaults?.practice;
    return practice && typeof practice === 'object' ? practice : selected;
}
function markModelsReady() {
    if (document.documentElement?.dataset) document.documentElement.dataset.readyModels = 'true';
}
function syncMultilingualPickers() {
    const pairs = [['practice-multilingual-asr', 'asr-model'], ['practice-multilingual-tts', 'tts-model'],
        ['practice-multilingual-llm', 'llm-model']];
    for (const [topId, settingsId] of pairs) {
        const top = $(topId), settings = $(settingsId);
        if (!top || !settings || !settings.options || typeof top.replaceChildren !== 'function') continue;
        top.replaceChildren(...[...settings.options].map(option => {
            const copy = new Option(option.textContent, option.value);
            copy.disabled = option.disabled;
            return copy;
        }));
        top.value = settings.value;
        top.disabled = settings.disabled;
        top.onchange = () => {
            settings.value = top.value;
            settings.dispatchEvent(new Event('change'));
        };
    }
}
function renderModelChoices(catalog, verified = true) {
    modelCatalog = catalog;
    const saved = savedRouteModels();
    const ignoreSaved = pageView === 'practice' && hostedView;
    const defaults = defaultModelPicks();
    const selected = modelCatalog.asr.find(row => !ignoreSaved && row.id === saved.asr && row.available)
        || modelCatalog.asr.find(row => row.id === defaults.asr && row.available)
        || modelCatalog.asr.find(row => row.id === modelCatalog.selected.asr);
    fillAsrModels(selected?.id);
    $('tts-model').replaceChildren(...modelCatalog.tts.map(row => modelOption(row.label, row.id, row.available, row.reason)));
    // - standalone practice uses multilingual defaults; workbench views follow the active selection
    const fallbackTts = [defaults.tts, modelCatalog.selected.tts]
        .find(id => modelCatalog.tts.some(row => row.id === id && row.available))
        || modelCatalog.tts.find(row => row.available)?.id || '';
    const wantedTts = !ignoreSaved && modelCatalog.tts.some(row => row.id === saved.tts && row.available)
        ? saved.tts : fallbackTts;
    $('tts-model').value = wantedTts;
    refreshTtsVoices();
    const llms = modelCatalog.llm || [];
    $('llm-model').replaceChildren(...llms.map(row => modelOption(row.label, row.id, row.available, row.reason)));
    const wantedLlm = !ignoreSaved && llms.some(row => row.id === saved.llm && row.available) ? saved.llm
        : llms.some(row => row.id === defaults.llm && row.available) ? defaults.llm
        : modelCatalog.selected.llm || '';
    $('llm-model').value = wantedLlm;
    $('llm-model').disabled = !verified || !llms.length;
    for (const id of ['asr-framework', 'asr-model', 'tts-model']) $(id).disabled = !verified;
    renderStageInfo();
    syncMultilingualPickers();
    showPendingModels();
    if (modelCatalog.error) $('model-status').textContent = `Previous setup restored: ${modelCatalog.error}`;
    markModelsReady();
}
async function loadModelChoices() {
    const response = await fetch('/practice/models', {cache: 'no-store'});
    if (!response.ok) {
        // - a page served by a plain TTS proxy has no workspace catalog; its own model list stays, and
        //   nothing here is a fault, so no status line is claimed
        if (response.status === 404 && document.documentElement.dataset.gateway !== 'practice') { markModelsReady(); return; }
        for (const [id, label] of [['asr-model', 'ASR'], ['llm-model', 'LLM']])
            $(id).replaceChildren(new Option(`${label} choices unavailable`, ''));
        if (document.documentElement.dataset.gateway === 'practice')
            $('tts-model').replaceChildren(new Option('TTS choices unavailable', ''));
        $('model-status').textContent = 'Model choices unavailable.';
        markModelsReady();
        return;
    }
    const catalog = await response.json();
    renderModelChoices(catalog);
    try { globalThis.localStorage?.setItem(catalogCacheKey, JSON.stringify(catalog)); } catch (_) {}
}
function restoreModelChoices() {
    try {
        const catalog = JSON.parse(globalThis.localStorage?.getItem(catalogCacheKey) || 'null');
        if (!catalog || !Array.isArray(catalog.asr) || !Array.isArray(catalog.tts)
            || !catalog.asr.some(row => row.id === catalog.selected?.asr)) return;
        renderModelChoices(catalog, false);
        $('model-status').textContent = '';
    } catch (_) {} // Missing, corrupt or blocked storage never prevents a live refresh.
}
function refreshTtsVoices() {
    const choice = modelCatalog?.tts.find(row => row.id === $('tts-model').value);
    if (!choice) return;
    const mode = choice.voice_mode || (choice.family === 'kokoro_tts' ? 'builtin'
        : choice.family === 'breeze_tts' ? 'none' : 'clone');
    let voices = choice.voices;
    if ((!voices || !voices.length) && mode === 'builtin') {
        voices = [...new Set((capabilities?.tts.profiles || []).map(profile => profile.voice))]
            .map(id => ({id, available: true}));
    } else if (!voices && mode === 'clone') {
        voices = [...$('voice').options].filter(option => option.value)
            .map(option => ({id: option.value, available: !option.disabled}));
    }
    const available = (voices || []).filter(voice => voice.available);
    $('voice').replaceChildren(...available.map(voice => new Option(voice.id, voice.id)));
    if (!available.some(voice => voice.id === $('voice').value)) $('voice').value = available[0]?.id || '';
    $('voice').disabled = mode === 'none' || !available.length;
    $('voice').title = mode === 'none' ? 'This model has no selectable voices' : 'Select a voice';
    applySpeakerVoice();
}
function selectedSpeakerProfile() {
    return speakerProfiles.find(row => row.id === selectedSpeaker) || null;
}
function applySpeakerVoice() {
    const voice = $('voice');
    if (!voice || !voice.options) return;
    const choices = [...voice.options];
    const speaker = selectedSpeakerProfile();
    if (speaker?.voice && choices.some(option => option.value === speaker.voice && !option.disabled)) {
        voice.value = speaker.voice;
    } else if (choices.length && !choices.some(option => option.value === voice.value)) {
        voice.value = choices[0].value;
    }
}
function renderSpeakerChoices() {
    const select = $('speaker');
    if (!select) return;
    const picker = $('speaker-picker');
    if (!speakerProfiles.length) {
        selectedSpeaker = '';
        select.replaceChildren();
        select.value = '';
        select.disabled = true;
        if (picker) picker.hidden = true;
        return;
    }
    if (!speakerProfiles.some(row => row.id === selectedSpeaker)) {
        selectedSpeaker = speakerProfiles.some(row => row.id === defaultSpeaker)
            ? defaultSpeaker : speakerProfiles[0].id;
    }
    select.replaceChildren(...speakerProfiles.map(row => new Option(row.label || row.id, row.id)));
    select.value = selectedSpeaker;
    select.disabled = busy || !speakerProfiles.length;
    if (picker) picker.hidden = false;
    applySpeakerVoice();
    renderConversation();
}
function syncSpeakerFromVoice() {
    const voice = $('voice')?.value || '';
    const match = speakerProfiles.find(row => row.voice === voice);
    selectedSpeaker = match ? match.id : '';
    const select = $('speaker');
    if (select) select.value = selectedSpeaker;
    renderConversation();
    savePreferences();
}
function imageRequestFor(text) {
    const speaker = pageView === 'test' ? selectedSpeakerProfile() : null;
    const description = speaker?.description ? String(speaker.description).trim() : '';
    const scene = String(text || '').trim();
    return {
        prompt: [description, scene].filter(Boolean).join(', '),
        loras: Array.isArray(speaker?.loras) ? speaker.loras : [],
    };
}
async function applyModels() {
    if (busy) { status('Wait for the reply to finish.'); return; }
    await stopListening(); $('practice-audio').pause();
    const selection = {asr: resolvedAsr()?.id, tts: $('tts-model').value};
    if (modelCatalog?.llm) selection.llm = $('llm-model').value;
    if (!$('enable-tts').checked || !$('enable-asr').checked || !$('enable-llm').checked) {
        try {
            const current = (await (await checked(await fetch('/practice/models'))).json()).selected;
            if (!$('enable-tts').checked) selection.tts = current.tts;
            if (!$('enable-asr').checked) selection.asr = current.asr;
            if ('llm' in selection && !$('enable-llm').checked) selection.llm = current.llm;
        }
        catch (error) { status(error.message); return; }
    }
    setBusy(true);
    for (const id of ['asr-framework', 'asr-model', 'llm-model', 'tts-model', 'record']) $(id).disabled = true;
    try {
        await checked(await fetch('/practice/models', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(selection)}));
        preferences.models = selection;
        await refreshPracticeStatus(); await loadModelChoices();
        savePreferences();
        await globalThis.SpeechDiagnostics?.refresh();
        status(modelCatalog.error ? `Previous setup restored: ${modelCatalog.error}` : 'Choices saved.');
        return !modelCatalog.error;
    } catch (error) { status(error.message); return false; }
    finally {
        setBusy(false);
        for (const id of ['asr-framework', 'asr-model', 'llm-model', 'tts-model']) $(id).disabled = !modelCatalog || (id === 'llm-model' && !modelCatalog.llm?.length);
    }
}
function selectedLanguage() {
    const profile = languageProfiles[$('language').value];
    if (!profile) throw new Error('Choose an available language for the enabled speech stages.');
    return profile;
}
function practicePrompt() {
    const language = selectedLanguage().label;
    const correction = {brief: 'Offer at most one brief correction when useful.',
        full: 'Correct my language fully: list each mistake and show the corrected sentence.',
        none: 'Do not correct my language unless I ask.'}[$('correction-mode').value] || '';
    return `Help me practice conversation in ${language === 'Detect automatically' ? 'the language I use' : language}. Use CEFR ${$('learning-level').value || 'A2'} vocabulary and grammar. Keep replies to one or two short sentences and ask one follow-up question. ${correction}`;
}
function renderPracticePrompt() {
    if (!$('practice-prompt')) return;
    let shown = 'Uses the model default prompt.';
    if ($('assistant-practice-toggle').checked) {
        try { shown = practicePrompt(); } catch (_) { shown = 'Choose an available speech language first.'; }
    }
    const promptBox = $('practice-prompt');
    promptBox.value = shown;
    if (promptBox.style) promptBox.style.height = 'auto';
    if (promptBox.scrollHeight > 0) promptBox.style.height = `${promptBox.scrollHeight}px`;
}
