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
const root = path.resolve(__dirname, '../../../../../launchers/workbench/ui/speech');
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

module.exports = {
  asrOnly,
  assert,
  browserContext,
  cached,
  elements,
  fs,
  makeNode,
  offStages,
  path,
  practiceOnly,
  requests,
  root,
  stored,
};
