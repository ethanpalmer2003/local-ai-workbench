// Browser contract with simulated capture/network; no device or native model access.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { browserContext } = require('../../../../shared/browser_harness.cjs');
const practiceOnly = process.argv.includes('--practice');
const cached = process.argv.includes('--cached');
const stored = new Map(
  cached
    ? [
        [
          'speech-workspace.preferences.v1',
          JSON.stringify({
            language: 'ja',
            level: 'B2',
            corrections: false,
            autoSend: false,
            models: { practice: { llm: 'llamacpp/alternate' }, workbench: { llm: 'llamacpp/alternate' } },
          }),
        ],
      ]
    : [],
);
const asrOnly = !practiceOnly && process.argv.includes('--asr');
const offStages = !practiceOnly && process.argv.includes('--off');
const root = path.resolve(__dirname, '../../../../../launchers/speech/asr/shared');
let Processor,
  frames = [];
const worklet = browserContext({
  AudioWorkletProcessor: class {
    constructor() {
      this.port = { postMessage: (frame) => frames.push(frame) };
    }
  },
  registerProcessor: (_, cls) => (Processor = cls),
});
worklet.evaluate(fs.readFileSync(path.join(root, 'practice-worklet.js'), 'utf8'), 'practice-worklet.js');
const processor = new Processor();
for (let i = 0; i < 4; i++) processor.process([[new Float32Array(128).fill(0.2)]]);
assert.equal(frames.length, 1);
assert.equal(frames[0].length, 512);
const elements = {},
  requests = [],
  listeners = {};
function makeNode(tag) {
  const node = {
    tagName: String(tag || '').toUpperCase(),
    children: [],
    attributes: {},
    dataset: {},
    className: '',
    title: '',
    type: '',
    disabled: false,
    hidden: false,
    src: '',
    alt: '',
    value: '',
    _text: null,
    append(...rows) {
      for (const row of rows) {
        if (row === null || row === undefined || row === false) continue;
        if (typeof row !== 'object') {
          node.children.push(String(row));
          continue;
        }
        row.parentElement = node;
        node.children.push(row);
      }
    },
    replaceChildren(...rows) {
      node.children = [];
      node._text = null;
      node.append(...rows);
    },
    setAttribute(name, value) {
      node.attributes[name] = String(value);
    },
    removeAttribute(name) {
      delete node.attributes[name];
    },
    addEventListener() {},
    remove() {
      const siblings = node.parentElement?.children || [];
      const index = siblings.indexOf(node);
      if (index >= 0) siblings.splice(index, 1);
    },
    querySelectorAll(selector) {
      const found = [];
      const walk = (item) => {
        for (const child of item.children || []) {
          if (typeof child === 'string') continue;
          if (
            selector === '.message-actions button' &&
            child.tagName === 'BUTTON' &&
            /(^|\s)message-actions(\s|$)/.test(child.parentElement?.className || '')
          )
            found.push(child);
          walk(child);
        }
      };
      walk(node);
      return found;
    },
  };
  Object.defineProperty(node, 'textContent', {
    get() {
      if (node._text !== null) return node._text;
      return (node.children || [])
        .map((child) => (typeof child === 'string' ? child : (child.textContent ?? '')))
        .join('');
    },
    set(value) {
      node._text = String(value ?? '');
      node.children = [];
    },
  });
  return node;
}
for (const id of ['model-status', 'asr-framework', 'asr-model', 'llm-model', 'tts-model'])
  elements[id] = {
    value: '',
    textContent: '',
    disabled: false,
    replaceChildren(...options) {
      this.options = options;
    },
  };
for (const id of [
  'record',
  'stop',
  'language',
  'status',
  'transcript',
  'send',
  'speak',
  'audio',
  'upload',
  'upload-turns',
  'clear',
  'runtime',
  'instructions',
  'asr-languages',
  'tts-languages',
  'llm-languages',
  'language-notes',
])
  elements[id] = { value: '', textContent: '', disabled: false, dataset: {} };
elements.history = makeNode('div');
elements.history.value = '';
for (const id of ['speech-start']) elements[id] = { value: 'full_reply', textContent: '', disabled: false };
elements.voice = {
  value: '',
  disabled: false,
  title: '',
  options: [],
  replaceChildren(...options) {
    this.options = options;
  },
};
elements.speaker = {
  value: '',
  disabled: false,
  title: '',
  options: [],
  replaceChildren(...options) {
    this.options = options;
  },
};
elements['speaker-picker'] = { hidden: true };
elements.language.replaceChildren = (...options) => {
  elements.language.options = options;
};
elements.language.value = 'fr';
elements.language.selectedOptions = [{ textContent: 'French' }];
elements.speak.checked = true;
Object.assign(elements.audio, {
  addEventListener: (name, callback) => (listeners[name] = callback),
  removeEventListener: (name) => delete listeners[name],
  play: async () => setImmediate(() => listeners.ended?.()),
  pause: () => listeners.pause?.(),
});
let node,
  stopped = false,
  finalSent = false;
