const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { browserContext } = require('../../../../shared/browser_harness.cjs');

function element() {
  const listeners = new Map();
  return {
    value: '',
    textContent: '',
    className: '',
    title: '',
    placeholder: '',
    src: '',
    download: '',
    hidden: false,
    disabled: false,
    selected: false,
    children: [],
    dataset: {},
    append(...children) {
      this.children.push(...children);
    },
    prepend(...children) {
      this.children.unshift(...children);
    },
    replaceChildren(...children) {
      this.children = children;
    },
    get options() {
      return this.children;
    },
    get selectedOptions() {
      return this.children.filter((child) => child.selected);
    },
    addEventListener(type, listener) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(listener);
    },
    dispatch(type) {
      for (const listener of listeners.get(type) || []) listener({ target: this });
    },
    setAttribute() {},
    remove() {},
    querySelectorAll() {
      return [];
    },
  };
}
const elements = new Map();
const document = {
  documentElement: { dataset: { view: 'comparison' } },
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  },
  createElement() {
    return element();
  },
  querySelectorAll() {
    return [];
  },
};
elements.set('comparison-mode', Object.assign(element(), { value: 'speech' }));
elements.set('comparison-image-count', Object.assign(element(), { value: '1' }));
const requests = [];
const context = browserContext({
  document,
  console,
  performance,
  AbortController,
  DOMException,
  localStorage: { getItem: (key) => (key === 'workbench-token' ? 'secret' : null) },
  async fetch(url, options = {}) {
    if (String(url) === '/api/ui') {
      return {
        ok: true,
        status: 200,
        async json() {
          return {
            image_models: ['z-image-turbo-q4', 'nova3d-q4'],
            image_defaults: {
              'nova3d-q4': { width: 832, height: 1216, seed: 42 },
              'z-image-turbo-q4': { width: 832, height: 1216, seed: 42 },
            },
            stages: [{ view: 'images', model: 'nova3d-q4' }],
          };
        },
        async text() {
          return '';
        },
      };
    }
    const payload = JSON.parse(options.body);
    requests.push({ payload, headers: options.headers });
    await new Promise((resolve) => setTimeout(resolve, 1));
    return {
      ok: true,
      status: 200,
      async json() {
        return { data: [{ b64_json: 'QUJD' }] };
      },
      async text() {
        return '';
      },
    };
  },
});
const source = fs.readFileSync(
  path.join(__dirname, '../../../../../launchers/workbench/ui/speech/image_comparison.js'),
  'utf8',
);
context.evaluate(source, context);

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function until(check, label) {
  for (let attempt = 0; attempt < 100; attempt++) {
    if (check()) return;
    await wait(5);
  }
  throw new Error(`Timed out: ${label}`);
}

(async () => {
  assert.equal(elements.get('comparison-image-choices').hidden, true);
  assert.equal(elements.get('comparison-speech-choices').hidden, false);
  const mode = elements.get('comparison-mode');
  mode.value = 'image';
  mode.dispatch('change');
  await until(() => elements.get('comparison-image-models').options.length === 2, 'image models load');
  assert.deepEqual(
    elements.get('comparison-image-models').selectedOptions.map((option) => option.value),
    ['nova3d-q4'],
  );
  elements.get('comparison-all-image-models').dispatch('click');
  assert.equal(elements.get('comparison-image-models').selectedOptions.length, 2);
  elements.get('comparison-image-count').value = '2';
  elements.get('comparison-image-count').dispatch('change');
  elements.get('comparison-text').value = 'A lighthouse at dawn';
  elements.get('comparison-text').dispatch('input');
  assert.match(elements.get('comparison-status').textContent, /2 models × 2 = 4 images/);
  elements.get('comparison-run').dispatch('click');
  await until(
    () => requests.length === 4 && elements.get('comparison-status').textContent.startsWith('Done'),
    'images',
  );
  assert.deepEqual(
    requests.map((request) => [request.payload.model, request.payload.seed]),
    [
      ['nova3d-q4', 42],
      ['nova3d-q4', 43],
      ['z-image-turbo-q4', 42],
      ['z-image-turbo-q4', 43],
    ],
  );
  for (const request of requests) {
    assert.equal(request.payload.prompt, 'A lighthouse at dawn');
    assert.equal(request.payload.width, 832);
    assert.equal(request.payload.height, 1216);
    assert.equal(request.headers['X-Workbench-Token'], 'secret');
  }
  const batch = elements.get('comparison-batches').children[0];
  const groups = batch.children.filter((child) => child.className === 'comparison-image-model');
  assert.equal(groups.length, 2);
  assert.equal(groups[0].children[1].children.length, 2);
  const card = groups[0].children[1].children[0];
  assert.equal(card.children[0].src, 'data:image/png;base64,QUJD');
  assert.equal(card.children.find((child) => child.className === 'actions').children[0].download, 'nova3d-q4-42.png');
  assert.equal(elements.get('comparison-run').disabled, false);
  elements.get('comparison-clear').dispatch('click');
  assert.equal(elements.get('comparison-status').textContent, 'Images cleared.');
  mode.value = 'speech';
  mode.dispatch('change');
  assert.equal(elements.get('comparison-image-choices').hidden, true);
  assert.equal(elements.get('comparison-speech-choices').hidden, false);
  assert.equal(elements.get('comparison-clear').textContent, 'Clear all WAVs');
  console.log('PASS: image comparison model matrix, shared prompt, seed sequence, cards, token header and mode switch');
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
