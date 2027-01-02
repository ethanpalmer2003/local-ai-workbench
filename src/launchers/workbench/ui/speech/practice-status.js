// Language, stage and delivery status wiring for the practice views.
let chatAvailable = false;
function refreshLanguages() {
  if (!capabilities) return;
  const previous = preferences.language || $('language').value;
  const selectedTts = modelCatalog?.tts.find((row) => row.id === $('tts-model').value);
  const defaultCode = pendingTtsDefault || selectedTts?.default_language || capabilities.tts.default_language;
  const names = Object.fromEntries(
    [...capabilities.asr.languages, ...capabilities.tts.languages].map((row) => [row.code, row.name]),
  );
  const recognition = [
    { code: 'auto', locale: 'auto', label: 'Detect automatically', asr_language: 'auto' },
    ...capabilities.asr.languages
      .filter((row) => !capabilities.asr.ready_languages || capabilities.asr.ready_languages.includes(row.code))
      .map((row) => ({ code: row.code, locale: row.code, label: row.name, asr_language: row.code })),
  ];
  const voices =
    capabilities.tts.profiles?.map((profile) => ({
      ...profile,
      label: names[profile.code] || profile.code,
      asr_language: 'auto',
    })) || capabilities.common;
  const profiles = $('enable-tts').checked ? ($('enable-asr').checked ? capabilities.common : voices) : recognition;
  const usable = profiles.filter((profile) => profile.available !== false);
  languageProfiles = Object.fromEntries(usable.map((profile) => [profile.locale, profile]));
  $('language').replaceChildren(
    ...profiles.map((profile) =>
      modelOption(profile.label, profile.locale, profile.available !== false, profile.unavailable_reason),
    ),
  );
  const modelDefault = usable.find((profile) => profile.code === defaultCode || profile.locale === defaultCode);
  // - a fresh panel starts in French; a saved choice or a model's own default still wins after that
  const french = usable.find((profile) => String(profile.code || profile.locale || '').startsWith('fr'));
  const selected = pendingTtsDefault
    ? modelDefault?.locale || (languageProfiles[previous] ? previous : usable[0]?.locale || '')
    : pageView === 'practice' && hostedView
      ? french?.locale || modelDefault?.locale || usable[0]?.locale || ''
      : languageProfiles[previous]
        ? previous
        : french?.locale || modelDefault?.locale || usable[0]?.locale || '';
  $('language').value = selected;
  renderPracticePrompt();
  if (pendingTtsDefault && modelDefault) pendingTtsDefault = null;
  $('language').disabled = !usable.length || recording;
  refreshCaptureButton();
  $('upload').disabled = !$('enable-asr').checked || !serviceReady;
  $('upload-turns').disabled = !automatic || !$('enable-asr').checked || !serviceReady;
  buttonLabel(
    $('speak'),
    $('enable-llm').checked || imageRequestEnabled()
      ? 'Send'
      : $('enable-tts').checked
        ? 'Speak text'
        : 'Keep transcript',
  );
  syncMessageActions();
  if (document.documentElement?.dataset) document.documentElement.dataset.readyLanguages = 'true';
  globalThis.markDisplayReady?.();
}
async function stagesChanged(id) {
  if (!$('enable-asr').checked && recording) await stopListening();
  refreshLanguages();
}
for (const id of ['enable-asr', 'enable-llm', 'enable-tts']) $(id).onchange = () => stagesChanged(id);
$('enable-image').onclick = cycleImageMode;
function enabledStages() {
  return [
    ['asr', 'enable-asr'],
    ['llm', 'enable-llm'],
    ['tts', 'enable-tts'],
    ['image', 'enable-image'],
  ]
    .filter(([stage, toggle]) => (stage === 'image' ? imageMode !== 'off' : $(toggle).checked))
    .map(([stage]) => stage);
}
$('load-enabled-models').onclick = async () => {
  if (busy) {
    status('Wait for request');
    return;
  }
  const stages = enabledStages();
  if (!stages.length) {
    status('No enabled stages');
    return;
  }
  for (const stage of stages) globalThis.SpeechLifecycle?.loading(stage, 'preload', true);
  if (pendingModels() && !(await applyModels())) {
    await globalThis.SpeechLifecycle?.refresh().catch(() => {});
    return;
  }
  setBusy(true);
  try {
    await stopListening();
    for (const stage of stages) await globalThis.SpeechLifecycle.setMode(stage, 'preload', 'preload');
    status('Enabled models loaded');
  } catch (error) {
    status(error.message);
  } finally {
    setBusy(false);
    globalThis.SpeechLifecycle?.refresh().catch(() => {});
  }
};
$('unload-all').onclick = async () => {
  if (busy) {
    status('Wait for request');
    return;
  }
  setBusy(true);
  try {
    await stopListening();
    await globalThis.SpeechLifecycle?.setMode('all', 'unloaded');
    for (const id of ['enable-asr', 'enable-llm', 'enable-tts']) $(id).checked = false;
    setImageMode('off');
    refreshLanguages();
    status('All models unloaded');
  } catch (error) {
    status(error.message);
  } finally {
    setBusy(false);
    globalThis.SpeechLifecycle?.refresh().catch(() => {});
  }
};
async function refreshPracticeStatus() {
  const query =
    standalonePractice && modelCatalog
      ? `?tts=${encodeURIComponent($('tts-model').value)}&llm=${encodeURIComponent($('llm-model').value)}`
      : '';
  const response = await checked(await fetch(`/asr/status${query}`)),
    value = await response.json();
  llmModel = value.llm_model;
  speechClient.policy = value.delivery || null;
  if (value.delivery) renderDelivery(value.delivery);
  stageInfo = value.stages || {};
  renderStageInfo();
  fixedDisplay('llm-runtime', value.chat_runtime === 'none' ? 'No chat runtime' : value.chat_runtime || 'llama.cpp');
  chatAvailable = value.chat_runtime !== 'none';
  $('enable-llm').disabled = !chatAvailable;
  if (!chatAvailable) $('enable-llm').checked = false;
  serviceReady = value.ready;
  automatic = value.automatic_turns;
  capabilities = value.languages;
  if (!capabilities) throw new Error('Language capabilities unavailable, restart service');
  speakerProfiles = Array.isArray(value.speakers) ? value.speakers : [];
  defaultSpeaker = typeof value.default_speaker === 'string' ? value.default_speaker : '';
  refreshTtsVoices();
  renderSpeakerChoices();
  $('enable-asr').disabled = !serviceReady;
  refreshLanguages();
  if (capabilities.multilingual) {
    for (const [kind, label] of [
      ['asr', 'ASR'],
      ['tts', 'TTS'],
      ['llm', 'LLM'],
    ]) {
      const row = capabilities.multilingual[kind];
      if (!row) continue;
      const names = (row.languages || []).map((entry) => entry.name).join(', ');
      const detail = names || row.notes || 'Language list not verified';
      $(`${kind}-languages`).textContent = `${label} - ${row.model}: ${detail}`;
    }
    $('language-notes').textContent = '';
  } else {
    $('asr-languages').textContent =
      `ASR: ${capabilities.asr.model}: ${capabilities.asr.languages.map((row) => row.name).join(', ') || 'Coverage unknown'}`;
    $('tts-languages').textContent =
      `TTS: ${capabilities.tts.model}: ${capabilities.tts.languages.map((row) => row.name).join(', ')}`;
    $('llm-languages').textContent = '';
    $('language-notes').textContent = [capabilities.asr.notes, capabilities.tts.notes].filter(Boolean).join(' ');
  }
  refreshCaptureButton();
}
function pendingModels() {
  return (
    modelCatalog &&
    ['asr', 'tts', 'llm'].some((kind) => {
      const control = kind === 'llm' ? 'enable-llm' : kind === 'tts' ? 'enable-tts' : 'enable-asr';
      return (
        $(control).checked &&
        modelCatalog.selected[kind] &&
        (kind === 'asr' ? resolvedAsr()?.id : $(`${kind}-model`).value) !== modelCatalog.selected[kind]
      );
    })
  );
}
function showPendingModels() {
  $('model-status').textContent = pendingModels() ? 'Pending · applies on Send or Load all enabled' : '';
}
$('asr-framework').onchange = () => {
  const family = asrChoices()[0];
  preferences.asrRuntimes = { ...preferences.asrRuntimes, [asrFamily(family)]: $('asr-framework').value };
  $('asr-framework').title = resolvedAsr()?.model_id || '';
  showPendingModels();
  savePreferences();
};
$('asr-model').onchange = () => {
  fillAsrRuntimes();
  showPendingModels();
  savePreferences();
};
for (const id of ['llm-model', 'tts-model'])
  $(id).onchange = () => {
    showPendingModels();
    savePreferences();
  };