let selectedModels = { asr: 'audiocpp-nemotron', tts: 'compact', llm: 'llamacpp/gemma' };
const lifecycleModes = { image: 'load_on_first', video: 'unloaded' };
for (const id of ['tts-choice', 'conversation-actions', 'conversation-history', 'test-link', 'chat-link'])
  elements[id] = {};
for (const id of [
  'enable-asr',
  'enable-llm',
  'measurements',
  'measurement-rows',
  'clear-metrics',
  'workspace-title',
  'conversation-title',
  'llm-runtime',
])
  elements[id] = {
    children: [],
    append(...rows) {
      this.children.push(...rows);
    },
    prepend(...rows) {
      this.children.unshift(...rows);
    },
    replaceChildren(...rows) {
      this.children = rows;
    },
  };
Object.assign(elements, {
  'enable-tts': elements.speak,
  speak: elements.send,
  'capture-stop': elements.stop,
  'practice-audio': elements.audio,
  box: elements.transcript,
});
for (const id of ['load-enabled-models', 'unload-all']) elements[id] = {};
for (const id of [
  'learning-level',
  'auto-send',
  'assistant-practice-toggle',
  'assistant-mode-help',
  'interim-transcript',
  'save-conversation',
  'enable-image',
  'lifecycle-note',
  'lifecycle-log',
  'residency-asr',
  'residency-llm',
  'residency-tts',
  'residency-image',
  'residency-video',
  'correction-mode',
  'practice-prompt',
])
  elements[id] = { value: '', textContent: '', hidden: false, disabled: false, dataset: {}, onclick: null };
for (const id of [
  'asr-runtime',
  'asr-model-display',
  'llm-runtime',
  'llm-model-display',
  'tts-runtime',
  'tts-model-display',
  'image-runtime',
  'image-model-display',
  'video-runtime',
  'video-model-display',
])
  elements[id] = { value: '', textContent: '', title: '', hidden: false, dataset: {} };
elements['asr-silence'] = { value: '700', textContent: '', hidden: false, dataset: {} };
elements['asr-silence-value'] = { value: '', textContent: '700 ms', hidden: false, dataset: {} };
for (const id of ['load-asr', 'load-llm', 'load-tts'])
  elements[id] = { textContent: '', hidden: true, disabled: false };
