const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { browserContext } = require('../../../../shared/browser_harness.cjs');

function element() {
  return {
    value: '',
    textContent: '',
    hidden: false,
    disabled: false,
    src: '',
    onclick: null,
    classList: {
      contains() {
        return false;
      },
    },
    click() {},
    addEventListener() {},
    setAttribute() {},
    removeAttribute() {},
  };
}
const elements = new Map();
const document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  },
  createElement: element,
  querySelectorAll() {
    return [];
  },
  documentElement: { dataset: {} },
};
const requests = [];
const modes = { image: 'load_on_first', video: 'load_on_first' };
let pageBusy = false;
const lifecycleListeners = [];
const context = browserContext({
  document,
  console,
  URL,
  SpeechTools: undefined,
  SpeechLifecycle: {
    snapshot: () => ({ stages: { image: { mode: modes.image }, video: { mode: modes.video } } }),
    onChange: (listener) => lifecycleListeners.push(listener),
  },
  SpeechWorkspace: {
    busy: () => pageBusy,
    setBusy: (value) => {
      pageBusy = value;
    },
    record() {},
  },
  async fetch(url, options) {
    const payload = JSON.parse(options.body);
    requests.push({ url: String(url), payload, signal: options.signal });
    if (payload.backend === 'comfyui-video')
      return {
        ok: true,
        status: 200,
        async json() {
          return { video: { b64: 'QUJD', filename: 'clip.mp4' } };
        },
        async text() {
          return '';
        },
      };
    if (payload.backend === 'comfyui-image')
      return {
        ok: true,
        status: 200,
        async json() {
          return { image: { b64: 'QUJD', filename: 'pic.webp', mime: 'image/webp' } };
        },
        async text() {
          return '';
        },
      };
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
for (const name of ['speech_tools.js', 'image_generation.js', 'video_generation.js'])
  context.evaluate(
    fs.readFileSync(path.join(__dirname, '../../../../../launchers/workbench/ui/shared/browser', name), 'utf8'),
    context,
  );

(async () => {
  document.getElementById('box').value = 'a lighthouse at dawn';
  document.getElementById('image-width').value = '832';
  document.getElementById('image-steps').value = '20';
  let image;
  await context.SpeechMedia.generateImage({ prompt: 'a lighthouse at dawn', onImage: (src) => (image = src) });
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/v1/images/generations');
  assert.deepEqual(requests[0].payload, {
    prompt: 'a lighthouse at dawn',
    response_format: 'b64_json',
    width: 832,
    steps: 20,
  });
  assert.equal(image, 'data:image/png;base64,QUJD');
  document.getElementById('image-backend').value = 'comfyui-image';
  document.getElementById('image-seed').value = '7';
  image = null;
  await context.SpeechMedia.generateImage({ onImage: (src) => (image = src) });
  assert.equal(requests[1].url, '/workspace/generate');
  assert.deepEqual(requests[1].payload, {
    backend: 'comfyui-image',
    prompt: 'a lighthouse at dawn',
    width: 832,
    steps: 20,
    seed: 7,
  });
  assert.equal(image, 'data:image/webp;base64,QUJD');
  document.getElementById('video-prompt').value = 'waves at dawn';
  document.getElementById('video-resolution').value = '832';
  document.getElementById('video-seconds').value = '5';
  document.getElementById('video-fps').value = '24';
  document.getElementById('video-result-figure').hidden = true;
  await context.SpeechMedia.generateVideo({});
  assert.equal(requests[2].url, '/workspace/generate');
  assert.deepEqual(requests[2].payload, {
    backend: 'comfyui-video',
    prompt: 'waves at dawn',
    resolution: 832,
    seconds: 5,
    fps: 24,
  });
  assert.equal(document.getElementById('video-result').src, 'data:video/mp4;base64,QUJD');
  assert.equal(document.getElementById('video-result-figure').hidden, false);
  assert.equal(document.getElementById('video-result-status').textContent, '');
  const signal = { aborted: false };
  let inlineImage;
  await context.SpeechMedia.generateImage({ signal, prompt: 'message text', onImage: (src) => (inlineImage = src) });
  assert.equal(requests.at(-1).signal, signal);
  assert.equal(requests.at(-1).payload.prompt, 'message text');
  assert.equal(inlineImage, 'data:image/webp;base64,QUJD');
  modes.image = 'unloaded';
  modes.video = 'load_on_first';
  lifecycleListeners.forEach((listener) => listener());
  assert.equal(context.SpeechMedia.imageEnabled(), false);
  assert.equal(document.getElementById('video-generate').disabled, false);
  pageBusy = true;
  context.SpeechMedia.sync();
  assert.equal(document.getElementById('video-generate').disabled, true);
  pageBusy = false;
  context.SpeechMedia.sync();
  assert.equal(document.getElementById('video-generate').disabled, false);
  modes.image = 'load_on_first';
  modes.video = 'unloaded';
  lifecycleListeners.forEach((listener) => listener());
  assert.equal(context.SpeechMedia.imageEnabled(), true);
  assert.equal(document.getElementById('video-generate').disabled, true);
})();