$('tts-model').onchange = () => {
  pendingTtsDefault = modelCatalog?.tts.find((row) => row.id === $('tts-model').value)?.default_language || 'fr';
  showPendingModels();
  savePreferences();
  if (document.documentElement.dataset.gateway === 'practice') {
    refreshTtsVoices();
    refreshLanguages();
  } else globalThis.loadModelDefaults?.();
};
if ($('voice')) $('voice').onchange = syncSpeakerFromVoice;
if ($('speaker')) {
  $('speaker').onchange = () => {
    selectedSpeaker = $('speaker').value;
    applySpeakerVoice();
    renderConversation();
    savePreferences();
  };
}
for (const id of ['language', 'learning-level', 'correction-mode', 'auto-send', 'speech-start'])
  $(id).onchange = () => {
    savePreferences();
    renderPracticePrompt();
  };
$('assistant-practice-toggle').onchange = () => {
  updateAssistantMode();
  savePreferences();
};
function renderDelivery(plan) {
  for (const stage of ['asr', 'llm', 'tts']) {
    const control = $(`delivery-${stage}`);
    if (!control) continue;
    control.replaceChildren(
      new Option(`Auto - ${plan[stage].mode}`, 'auto'),
      ...['streaming', 'chunked', 'whole'].map((mode) =>
        modelOption(mode, mode, plan[stage].supported.includes(mode), 'Unsupported by this runtime'),
      ),
    );
    control.value = plan[stage].requested;
    control.disabled = false;
  }
}
for (const stage of ['asr', 'llm', 'tts']) {
  const control = $(`delivery-${stage}`);
  if (!control) continue;
  control.onchange = async () => {
    if (busy) {
      renderDelivery(speechClient.policy);
      return;
    }
    await stopListening();
    try {
      const plan = await speechClient.json('/workspace/delivery', {
        stage,
        model: speechClient.policy[stage].model,
        mode: control.value,
      });
      speechClient.policy = plan;
      renderDelivery(plan);
      await refreshPracticeStatus();
      await globalThis.SpeechDiagnostics?.refresh();
    } catch (error) {
      status(error.message);
      if (speechClient.policy) renderDelivery(speechClient.policy);
    }
  };
}
if (pageView !== 'settings') restoreModelChoices();
loadModelChoices()
  .then(refreshPracticeStatus)
  .catch((error) => {
    serviceReady = false;
    chatAvailable = false;
    for (const id of ['enable-asr', 'enable-llm']) {
      $(id).checked = false;
      $(id).disabled = true;
    }
    // - a TTS-only page has no speech or reply choices to offer, so the stages are hidden rather than
    //   filled with placeholder labels
    for (const id of ['asr-choice', 'llm-choice']) if ($(id)) $(id).hidden = true;
    $('record').disabled = true;
    $('upload').disabled = true;
    $('upload-turns').disabled = true;
    fixedDisplay('llm-runtime', 'Open practice launcher for ASR/chat');
    languageProfiles = { auto: { locale: 'auto', label: 'Detect automatically' } };
    $('language').replaceChildren(new Option('Model default', 'auto'));
    $('language').value = 'auto';
    buttonLabel($('speak'), 'Speak text');
    status('TTS available, ASR/chat need practice service');
  });
window.addEventListener('pagehide', () => {
  if (session) navigator.sendBeacon(`/asr/live/${session}/stop`, new Blob([]));
  microphone?.getTracks().forEach((track) => track.stop());
  if (playbackUrl) URL.revokeObjectURL(playbackUrl);
});