const body = { dataset: {} };
const documentElement = { dataset: {} };
const context = browserContext({
  localStorage: { getItem: (key) => stored.get(key), setItem: (key, value) => stored.set(key, value) },
  AbortController,
  URLSearchParams,
  location: {
    pathname: practiceOnly ? '/practice' : '/test/',
    search: asrOnly ? '?mode=asr' : offStages ? '?mode=off' : practiceOnly ? '?mode=asr' : '',
  },
  Option: class {
    constructor(text, value) {
      this.textContent = text;
      this.value = value;
    }
  },
  document: {
    body,
    documentElement,
    getElementById: (id) => elements[id],
    querySelector: () => ({}),
    createElement: (tag) => makeNode(tag),
    createElementNS: (_namespace, tag) => makeNode(tag),
  },
  navigator: { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop: () => (stopped = true) }] }) } },
  AudioContext: class {
    constructor() {
      this.sampleRate = 16000;
      this.state = 'running';
      this.audioWorklet = { addModule: async () => {} };
    }
    async decodeAudioData() {
      return { duration: 0, numberOfChannels: 1 };
    }
    createMediaStreamSource() {
      return { connect() {}, disconnect() {} };
    }
    async resume() {}
    async close() {
      this.state = 'closed';
    }
  },
  OfflineAudioContext: class {
    constructor(_channels, length) {
      this.length = length;
    }
    createBufferSource() {
      return { buffer: null, connect() {}, start() {} };
    }
    async startRendering() {
      return { getChannelData: () => new Float32Array(this.length) };
    }
  },
  AudioWorkletNode: class {
    constructor() {
      this.port = {};
      node = this;
    }
    connect() {}
    disconnect() {}
  },
  fetch: async (url, options = {}) => {
    requests.push([url, options]);
    let value;
    if (url === '/practice/models') {
      if (options.method === 'POST') selectedModels = JSON.parse(options.body);
      value = {
        asr: [
          { id: 'audiocpp-nemotron', framework: 'AudioCpp', label: 'Nemotron', available: true },
          { id: 'nemo-speechcpp', framework: 'NeMo-Speech.cpp', label: 'Nemotron', available: true },
          { id: 'parakeetcpp-nemotron-streaming', framework: 'parakeet.cpp CPU', label: 'Nemotron', available: false },
        ],
        llm: [
          { id: 'llamacpp/gemma', label: 'Gemma', available: true },
          { id: 'llamacpp/alternate', label: 'Alternate', available: true },
        ],
        tts: [
          { id: 'kokoro', label: 'Kokoro', available: true },
          {
            id: 'compact',
            label: 'Compact',
            available: true,
            voice_mode: 'clone',
            voices: [
              { id: 'alpha', available: true },
              { id: 'beta', available: true },
            ],
          },
        ],
        selected: selectedModels,
        defaults: {
          workbench: { asr: 'audiocpp-nemotron', tts: 'compact', llm: 'llamacpp/gemma' },
          practice: { asr: 'audiocpp-nemotron', tts: 'kokoro', llm: 'llamacpp/gemma' },
        },
        test_tts: 'compact',
      };
    } else if (url === '/workspace/lifecycle')
      value = {
        log: 'fixture.jsonl',
        stages: {
          asr: { state: 'unloaded', mode: 'load_on_first' },
          llm: { state: 'unloaded', mode: 'load_on_first' },
          tts: { state: 'unloaded', mode: 'load_on_first' },
          image: { state: 'unloaded', mode: lifecycleModes.image },
          video: { state: 'unloaded', mode: lifecycleModes.video },
        },
        events: [],
      };
    else if (url.startsWith('/asr/status'))
      value = {
        ready: true,
        automatic_turns: true,
        engine: 'audiocpp-nemotron',
        chat_runtime: 'test',
        llm_model: 'gemma-e4b-q4.gguf',
        stages: {
          image: { runtime: 'sd.cpp', model: 'nova3d-q4' },
          video: { runtime: 'ComfyUI', model: 'ltx-2.5' },
        },
        speakers: [
          {
            id: 'alpha',
            label: 'Alpha',
            voice: 'alpha',
            description: 'A calm test speaker in a blue coat.',
            loras: [{ file: 'style.safetensors', weight: 0.6 }],
          },
        ],
        default_speaker: 'alpha',
        languages: {
          asr: {
            model: 'ASR',
            languages: [
              { code: 'fr', name: 'French' },
              { code: 'ja', name: 'Japanese' },
              { code: 'th', name: 'Thai' },
            ],
            notes: '',
          },
          tts: {
            model: 'Kokoro',
            languages: [
              { code: 'fr', name: 'French' },
              { code: 'ja', name: 'Japanese' },
              { code: 'th', name: 'Thai' },
            ],
            notes: '',
          },
          multilingual: {
            asr: {
              model: 'Cohere Transcribe 2.0',
              languages: [
                { code: 'fr', name: 'French' },
                { code: 'ja', name: 'Japanese' },
              ],
              notes: '',
            },
            tts: {
              model: 'Supertonic 3',
              languages: [
                { code: 'fr', name: 'French' },
                { code: 'ja', name: 'Japanese' },
              ],
              notes: '',
            },
            llm: {
              model: 'Gemma 4 E4B',
              languages: null,
              notes: '35+ languages supported out of the box, pre-trained on 140+ languages.',
            },
          },
          common: [
            { code: 'fr', locale: 'fr-fr', label: 'French', voice: 'ff_siwis', asr_language: 'fr' },
            { code: 'ja', locale: 'ja', label: 'Japanese', voice: 'jf_alpha', asr_language: 'ja' },
          ],
        },
      };
    else if (url.endsWith('/start')) value = { session: 'token' };
    else if (url.endsWith('/audio')) {
      assert.equal(options.body.byteLength % 1024, 0);
      value = { events: finalSent ? [] : [{ type: 'transcript.text.done', text: 'Bonjour' }] };
      finalSent = true;
    } else if (url === '/v1/chat/completions') value = { choices: [{ message: { content: 'Salut !' } }] };
    else value = { events: [] };
    return { ok: true, json: async () => value, blob: async () => new Blob(['wave']) };
  },
  URL: { createObjectURL: () => 'blob:test', revokeObjectURL() {} },
  Blob,
  FormData,
  window: { addEventListener() {} },
  setInterval: () => 1,
  clearInterval() {},
  setTimeout,
  clearTimeout,
  console,
  Float32Array,
  ArrayBuffer,
  DataView,
});
const tick = () => new Promise((resolve) => setImmediate(resolve));
(async () => {
  const shared = path.resolve(root, '../../../shared/browser');
  for (const name of ['pcm_audio.js', 'speech_tools.js', 'speech_client.js'])
    context.evaluate(fs.readFileSync(path.join(shared, name), 'utf8'), context);
  const html = fs.readFileSync(path.resolve(root, '../../../../tests/ui/speech.html'), 'utf8');
  const presentation = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  context.evaluate(presentation, context);
  assert.equal(documentElement.dataset.view, practiceOnly ? 'practice' : 'test');
  context.evaluate(fs.readFileSync(path.join(root, 'practice.js'), 'utf8'), context);
  context.evaluate(fs.readFileSync(path.join(root, 'practice-chat.js'), 'utf8'), context);
  assert.equal(context.document.title, practiceOnly ? 'Language practice' : 'Full stack test');
  if (offStages) {
    assert.equal(elements['enable-asr'].checked, false);
    assert.equal(elements['enable-llm'].checked, false);
    assert.equal(elements['enable-tts'].checked, false);
    assert.equal(elements['enable-image'].dataset.imageMode, 'off');
    assert.equal(elements['enable-image'].textContent, 'Image: Off');
    console.log('[OK] off mode starts every stage toggle off');
    return;
  }
  if (practiceOnly) {
    assert.equal(elements['enable-llm'].checked, true);
    assert.equal(elements['enable-tts'].checked, true);
    assert.equal(elements['workspace-title'].textContent, 'Language practice');
  }
  context.evaluate(fs.readFileSync(path.join(shared, 'workspace_lifecycle.js'), 'utf8'), context);
  await tick();
  await tick();
  assert.equal(elements['load-tts'].hidden, false, 'each stage offers its own mode control');
  assert.equal(elements['load-tts'].textContent, 'Loaded');
  await elements['load-tts'].onclick();
  assert.ok(
    requests.some(
      ([url, options]) =>
        url === '/workspace/lifecycle' &&
        options.method === 'POST' &&
        JSON.parse(options.body).stage === 'tts' &&
        JSON.parse(options.body).mode === 'preload',
    ),
    'the stage control sets the preload mode',
  );
  if (cached) {
    await tick();
    await tick();
    assert.equal(elements.language.value, 'ja');
    assert.equal(elements['learning-level'].value, 'B2');
    assert.equal(elements['auto-send'].checked, false);
    assert.equal(elements['correction-mode'].value, 'none');
    assert.equal(elements['llm-model'].value, 'llamacpp/alternate');
    context.evaluate(
      "preferences = {}; $('learning-level').value = 'A2'; $('auto-send').checked = true; $('correction-mode').value = 'brief';",
      context,
    );
    await context.evaluate('loadModelChoices()', context);
  }
  await tick();
  await tick();
  const savedCatalog = stored.get('speech-workspace.catalog.v1');
  assert.ok(savedCatalog, 'Verified option lists must be cached');
  assert.equal(
    elements['tts-model'].value,
    practiceOnly ? 'kokoro' : 'compact',
    'practice starts on multilingual defaults and workbench views on plain defaults',
  );
  elements['llm-model'].value = '';
  context.evaluate('restoreModelChoices()', context);
  assert.ok(elements['llm-model'].value, 'Cached choices render synchronously');
  assert.equal(elements['asr-model'].disabled, true, 'Cached availability must be verified before applying');
  await context.evaluate('loadModelChoices()', context);
  assert.equal(elements['asr-model'].options.length, 1, 'One model across runtime conversions');
  assert.equal(elements['asr-framework'].value, 'auto');
  assert.equal(context.evaluate('resolvedAsr().id', context), 'audiocpp-nemotron');
  elements['asr-framework'].value = 'nemo-speechcpp';
  elements['asr-framework'].onchange();
  assert.equal(context.evaluate('resolvedAsr().id', context), 'nemo-speechcpp');
  await context.evaluate('loadModelChoices()', context);
  assert.equal(elements['asr-framework'].value, 'nemo-speechcpp', 'Manual override survives refresh');
  elements['enable-asr'].checked = true;
  elements['enable-llm'].checked = true;
  await context.evaluate('applyModels()', context);
  assert.equal(selectedModels.asr, 'nemo-speechcpp', 'Apply sends the resolved runtime profile');
  context.evaluate(
    "modelCatalog.asr.find(row => row.id === 'nemo-speechcpp').available = false; fillAsrRuntimes()",
    context,
  );
  assert.equal(elements['asr-framework'].value, 'auto', 'Unavailable override falls back to Auto');
  elements['asr-framework'].onchange();
  await context.evaluate('applyModels()', context);
  assert.equal(selectedModels.asr, 'audiocpp-nemotron');
  await context.evaluate('loadModelChoices()', context);
  const correction = elements['correction-mode'];
  assert.equal(correction.value, 'brief');
  correction.value = 'none';
  correction.onchange();
  const storedPreferences = JSON.parse(stored.get('speech-workspace.preferences.v1'));
  assert.equal(storedPreferences.corrections, 'none');
  const scope = practiceOnly ? 'practice' : 'workbench';
  const otherScope = practiceOnly ? 'workbench' : 'practice';
  assert.equal(storedPreferences.models[scope].tts, practiceOnly ? 'kokoro' : 'compact');
  assert.equal(storedPreferences.models[otherScope], undefined, 'Model choices stay scoped per view');
  assert.match(elements['practice-prompt'].value, /Do not correct my language/);
  correction.value = 'full';
  correction.onchange();
  assert.match(elements['practice-prompt'].value, /Correct my language fully/);
  const wave = await context.evaluate('wav(new Float32Array([0, 1, -1]), 16000).arrayBuffer()', context);
  assert.equal(Buffer.from(wave).toString('ascii', 0, 4), 'RIFF');
  assert.equal(new DataView(wave).getInt16(46, true), 32767);
  context.evaluate("record('older', 1); record('newer', 2)", context);
  assert.equal(elements['measurement-rows'].children[0].children[0].textContent, 'newer');
  elements['measurement-rows'].replaceChildren();
  await tick();
  elements['enable-llm'].checked = !asrOnly;
  elements.language.value = asrOnly ? 'fr' : 'fr-fr';
  await elements.record.onclick();
  assert.equal(elements.record.ariaLabel, 'Stop microphone');
  assert.equal(elements.record.disabled, false);
  for (let i = 0; i < 4; i++) node.port.onmessage({ data: new Float32Array(512) });
  await context.evaluate('flushMicrophone()', context);
  await tick();
  await tick();
  if (asrOnly) {
    assert.equal(elements.transcript.value, 'Bonjour');
    await elements.send.onclick();
    assert.ok(!requests.some(([url]) => ['/v1/chat/completions', '/v1/audio/speech'].includes(url)));
    assert.equal(elements['enable-llm'].checked, false);
    assert.equal(elements['enable-tts'].checked, false);
    assert.ok(elements.language.options.some((row) => row.value === 'th'));
    await elements.record.onclick();
    assert.ok(stopped);
    selectedModels.tts = 'compact'; // Another practice tab changed TTS after this panel loaded.
    await context.evaluate('applyModels()', context);
    assert.equal(selectedModels.tts, 'compact');
    console.log('[OK] ASR-only mode recognizes speech without chat/TTS, including languages outside TTS coverage');
    return;
  }
  const assistantLabel = practiceOnly ? 'Tutor' : 'Alpha';
  assert.match(elements.history.textContent, /You: Bonjour/);
  assert.match(elements.history.textContent, new RegExp(`${assistantLabel}: Salut`));
  assert.match(elements.history.textContent, new RegExp(`${assistantLabel}: Salut!`));
  assert.doesNotMatch(elements.history.textContent, /Salut\s+!/);
  const llmMeasurement = elements['measurement-rows'].children.find(
    (row) => row.children[0].textContent === 'LLM reply',
  );
  assert.equal(llmMeasurement.children[1].textContent, 'gemma-e4b-q4.gguf');
  const overlappedTurn = elements['measurement-rows'].children.find(
    (row) => row.children[0].textContent === 'Turn including playback',
  );
  assert.match(overlappedTurn.children[1].textContent, practiceOnly ? /kokoro$/ : /compact$/);
  const speech = requests.find(([url]) => url === '/v1/audio/speech');
  assert.equal(JSON.parse(speech[1].body).voice, 'ff_siwis');
  assert.equal(JSON.parse(speech[1].body).options.language, 'fr-fr');
  const prompt = JSON.parse(requests.find(([url]) => url === '/v1/chat/completions')[1].body).messages[0].content;
  assert.match(prompt, /CEFR A2/);
  assert.match(prompt, /Correct my language fully/);
  assert.match(elements['asr-languages'].textContent, /Cohere Transcribe 2\.0/);
  assert.match(elements['asr-languages'].textContent, /Japanese/);
  assert.match(elements['tts-languages'].textContent, /Supertonic 3/);
  assert.match(elements['llm-languages'].textContent, /Gemma 4 E4B/);
  assert.match(elements['llm-languages'].textContent, /35\+/);
  assert.doesNotMatch(elements['llm-languages'].textContent, /audio/i);
  assert.equal(elements['asr-runtime'].textContent, 'AudioCpp');
  assert.equal(elements['asr-model-display'].textContent, 'Nemotron');
  assert.equal(elements['llm-runtime'].textContent, 'test');
  assert.equal(elements['llm-model-display'].textContent, 'Gemma');
  assert.equal(elements['tts-runtime'].textContent, 'AudioCpp');
  assert.equal(elements['tts-model-display'].textContent, practiceOnly ? 'Kokoro' : 'Compact');
  assert.equal(elements['image-model-display'].textContent, 'nova3d-q4');
  assert.equal(elements['video-model-display'].textContent, 'ltx-2.5');
  assert.equal(elements.language.options.length, 2);
  await elements.record.onclick();
  assert.ok(stopped);
  assert.ok(requests.some(([url]) => url === '/asr/live/token/stop'));
  elements['auto-send'].checked = false;
  finalSent = false;
  const beforeReview = requests.filter(([url]) => url === '/v1/chat/completions').length;
  await elements.record.onclick();
  node.port.onmessage({ data: new Float32Array(512) });
  await context.evaluate('flushMicrophone()', context);
  await tick();
  assert.equal(elements.transcript.value, 'Bonjour');
  assert.equal(requests.filter(([url]) => url === '/v1/chat/completions').length, beforeReview);
  await elements.record.onclick();
  elements['auto-send'].checked = true;

  elements.language.value = 'ja';
  elements.transcript.value = 'Hello';
  await elements.send.onclick();
  const japanese = requests.filter(([url]) => url === '/v1/audio/speech').at(-1);
  assert.equal(JSON.parse(japanese[1].body).voice, 'jf_alpha');
  elements['llm-model'].value = 'llamacpp/alternate';
  elements['llm-model'].onchange();
  assert.match(elements['model-status'].textContent, /Pending/);
  const history = elements.history.textContent;
  const switchedTts = practiceOnly ? 'compact' : 'kokoro';
  elements['tts-model'].value = switchedTts;
  await context.evaluate('applyModels()', context);
  assert.equal(selectedModels.tts, switchedTts);
  assert.equal(selectedModels.llm, 'llamacpp/alternate');
  assert.equal(elements.history.textContent, history);
  assert.match(
    overlappedTurn.children[1].textContent,
    practiceOnly ? /kokoro$/ : /compact$/,
    'Model switches must not relabel earlier rows',
  );
  elements['enable-asr'].checked = false;
  await elements['enable-asr'].onchange();
  elements['enable-llm'].checked = false;
  await elements['enable-llm'].onchange();
  const start = requests.length;
  await elements.send.onclick();
  assert.ok(requests.slice(start).some(([url]) => url === '/v1/audio/speech'));
  assert.ok(
    !requests
      .slice(start)
      .some(([url]) => (url.includes('/asr/') && !url.startsWith('/asr/status')) || url === '/v1/chat/completions'),
  );
  elements['enable-tts'].checked = false;
  elements['enable-llm'].checked = true;
  await elements['enable-tts'].onchange();
  const chatOnly = requests.length;
  await elements.send.onclick();
  assert.ok(requests.slice(chatOnly).some(([url]) => url === '/v1/chat/completions'));
  assert.ok(!requests.slice(chatOnly).some(([url]) => url === '/v1/audio/speech'));
  elements['enable-llm'].checked = false;
  const noStages = requests.length;
  await elements.send.onclick();
  assert.ok(
    !requests
      .slice(noStages)
      .some(([url]) => url === '/v1/audio/speech' || url === '/v1/chat/completions' || url.includes('/asr/')),
  );
  assert.ok(elements['measurement-rows'].children.length > 0);
  const originalFetch = context.fetch;
  let finishChat;
  context.fetch = async (url, options) => {
    if (url === '/v1/chat/completions') await new Promise((resolve) => (finishChat = resolve));
    return originalFetch(url, options);
  };
  elements['enable-llm'].checked = true;
  elements['enable-tts'].checked = false;
  const beforeCancel = elements.history.textContent;
  const pendingReply = elements.send.onclick();
  await tick();
  context.evaluate('cancelTurn()', context);
  finishChat();
  await pendingReply;
  await tick();
  await tick();
  assert.equal(elements.history.textContent, beforeCancel, 'Canceled replies must not update the conversation');
  assert.equal(elements.send.disabled, false);
  assert.equal(elements['unload-all'].disabled, false);
  assert.equal(elements['residency-llm'].dataset.state, 'unloaded');
  assert.match(elements.status.textContent, /canceled/);
  context.fetch = originalFetch;
  elements['correction-mode'].value = 'none';
  elements['learning-level'].value = 'B2';
  await elements.send.onclick();
  const latestPrompt = JSON.parse(requests.filter(([url]) => url === '/v1/chat/completions').at(-1)[1].body).messages[0]
    .content;
  assert.match(latestPrompt, /CEFR B2/);
  assert.match(latestPrompt, /Do not correct/);
  elements['enable-asr'].checked = true;
  await elements['enable-asr'].onchange();
  elements['auto-send'].checked = false;
  finalSent = false;
  const replayStart = requests.filter(([url]) => url === '/asr/live/start').length;
  const realSetTimeout = context.setTimeout;
  context.setTimeout = (fn) => setImmediate(fn);
  try {
    await context.evaluate('replayThroughTurns({arrayBuffer: async () => new ArrayBuffer(8)})', context);
  } finally {
    context.setTimeout = realSetTimeout;
  }
  assert.equal(elements.transcript.value, 'Bonjour');
  assert.ok(requests.filter(([url]) => url === '/asr/live/start').length > replayStart);
  assert.ok(requests.some(([url]) => url === '/asr/live/token/stop'));
  const getMedia = context.navigator.mediaDevices.getUserMedia;
  let grantMicrophone,
    cancelledTrack = false;
  context.navigator.mediaDevices.getUserMedia = () => new Promise((resolve) => (grantMicrophone = resolve));
  const beforeCapture = requests.filter(([url]) => url === '/asr/live/start').length;
  const pendingCapture = elements.record.onclick();
  await elements.record.onclick();
  grantMicrophone({ getTracks: () => [{ stop: () => (cancelledTrack = true) }] });
  await pendingCapture;
  assert.ok(cancelledTrack, 'A microphone granted after cancellation must be released');
  assert.equal(requests.filter(([url]) => url === '/asr/live/start').length, beforeCapture);
  context.navigator.mediaDevices.getUserMedia = getMedia;
  if (!practiceOnly) {
    assert.equal(context.evaluate('typeof SpeechWorkspace.runAll', context), 'undefined');
    await elements.clear.onclick();
    assert.equal(elements.history.children.length, 0);
    const generated = [];
    context.SpeechMedia = {
      imageEnabled: () => true,
      async generateImage({ signal, prompt, loras = [], onImage }) {
        generated.push([Boolean(signal), prompt, loras]);
        onImage?.('data:image/png;base64,QUJD');
        return { b64: 'QUJD' };
      },
      async generateVideo() {},
    };
    lifecycleModes.image = 'load_on_first';
    lifecycleModes.video = 'unloaded';
    context.evaluate(
      "SpeechWorkspace.lifecycle({stages:{asr:{mode:'load_on_first'},tts:{mode:'load_on_first'},llm:{mode:'load_on_first'},image:{mode:'load_on_first'},video:{mode:'unloaded'}}})",
      context,
    );
    elements['enable-asr'].checked = true;
    elements['enable-llm'].checked = true;
    elements['enable-tts'].checked = true;
    assert.equal(elements['enable-image'].dataset.imageMode, 'llm', 'default image source is the LLM reply');
    assert.equal(elements['enable-image'].textContent, 'Image: LLM');
    context.evaluate('refreshLanguages()', context);
    assert.equal(elements['speaker-picker'].hidden, false, 'speaker selector shows when profiles exist');
    assert.deepEqual(
      elements.speaker.options.map((option) => option.value),
      ['alpha'],
    );
    assert.equal(elements.speaker.value, 'alpha', 'default speaker is selected');
    assert.equal(elements.voice.value, 'alpha', 'default speaker selects its voice');
    assert.ok(!elements.voice.options.some((option) => option.value === ''), 'voice selector has no Default option');
    elements.language.value = 'fr-fr';
    elements.transcript.value = 'Default picture';
    await elements.send.onclick();
    assert.equal(generated.length, 1, 'default speaker supplies the image visuals');
    assert.deepEqual(generated[0], [
      true,
      'A calm test speaker in a blue coat., Salut!',
      [{ file: 'style.safetensors', weight: 0.6 }],
    ]);
    assert.match(elements.history.textContent, /Alpha: Salut!/, 'default speaker labels the assistant');
    await elements.clear.onclick();
    generated.length = 0;
    elements.language.value = 'fr-fr';
    elements.transcript.value = 'Make a picture';
    const beforeTurn = requests.length;
    await elements.send.onclick();
    assert.ok(requests.slice(beforeTurn).some(([url]) => url === '/v1/chat/completions'));
    assert.match(elements.history.textContent, /Alpha: Salut!/, 'selected speaker names the assistant');
    assert.equal(generated.length, 1, 'active Image toggle generates an image for a normal request');
    assert.deepEqual(generated[0], [
      true,
      'A calm test speaker in a blue coat., Salut!',
      [{ file: 'style.safetensors', weight: 0.6 }],
    ]);
    assert.ok(elements['measurement-rows'].children.some((row) => row.children[0].textContent === 'Image request'));
    assert.ok(
      elements.history.children[1].children.some(
        (child) => child.tagName === 'IMG' && child.src === 'data:image/png;base64,QUJD',
      ),
      'image attaches to the LLM reply',
    );
    let buttons = elements.history.querySelectorAll('.message-actions button');
    assert.equal(buttons.length, 4, 'each user and tutor message has TTS and image icons');
    assert.deepEqual(
      buttons.map((button) => button.attributes['aria-label']),
      ['Generate TTS', 'Generate image', 'Generate TTS', 'Generate image'],
    );
    await buttons[1].onclick();
    assert.equal(generated.length, 2);
    assert.deepEqual(generated[1], [
      true,
      'A calm test speaker in a blue coat., Make a picture',
      [{ file: 'style.safetensors', weight: 0.6 }],
    ]);
    elements['enable-tts'].checked = false;
    await elements['enable-tts'].onchange();
    buttons = elements.history.querySelectorAll('.message-actions button');
    assert.equal(buttons[0].disabled, false, 'TTS icon stays clickable when normal requests skip TTS');
    const beforeSpeech = requests.filter(([url]) => url === '/v1/audio/speech').length;
    await buttons[0].onclick();
    const speechRequests = requests.filter(([url]) => url === '/v1/audio/speech');
    assert.equal(speechRequests.length, beforeSpeech + 1);
    assert.equal(JSON.parse(speechRequests.at(-1)[1].body).input, 'Make a picture');
    assert.ok(elements['measurement-rows'].children.some((row) => row.children[0].textContent === 'TTS response'));
    elements['enable-tts'].checked = true;
    await elements['enable-tts'].onchange();
    await elements.clear.onclick();
    await elements['enable-image'].onclick();
    assert.equal(elements['enable-image'].dataset.imageMode, 'off');
    assert.equal(elements['enable-image'].textContent, 'Image: Off');
    const chatCount = () => requests.filter(([url]) => url === '/v1/chat/completions').length;
    const imageCountBeforeOff = generated.length;
    const chatBeforeOff = chatCount();
    elements.transcript.value = 'A red cube';
    await elements.send.onclick();
    assert.equal(chatCount(), chatBeforeOff + 1, 'Off image source keeps normal LLM requests');
    assert.equal(generated.length, imageCountBeforeOff, 'Off image source skips automatic image generation');
    assert.ok(!elements.history.children.some((message) => message.children.some((child) => child.tagName === 'IMG')));
    buttons = elements.history.querySelectorAll('.message-actions button');
    assert.equal(buttons[1].disabled, false, 'image icon stays clickable when normal requests skip image');
    await elements['enable-image'].onclick();
    assert.equal(elements['enable-image'].dataset.imageMode, 'user');
    assert.equal(elements['enable-image'].textContent, 'Image: User');
    await elements.clear.onclick();
    generated.length = 0;
    elements.transcript.value = 'User prompt only';
    await elements.send.onclick();
    assert.equal(generated.length, 1, 'User image source generates from the user message');
    assert.deepEqual(generated[0], [
      true,
      'A calm test speaker in a blue coat., User prompt only',
      [{ file: 'style.safetensors', weight: 0.6 }],
    ]);
    assert.ok(
      elements.history.children[0].children.some((child) => child.tagName === 'IMG'),
      'user image attaches to the user message',
    );
    assert.ok(
      !elements.history.children[1].children.some((child) => child.tagName === 'IMG'),
      'user image does not attach to the LLM reply',
    );
    await elements['enable-image'].onclick();
    assert.equal(elements['enable-image'].dataset.imageMode, 'llm');
    assert.equal(elements['enable-image'].textContent, 'Image: LLM');
    elements['enable-llm'].checked = false;
    const generatedWithoutLlm = generated.length;
    elements.transcript.value = 'No LLM image';
    await elements.send.onclick();
    assert.equal(generated.length, generatedWithoutLlm, 'LLM image source is skipped while LLM is off');
    elements['enable-llm'].checked = true;
    await elements.clear.onclick();
    await tick();
    await tick();
    lifecycleModes.image = 'unloaded';
    lifecycleModes.video = 'unloaded';
    context.evaluate(
      "SpeechWorkspace.lifecycle({stages:{asr:{mode:'load_on_first'},tts:{mode:'load_on_first'},llm:{mode:'load_on_first'},image:{mode:'unloaded'},video:{mode:'unloaded'}}})",
      context,
    );
    const generatedBeforeDisabled = generated.length;
    const chatBeforeUnloaded = chatCount();
    elements.transcript.value = 'A blue cube';
    await elements.send.onclick();
    assert.equal(chatCount(), chatBeforeUnloaded + 1);
    assert.equal(generated.length, generatedBeforeDisabled, 'unloaded image stage skips image generation');
    buttons = elements.history.querySelectorAll('.message-actions button');
    assert.equal(buttons[1].disabled, true);
    await buttons[1].onclick();
    assert.equal(generated.length, generatedBeforeDisabled, 'disabled image stage blocks the message image action');
  }
  console.log('[OK] Tutor settings, transcript review, request cancellation and pending-capture cleanup');
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
