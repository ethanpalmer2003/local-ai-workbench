const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

let panelOpen = true;
let panelClosed = false;
function element() {
  return {value: '', textContent: '', hidden: false, disabled: false, src: '', onclick: null,
    classList: {contains(name) { return name === 'open' && panelOpen; }},
    click() { if (this === elements.get('settings-close')) { panelClosed = true; panelOpen = false; } },
    addEventListener() {}, setAttribute() {}, removeAttribute() {}};
}
const elements = new Map();
const document = {getElementById(id) { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); },
  createElement: element, querySelectorAll() { return []; }, documentElement: {dataset: {}}};
const requests = [], records = [], lifecycleListeners = [];
const modes = {image: 'on_demand_load', video: 'on_demand_load'};
let pageBusy = false;
const context = vm.createContext({document, console, URL, SpeechTools: undefined,
  SpeechLifecycle: {
    snapshot: () => ({stages: {image: {mode: modes.image}, video: {mode: modes.video}}}),
    onChange: listener => lifecycleListeners.push(listener)
  },
  SpeechWorkspace: {
    busy: () => pageBusy,
    setBusy: value => { pageBusy = value; },
    record: (...args) => records.push(args)
  },
  async fetch(url, options) {
    const payload = JSON.parse(options.body);
    requests.push({url: String(url), payload, signal: options.signal});
    if (payload.backend === 'comfyui-video')
      return {ok: true, status: 200, async json() { return {video: {b64: 'QUJD', filename: 'clip.mp4'}}; },
        async text() { return ''; }};
    if (payload.backend === 'comfyui-image')
      return {ok: true, status: 200, async json() { return {image: {b64: 'QUJD', filename: 'pic.webp', mime: 'image/webp'}}; },
        async text() { return ''; }};
    return {ok: true, status: 200, async json() { return {data: [{b64_json: 'QUJD'}]}; },
      async text() { return ''; }};
  }});
for (const name of ['speech_tools.js', 'image_generation.js', 'video_generation.js'])
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../../../launchers/shared/browser', name), 'utf8'), context);

(async () => {
  document.getElementById('image-prompt').value = 'a lighthouse at dawn';
  document.getElementById('image-width').value = '832';
  document.getElementById('image-steps').value = '20';
  document.getElementById('image-result-figure').hidden = true;
  await document.getElementById('image-generate').onclick();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/v1/images/generations');
  // - empty fields are omitted so the proxy fills its defaults, set fields travel as numbers
  assert.deepEqual(requests[0].payload, {prompt: 'a lighthouse at dawn', response_format: 'b64_json', width: 832, steps: 20});
  assert.equal(document.getElementById('image-result').src, 'data:image/png;base64,QUJD');
  assert.equal(document.getElementById('image-result-figure').hidden, false);
  assert.equal(document.getElementById('image-result-status').textContent, '');
  assert.equal(panelClosed, true, 'a generated image closes the settings panel so the result is visible');
  assert.equal(document.getElementById('image-generate').disabled, false);
  document.getElementById('image-backend').value = 'comfyui-image';
  document.getElementById('image-seed').value = '7';
  await document.getElementById('image-generate').onclick();
  assert.equal(requests[1].url, '/workspace/generate');
  assert.deepEqual(requests[1].payload, {backend: 'comfyui-image', prompt: 'a lighthouse at dawn', width: 832, steps: 20, seed: 7});
  assert.equal(document.getElementById('image-result').src, 'data:image/webp;base64,QUJD');
  document.getElementById('video-prompt').value = 'waves at dawn';
  document.getElementById('video-resolution').value = '832';
  document.getElementById('video-seconds').value = '5';
  document.getElementById('video-fps').value = '24';
  document.getElementById('video-result-figure').hidden = true;
  await document.getElementById('video-generate').onclick();
  assert.equal(requests[2].url, '/workspace/generate');
  assert.deepEqual(requests[2].payload, {backend: 'comfyui-video', prompt: 'waves at dawn', resolution: 832, seconds: 5, fps: 24});
  assert.equal(document.getElementById('video-result').src, 'data:video/mp4;base64,QUJD');
  assert.equal(document.getElementById('video-result-figure').hidden, false);
  assert.equal(document.getElementById('video-result-status').textContent, '');
  assert.equal(document.getElementById('video-generate').disabled, false);
  assert.ok(records.some(row => row[0] === 'Image request' && row[2] === 'complete'));
  assert.ok(records.some(row => row[0] === 'Video request' && row[2] === 'complete'));
  const signal = {aborted: false};
  let inlineImage;
  await context.SpeechMedia.generateImage({signal, prompt: 'message text', onImage: src => inlineImage = src});
  assert.equal(requests.at(-1).signal, signal);
  assert.equal(requests.at(-1).payload.prompt, 'message text');
  assert.equal(inlineImage, 'data:image/webp;base64,QUJD');
  modes.image = 'unloaded'; lifecycleListeners.forEach(listener => listener());
  assert.equal(document.getElementById('image-generate').disabled, true);
  const beforeDisabledImage = requests.length;
  await document.getElementById('image-generate').onclick();
  assert.equal(requests.length, beforeDisabledImage);
  modes.image = 'on_demand_load'; modes.video = 'unloaded'; lifecycleListeners.forEach(listener => listener());
  assert.equal(document.getElementById('image-generate').disabled, false);
  assert.equal(document.getElementById('video-generate').disabled, true);
  const beforeDisabledVideo = requests.length;
  await document.getElementById('video-generate').onclick();
  assert.equal(requests.length, beforeDisabledVideo);
})();
