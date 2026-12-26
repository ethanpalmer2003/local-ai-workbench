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
