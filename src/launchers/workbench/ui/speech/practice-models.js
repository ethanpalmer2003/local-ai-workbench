// Model catalog, speaker voices and model application for the practice views.
let languageProfiles = {};
let modelCatalog;
function modelOption(label, value, available = true, reason = '') {
  const option = new Option(label + (available ? '' : ' - unavailable'), value);
  option.disabled = !available;
  option.title = reason;
  return option;
}
// Explicit Auto policy for the shared Nemotron model; never depend on catalog order.
const nemotronRuntimes = ['audiocpp-nemotron', 'nemo-speechcpp', 'parakeetcpp-nemotron-streaming'];
function asrFamily(row) {
  return nemotronRuntimes.includes(row.id) ? 'nemotron-3.5-streaming-0.6b' : row.id;
}
function asrChoices() {
  const row = modelCatalog.asr.find((row) => row.id === $('asr-model').value);
  return row
    ? modelCatalog.asr
        .filter((item) => asrFamily(item) === asrFamily(row))
        .sort(
          (a, b) =>
            (nemotronRuntimes.indexOf(a.id) < 0 ? 100 : nemotronRuntimes.indexOf(a.id)) -
            (nemotronRuntimes.indexOf(b.id) < 0 ? 100 : nemotronRuntimes.indexOf(b.id)),
        )
    : [];
}
function resolvedAsr() {
  const choices = asrChoices();
  return (
    choices.find((row) => row.id === $('asr-framework').value && row.available) || choices.find((row) => row.available)
  );
}
function fillAsrRuntimes() {
  const choices = asrChoices(),
    automatic = choices.find((row) => row.available);
  const family = choices[0] && asrFamily(choices[0]);
  const preferred = preferences.asrRuntimes?.[family] || 'auto';
  $('asr-framework').replaceChildren(
    new Option(`Auto${automatic ? ' - ' + automatic.framework : ''}`, 'auto'),
    ...choices.map((row) => modelOption(row.framework, row.id, row.available, row.reason)),
  );
  $('asr-framework').value = choices.some((row) => row.id === preferred && row.available) ? preferred : 'auto';
  $('asr-framework').title = resolvedAsr()?.model_id || '';
}
function fillAsrModels(preferred) {
  const families = new Map();
  for (const row of modelCatalog.asr) if (!families.has(asrFamily(row))) families.set(asrFamily(row), row);
  const selected = modelCatalog.asr.find((row) => row.id === preferred);
  $('asr-model').replaceChildren(
    ...[...families.values()].map((row) =>
      modelOption(
        row.label,
        row.id,
        modelCatalog.asr.some((item) => asrFamily(item) === asrFamily(row) && item.available),
        row.reason,
      ),
    ),
  );
  $('asr-model').value = selected ? families.get(asrFamily(selected)).id : [...families.values()][0]?.id || '';
  fillAsrRuntimes();
}
const catalogCacheKey = 'speech-workspace.catalog.v1';
function defaultModelPicks() {
  const selected = modelCatalog?.selected || {};
  if (pageView === 'settings') {
    const workbench = modelCatalog?.defaults?.workbench;
    return workbench && typeof workbench === 'object' ? { ...workbench, ...selected } : selected;
  }
  if (!standalonePractice && !(pageView === 'practice' && hostedView)) return selected;
  const practice = modelCatalog?.defaults?.practice;
  return practice && typeof practice === 'object' ? practice : selected;
}
function markModelsReady() {
  if (document.documentElement?.dataset) document.documentElement.dataset.readyModels = 'true';
}
function syncMultilingualPickers() {
  const pairs = [
    ['practice-multilingual-asr', 'asr-model'],
    ['practice-multilingual-tts', 'tts-model'],
    ['practice-multilingual-llm', 'llm-model'],
  ];
  for (const [topId, settingsId] of pairs) {
    const top = $(topId),
      settings = $(settingsId);
    if (!top || !settings || !settings.options || typeof top.replaceChildren !== 'function') continue;
    top.replaceChildren(
      ...[...settings.options].map((option) => {
        const copy = new Option(option.textContent, option.value);
        copy.disabled = option.disabled;
        return copy;
      }),
    );
    top.value = settings.value;
    top.disabled = settings.disabled;
    top.onchange = () => {
      settings.value = top.value;
      settings.dispatchEvent(new Event('change'));
    };
  }
}
function syncMediaPickers() {
  for (const [kind, id] of [
    ['image', 'image-backend'],
    ['videogen', 'video-backend'],
  ]) {
    const select = $(id),
      rows = modelCatalog?.[kind] || [];
    if (!select || !rows.length) continue;
    const frameworks = new Set(rows.map((row) => row.framework || row.runtime).filter(Boolean));
    const showFramework = frameworks.size > 1;
    select.replaceChildren(
      ...rows.map((row) => {
        const framework = showFramework ? row.framework || row.runtime || '' : '';
        const label = framework ? `${row.label} (${framework})` : row.label;
        return modelOption(label, row.id, row.available, row.reason);
      }),
    );
    const wanted = modelCatalog.selected?.[kind];
    select.value = rows.some((row) => row.id === wanted && row.available)
      ? wanted
      : rows.find((row) => row.available)?.id || rows[0].id;
  }
}
function applyMediaDefaults(catalog) {
  const defaults = catalog?.media_defaults || {};
  const set = (kind, backendId, rows) => {
    const backend = $(backendId)?.value || '';
    const chosen = defaults[kind]?.[backend] || {};
    for (const [id, key] of rows) {
      const control = $(id);
      if (!control) continue;
      const value = chosen[key];
      control.value = value === undefined || value === null ? '' : String(value);
    }
  };
  syncMediaPickers();
  set('image', 'image-backend', [
    ['image-width', 'width'],
    ['image-height', 'height'],
    ['image-steps', 'steps'],
    ['image-cfg', 'cfg_scale'],
    ['image-seed', 'seed'],
  ]);
  set('videogen', 'video-backend', [
    ['video-resolution', 'resolution'],
    ['video-seconds', 'seconds'],
    ['video-fps', 'fps'],
    ['video-seed', 'seed'],
  ]);
}
function renderModelChoices(catalog, verified = true) {
  modelCatalog = catalog;
  const saved = savedRouteModels();
  const ignoreSaved = pageView === 'settings' || (pageView === 'practice' && hostedView);
  const defaults = defaultModelPicks();
  const selected =
    modelCatalog.asr.find((row) => !ignoreSaved && row.id === saved.asr && row.available) ||
    modelCatalog.asr.find((row) => row.id === defaults.asr && row.available) ||
    modelCatalog.asr.find((row) => row.id === modelCatalog.selected.asr);
  fillAsrModels(selected?.id);
  $('tts-model').replaceChildren(
    ...modelCatalog.tts.map((row) => modelOption(row.label, row.id, row.available, row.reason)),
  );
  // - standalone practice uses multilingual defaults; workbench views follow the active selection
  const fallbackTts =
    [defaults.tts, modelCatalog.selected.tts].find((id) =>
      modelCatalog.tts.some((row) => row.id === id && row.available),
    ) ||
    modelCatalog.tts.find((row) => row.available)?.id ||
    '';
  const wantedTts =
    !ignoreSaved && modelCatalog.tts.some((row) => row.id === saved.tts && row.available) ? saved.tts : fallbackTts;
  $('tts-model').value = wantedTts;
  refreshTtsVoices();
  const llms = modelCatalog.llm || [];
  $('llm-model').replaceChildren(...llms.map((row) => modelOption(row.label, row.id, row.available, row.reason)));
  const wantedLlm =
    !ignoreSaved && llms.some((row) => row.id === saved.llm && row.available)
      ? saved.llm
      : llms.some((row) => row.id === defaults.llm && row.available)
        ? defaults.llm
        : modelCatalog.selected.llm || '';
  $('llm-model').value = wantedLlm;
  $('llm-model').disabled = !verified || !llms.length;
  for (const id of ['asr-framework', 'asr-model', 'tts-model']) $(id).disabled = !verified;
  syncMediaPickers();
  renderStageInfo();
  syncMultilingualPickers();
  applyMediaDefaults(catalog);
  showPendingModels();
  if (modelCatalog.error) $('model-status').textContent = `Previous setup restored: ${modelCatalog.error}`;
  markModelsReady();
}
async function loadModelChoices() {
  const response = await fetch('/practice/models', { cache: 'no-store' });
  if (!response.ok) {
    // - a page served by a plain TTS proxy has no workspace catalog; its own model list stays, and
    //   nothing here is a fault, so no status line is claimed
    if (response.status === 404 && document.documentElement.dataset.gateway !== 'practice') {
      markModelsReady();
      return;
    }
    for (const [id, label] of [
      ['asr-model', 'ASR'],
      ['llm-model', 'LLM'],
    ])
      $(id).replaceChildren(new Option(`${label} choices unavailable`, ''));
    if (document.documentElement.dataset.gateway === 'practice')
      $('tts-model').replaceChildren(new Option('TTS choices unavailable', ''));
    $('model-status').textContent = 'Model choices unavailable';
    markModelsReady();
    return;
  }
  const catalog = await response.json();
  renderModelChoices(catalog);
  try {
    globalThis.localStorage?.setItem(catalogCacheKey, JSON.stringify(catalog));
  } catch (_) {}
}
function restoreModelChoices() {
  try {
    const catalog = JSON.parse(globalThis.localStorage?.getItem(catalogCacheKey) || 'null');
    if (
      !catalog ||
      !Array.isArray(catalog.asr) ||
      !Array.isArray(catalog.tts) ||
      !catalog.asr.some((row) => row.id === catalog.selected?.asr)
    )
      return;
    renderModelChoices(catalog, false);
    $('model-status').textContent = '';
  } catch (_) {} // Missing, corrupt or blocked storage never prevents a live refresh.
}
function refreshTtsVoices() {
  const choice = modelCatalog?.tts.find((row) => row.id === $('tts-model').value);
  if (!choice) return;
  const mode =
    choice.voice_mode ||
    (choice.family === 'kokoro_tts' ? 'builtin' : choice.family === 'breeze_tts' ? 'none' : 'clone');
  let voices = choice.voices;
  if ((!voices || !voices.length) && mode === 'builtin') {
    voices = [...new Set((capabilities?.tts.profiles || []).map((profile) => profile.voice))].map((id) => ({
      id,
      available: true,
    }));
  } else if (!voices && mode === 'clone') {
    voices = [...$('voice').options]
      .filter((option) => option.value)
      .map((option) => ({ id: option.value, available: !option.disabled }));
  }
  const available = (voices || []).filter((voice) => voice.available);
  $('voice').replaceChildren(...available.map((voice) => new Option(voice.id, voice.id)));
  if (!available.some((voice) => voice.id === $('voice').value)) $('voice').value = available[0]?.id || '';
  $('voice').disabled = mode === 'none' || !available.length;
  $('voice').title = mode === 'none' ? 'This model has no selectable voices' : 'Select a voice';
  applySpeakerVoice();
}
function selectedSpeakerProfile() {
  return speakerProfiles.find((row) => row.id === selectedSpeaker) || null;
}
function applySpeakerVoice() {
  const voice = $('voice');
  if (!voice || !voice.options) return;
  const choices = [...voice.options];
  const speaker = selectedSpeakerProfile();
  if (speaker?.voice && choices.some((option) => option.value === speaker.voice && !option.disabled)) {
    voice.value = speaker.voice;
  } else if (choices.length && !choices.some((option) => option.value === voice.value)) {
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
  if (!speakerProfiles.some((row) => row.id === selectedSpeaker)) {
    selectedSpeaker = speakerProfiles.some((row) => row.id === defaultSpeaker) ? defaultSpeaker : speakerProfiles[0].id;
  }
  select.replaceChildren(...speakerProfiles.map((row) => new Option(row.label || row.id, row.id)));
  select.value = selectedSpeaker;
  select.disabled = busy || !speakerProfiles.length;
  if (picker) picker.hidden = false;
  applySpeakerVoice();
  renderConversation();
}
function syncSpeakerFromVoice() {
  const voice = $('voice')?.value || '';
  const match = speakerProfiles.find((row) => row.voice === voice);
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
  if (busy) {
    status('Wait for reply');
    return;
  }
  await stopListening();
  $('practice-audio').pause();
  const selection = { asr: resolvedAsr()?.id, tts: $('tts-model').value };
  if (modelCatalog?.llm) selection.llm = $('llm-model').value;
  if ($('image-backend')?.value) selection.image = $('image-backend').value;
  if ($('video-backend')?.value) selection.videogen = $('video-backend').value;
  if (!$('enable-tts').checked || !$('enable-asr').checked || !$('enable-llm').checked) {
    try {
      const current = (await (await checked(await fetch('/practice/models'))).json()).selected;
      if (!$('enable-tts').checked) selection.tts = current.tts;
      if (!$('enable-asr').checked) selection.asr = current.asr;
      if ('llm' in selection && !$('enable-llm').checked) selection.llm = current.llm;
    } catch (error) {
      status(error.message);
      return;
    }
  }
  setBusy(true);
  for (const id of ['asr-framework', 'asr-model', 'llm-model', 'tts-model', 'record']) $(id).disabled = true;
  try {
    await checked(
      await fetch('/practice/models', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(selection),
      }),
    );
    preferences.models = selection;
    await refreshPracticeStatus();
    await loadModelChoices();
    savePreferences();
    await globalThis.SpeechDiagnostics?.refresh();
    status(modelCatalog.error ? `Previous setup restored: ${modelCatalog.error}` : 'Choices saved.');
    return !modelCatalog.error;
  } catch (error) {
    status(error.message);
    return false;
  } finally {
    setBusy(false);
    for (const id of ['asr-framework', 'asr-model', 'llm-model', 'tts-model'])
      $(id).disabled = !modelCatalog || (id === 'llm-model' && !modelCatalog.llm?.length);
  }
}
