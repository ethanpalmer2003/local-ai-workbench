let utteranceStarted;
let automatic = false,
  replaying = false,
  session,
  pendingFrames = [],
  uploading = false,
  busy = false,
  closing;
async function liveRequest(path, body, json = false) {
  return speechClient.live(path, body, json);
}
function handleLiveEvents(events, onDone) {
  for (const event of events) {
    if (event.type === 'transcript.text.delta') $('interim-transcript').textContent += event.delta || '';
    if (event.type === 'transcript.text.snapshot')
      $('interim-transcript').textContent = event.text || event.transcript || '';
    if (event.type === 'speech_start' && !busy) {
      utteranceStarted = Date.now();
      status('Listening to your turn...');
    }
    if (event.type === 'transcript.text.done' && !busy && recording) {
      const text = event.text || event.transcript;
      if (typeof text === 'string' && text.trim()) {
        $('box').value = text;
        if (utteranceStarted !== undefined)
          record('ASR live turn including capture/VAD', Date.now() - utteranceStarted, 'complete', modelFor('asr'));
        utteranceStarted = undefined;
        $('interim-transcript').textContent = '';
        status('Transcript ready.');
        if ($('auto-send').checked && wantsOutput()) void sendMessage();
      }
      onDone?.();
    }
  }
}
async function flushMicrophone(onDone) {
  if (uploading || !session || !recording || !$('enable-asr').checked) return;
  uploading = true;
  const token = session;
  try {
    const frames = pendingFrames.splice(0),
      pcm = new ArrayBuffer(frames.length * 1024),
      view = new DataView(pcm);
    frames.forEach((frame, index) =>
      frame.forEach((sample, i) =>
        view.setInt16(index * 1024 + i * 2, Math.max(-1, Math.min(1, sample)) * 32767, true),
      ),
    );
    const result = await liveRequest(`${token}/audio`, pcm);
    if (token !== session) return;
    handleLiveEvents(result.events, onDone);
  } catch (error) {
    if (token === session) {
      await stopListening();
      status(error.message);
    }
  } finally {
    uploading = false;
  }
}
async function decodeTo16k(file) {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await file.arrayBuffer());
    const target = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * 16000)), 16000);
    const source = target.createBufferSource();
    source.buffer = decoded;
    source.connect(target.destination);
    source.start();
    return (await target.startRendering()).getChannelData(0);
  } finally {
    await context.close();
  }
}
async function replayThroughTurns(file) {
  if (busy || recording || replaying) {
    status('Wait for the current turn to finish.');
    return;
  }
  if (!$('enable-asr').checked || !automatic) return;
  let samples;
  try {
    samples = await decodeTo16k(file);
  } catch (error) {
    status(`Could not read that WAV: ${error.message}`);
    return;
  }
  let completed = false;
  replaying = true;
  refreshCaptureButton();
  status('Replaying the WAV through automatic turns...');
  try {
    const result = await liveRequest(
      'start',
      { language: selectedLanguage().asr_language, silence_ms: Number($('asr-silence').value) },
      true,
    );
    session = result.session;
    pendingFrames = [];
    recording = true;
    const frame = 512,
      silence = new Float32Array(frame);
    const total = samples.length + 16000 * 2;
    for (let offset = 0; offset < total && !completed; offset += frame) {
      const slice = new Float32Array(frame);
      if (offset < samples.length) slice.set(samples.subarray(offset, Math.min(offset + frame, samples.length)));
      pendingFrames.push(slice);
      if (pendingFrames.length >= 28) {
        await flushMicrophone(() => (completed = true));
        await new Promise((resolve) => setTimeout(resolve, 16));
      } else await new Promise((resolve) => setTimeout(resolve, (frame / 16000) * 1000));
      if (!recording) break;
    }
    for (let index = 0; index < 3 && !completed; index++) {
      pendingFrames.push(silence);
      await flushMicrophone(() => (completed = true));
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    if (!completed) status('No completed turn detected in that WAV.');
  } catch (error) {
    status(error.message);
  } finally {
    if (recording) await stopListening();
    replaying = false;
    refreshCaptureButton();
    globalThis.SpeechLifecycle?.refresh().catch(() => {});
  }
}
async function startListening() {
  const epoch = ++captureEpoch;
  captureStarting = true;
  refreshCaptureButton();
  try {
    if (!$('enable-asr').checked) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
    if (epoch !== captureEpoch) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    microphone = stream;
    audioContext = new AudioContext({ sampleRate: 16000 });
    if (audioContext.sampleRate !== 16000) throw new Error('This browser cannot capture at 16 kHz. Use a WAV upload.');
    await audioContext.audioWorklet.addModule('/practice-worklet.js');
    source = audioContext.createMediaStreamSource(microphone);
    recorder = new AudioWorkletNode(audioContext, 'practice-microphone');
    status(
      document.documentElement.dataset.gateway === 'practice'
        ? 'Preparing ASR and microphone...'
        : 'Starting ASR model if needed...',
    );
    globalThis.SpeechLifecycle?.loading('asr');
    const result = await liveRequest(
      'start',
      { language: selectedLanguage().asr_language, silence_ms: Number($('asr-silence').value) },
      true,
    );
    if (epoch !== captureEpoch) {
      await liveRequest(`${result.session}/stop`, new ArrayBuffer(0));
      return;
    }
    session = result.session;
    pendingFrames = [];
    recording = true;
    captureStarting = false;
    recorder.port.onmessage = (event) => {
      if (!recording) return;
      if (pendingFrames.length >= 28) {
        void stopListening().then(() => status('Upload lagged. Restart listening.'));
        return;
      }
      pendingFrames.push(busy ? new Float32Array(512) : event.data);
    };
    source.connect(recorder);
    recorder.connect(audioContext.destination);
    await audioContext.resume();
    timer = setInterval(flushMicrophone, 128);
    refreshCaptureButton();
    $('language').disabled = true;
    status('Listening. Pause to finish your turn.');
    globalThis.SpeechLifecycle?.refresh().catch(() => {});
  } catch (error) {
    if (epoch !== captureEpoch) return;
    await stopListening();
    status(error.message);
    globalThis.SpeechLifecycle?.refresh().catch(() => {});
  }
}
async function stopListening() {
  if (closing) return closing;
  captureEpoch++;
  recording = false;
  captureStarting = false;
  clearInterval(timer);
  utteranceStarted = undefined;
  $('interim-transcript').textContent = '';
  recorder?.disconnect();
  source?.disconnect();
  microphone?.getTracks().forEach((track) => track.stop());
  const token = session;
  session = undefined;
  pendingFrames = [];
  closing = (async () => {
    try {
      if (token) await liveRequest(`${token}/stop`, new ArrayBuffer(0));
    } finally {
      if (audioContext && audioContext.state !== 'closed') await audioContext.close();
      refreshCaptureButton();
      $('language').disabled = false;
    }
  })();
  try {
    await closing;
  } finally {
    closing = undefined;
  }
}
function status(text) {
  $('status').textContent = text;
  $('status').dataset.state = /^(Starting .* if needed|Transcribing...)/.test(text) ? 'loading' : '';
}
function setBusy(value) {
  busy = value;
  $('enable-tts').disabled = value;
  for (const id of [
    'enable-asr',
    'enable-llm',
    'enable-tts',
    'enable-image',
    'upload',
    'upload-turns',
    'assistant-practice-toggle',
  ]) {
    $(id).disabled = value;
  }
  $('load-enabled-models').disabled = value || !globalThis.SpeechLifecycle?.available();
  $('unload-all').disabled = value || !globalThis.SpeechLifecycle?.available();
  $('learning-level').disabled = value || !$('assistant-practice-toggle').checked;
  $('correction-mode').disabled = value || !$('assistant-practice-toggle').checked;
  if (!value) {
    $('enable-asr').disabled = !serviceReady;
    $('enable-llm').disabled = !chatAvailable;
    refreshLanguages();
  }
  refreshCaptureButton();
  syncMessageActions();
  globalThis.SpeechMedia?.sync?.();
}
function cancelTurn() {
  turnController?.abort();
  speechClient.stop();
  globalThis.SpeechDiagnostics?.stop();
  $('practice-audio').pause();
  globalThis.SpeechLifecycle?.release?.();
  pendingFrames = pendingFrames.map(() => new Float32Array(512));
  status('Canceling request and playback...');
}
async function transcribe(blob) {
  if (busy) {
    status('Wait for the request to finish.');
    return;
  }
  setBusy(true);
  turnController = new AbortController();
  globalThis.SpeechLifecycle?.loading('asr');
  status(
    document.documentElement.dataset.gateway === 'practice' ? 'Transcribing...' : 'Starting ASR model if needed...',
  );
  let complete = false;
  try {
    const value = await measured('ASR upload', () =>
      speechClient.transcribe(blob, selectedLanguage().asr_language, turnController.signal),
    );
    turnController.signal.throwIfAborted();
    if (typeof value.text !== 'string' || !value.text.trim())
      throw new Error('No speech recognized. Try a clearer recording.');
    $('box').value = value.text;
    status('Transcript ready.');
    complete = true;
  } catch (error) {
    status(error.name === 'AbortError' ? 'Transcription canceled.' : error.message);
  } finally {
    setBusy(false);
    globalThis.SpeechLifecycle?.refresh().catch(() => {});
  }
  if (complete && $('auto-send').checked && wantsOutput()) await sendMessage();
}
async function stopRecording() {
  if (!recording) return;
  recording = false;
  clearTimeout(timer);
  recorder.disconnect();
  source.disconnect();
  microphone.getTracks().forEach((track) => track.stop());
  const rate = audioContext.sampleRate;
  await audioContext.close();
  const samples = new Float32Array(chunks.reduce((n, chunk) => n + chunk.length, 0));
  let offset = 0;
  chunks.forEach((chunk) => {
    samples.set(chunk, offset);
    offset += chunk.length;
  });
  captureStarting = false;
  refreshCaptureButton();
  await transcribe(wav(samples, rate));
}
$('record').onclick = async () => {
  if (recording || captureStarting) {
    if (automatic || !recording) await stopListening();
    else await stopRecording();
    status('Microphone stopped.');
    return;
  }
  if (!$('enable-asr').checked || busy) return;
  if (pendingModels() && !(await applyModels())) return;
  if (busy) return;
  if (automatic) {
    await startListening();
    return;
  }
  const epoch = ++captureEpoch;
  captureStarting = true;
  refreshCaptureButton();
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
    if (epoch !== captureEpoch) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    microphone = stream;
    audioContext = new AudioContext({ sampleRate: 16000 });
    source = audioContext.createMediaStreamSource(microphone);
    recorder = audioContext.createScriptProcessor(4096, 1, 1);
    chunks = [];
    recorder.onaudioprocess = (event) => {
      if (recording) chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
    };
    source.connect(recorder);
    recorder.connect(audioContext.destination);
    recording = true;
    captureStarting = false;
    refreshCaptureButton();
    status('Recording...');
    timer = setTimeout(stopRecording, 29500);
  } catch (error) {
    if (epoch === captureEpoch) {
      await stopListening();
      status(error.message);
    }
  }
};

$('upload').onchange = () => {
  if ($('enable-asr').checked && $('upload').files[0]) transcribe($('upload').files[0]);
};
$('upload-turns').onchange = () => {
  const file = $('upload-turns').files?.[0];
  if (file) void replayThroughTurns(file);
  $('upload-turns').value = '';
};
async function replyTo(text, onText, userMessage = null) {
  const language = selectedLanguage().label;
  const next = [...messages, userMessage || { role: 'user', content: text }];
  let partial = '',
    pendingSpeechWhitespace = '';
  const prompt = $('assistant-practice-toggle').checked ? [{ role: 'system', content: practicePrompt() }] : [];
  const reply = await measured('LLM reply', () =>
    speechClient.chat(
      {
        messages: [...prompt, ...next],
        max_tokens: 256,
        temperature: 0.5,
        stream: true,
        reasoning_effort: 'none',
        chat_template_kwargs: { enable_thinking: false },
      },
      turnController.signal,
      (delta) => {
        if (!partial && document.documentElement.dataset.gateway !== 'practice') {
          status($('enable-tts').checked ? 'LLM ready · preparing speech...' : 'LLM ready · generating reply...');
        }
        partial += delta;
        renderConversation([...next, { role: 'assistant', content: cleanAssistantText(partial) }]);
        const combined = pendingSpeechWhitespace + delta;
        const trailingWhitespace = combined.match(/\s+$/u)?.[0] || '';
        const ready = trailingWhitespace ? combined.slice(0, -trailingWhitespace.length) : combined;
        pendingSpeechWhitespace = trailingWhitespace;
        onText?.(cleanAssistantText(ready));
      },
    ),
  );
  turnController.signal.throwIfAborted();
  if (typeof reply !== 'string' || !reply.trim()) throw new Error('The model returned no text.');
  const cleanedReply = cleanAssistantText(reply).trimEnd();
  messages = [...next, { role: 'assistant', content: cleanedReply }];
  renderConversation();
  return cleanedReply;
}
function speechOptions() {
  const options = globalThis.SpeechDiagnostics?.requestSettings?.() || {};
  return { ...options, audio: $('practice-audio'), onMode: (mode) => status(`TTS ready · ${mode} playback`) };
}
async function speakText(text) {
  await measured('TTS response', () =>
    speechClient.say(text, selectedLanguage(), turnController.signal, speechOptions()),
  );
}
async function sendMessage() {
  if (busy) return;
  if (pendingModels() && !(await applyModels())) return;
  if (busy) return;
  const text = $('box').value.trim();
  if (!text) return;
  const imageSource = imageRequestEnabled() ? imageMode : 'off';
  const withImage = imageSource !== 'off';
  setBusy(true);
  turnController = new AbortController();
  if ($('enable-llm').checked) globalThis.SpeechLifecycle?.loading('llm');
  if ($('enable-tts').checked) globalThis.SpeechLifecycle?.loading('tts');
  if (withImage) globalThis.SpeechLifecycle?.loading('image');
  pendingFrames = pendingFrames.map(() => new Float32Array(512));
  try {
    let output = text;
    if ($('enable-tts').checked && speechClient.policy?.tts?.mode === 'streaming') await speechClient.prepare();
    await measured('Turn including playback', async () => {
      if (document.documentElement.dataset.gateway === 'practice') {
        status($('enable-llm').checked ? 'Thinking...' : 'Processing text...');
      } else if ($('enable-llm').checked) {
        status('Starting LLM model if needed...');
      } else if ($('enable-tts').checked) {
        status('Starting TTS model if needed...');
      } else {
        status('Processing text...');
      }
      const spoken =
        $('enable-llm').checked && $('enable-tts').checked
          ? speechClient.utterance(selectedLanguage(), turnController.signal, {
              ...speechOptions(),
              textMode: $('speech-start').value,
            })
          : null;
      const speechStarted = globalThis.performance?.now() ?? Date.now();
      output = $('enable-llm').checked ? await replyTo(text, (delta) => spoken?.feed(delta)) : text;
      turnController.signal.throwIfAborted();
      if (spoken) {
        await spoken.finish();
        record(
          'TTS response',
          (globalThis.performance?.now() ?? Date.now()) - speechStarted,
          'reply pipeline including overlap',
          modelFor('tts'),
        );
      } else if ($('enable-tts').checked) await speakText(output);
      turnController.signal.throwIfAborted();
    });
    if (withImage) {
      status('Generating image...');
      const image = imageRequestFor(imageSource === 'user' ? text : output);
      await measured('Image request', () =>
        globalThis.SpeechMedia.generateImage({
          signal: turnController.signal,
          prompt: image.prompt,
          loras: image.loras,
          onImage: (src) => {
            if (imageSource === 'user') {
              if ($('enable-llm').checked) {
                const user = messages.at(-2);
                if (user?.role === 'user') {
                  user.image = src;
                  renderConversation();
                }
              } else {
                messages = [...messages, { role: 'user', content: text, image: src }];
                renderConversation();
              }
            } else {
              const reply = messages.at(-1);
              if (reply?.role === 'assistant') {
                reply.image = src;
                renderConversation();
              }
            }
          },
        }),
      );
      turnController.signal.throwIfAborted();
    }
    status(recording ? 'Listening. Pause to finish your next turn.' : 'Ready.');
  } catch (error) {
    turnController?.abort();
    speechClient.stop();
    status(error.name === 'AbortError' ? 'Response canceled.' : error.message);
  } finally {
    setBusy(false);
    globalThis.SpeechLifecycle?.refresh().catch(() => {});
  }
}
// The diagnostic form and keyboard use this controller; fixtures can invoke the same action directly.
globalThis.SpeechWorkspace = {
  run: sendMessage,
  record,
  cancel: cancelTurn,
  busy: () => busy,
  modelFor,
  lifecycle: lifecycleChanged,
  setBusy: (value) => setBusy(Boolean(value)),
};
if (!globalThis.SpeechDiagnostics) $('speak').onclick = sendMessage;
$('clear').onclick = async () => {
  cancelTurn();
  await stopListening();
  messages = [];
  renderConversation();
  $('box').value = '';
  $('practice-audio').hidden = true;
  $('practice-audio').src = '';
  status('Conversation cleared.');
};
$('save-conversation').onclick = () => {
  const data = {
    saved_at: new Date().toISOString(),
    assistant_mode: $('assistant-practice-toggle').checked ? 'practice' : 'default',
    language: $('language').value,
    level: $('learning-level').value,
    models: modelCatalog?.selected,
    messages: messages.map(({ role, content }) => ({ role, content })),
  };
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `language-practice-${Date.now()}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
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
    status('Wait for request to finish.');
    return;
  }
  const stages = enabledStages();
  if (!stages.length) {
    status('No enabled stages.');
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
    status('Enabled models loaded.');
  } catch (error) {
    status(error.message);
  } finally {
    setBusy(false);
    globalThis.SpeechLifecycle?.refresh().catch(() => {});
  }
};
$('unload-all').onclick = async () => {
  if (busy) {
    status('Wait for request to finish.');
    return;
  }
  setBusy(true);
  try {
    await stopListening();
    await globalThis.SpeechLifecycle?.setMode('all', 'unloaded');
    for (const id of ['enable-asr', 'enable-llm', 'enable-tts']) $(id).checked = false;
    setImageMode('off');
    refreshLanguages();
    status('All models unloaded.');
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
  if (!capabilities) throw new Error('Language capabilities unavailable. Restart the service.');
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
      const detail = names || row.notes || 'Language list not verified.';
      $(`${kind}-languages`).textContent = `${label} - ${row.model}: ${detail}`;
    }
    $('language-notes').textContent = '';
  } else {
    $('asr-languages').textContent =
      `ASR: ${capabilities.asr.model}: ${capabilities.asr.languages.map((row) => row.name).join(', ') || 'Coverage unknown'}.`;
    $('tts-languages').textContent =
      `TTS: ${capabilities.tts.model}: ${capabilities.tts.languages.map((row) => row.name).join(', ')}.`;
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
restoreModelChoices();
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
    status('TTS available; ASR/chat need practice service.');
  });
window.addEventListener('pagehide', () => {
  if (session) navigator.sendBeacon(`/asr/live/${session}/stop`, new Blob([]));
  microphone?.getTracks().forEach((track) => track.stop());
  if (playbackUrl) URL.revokeObjectURL(playbackUrl);
});
