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
const requests = [];
const context = vm.createContext({document, console, URL, SpeechTools: undefined,
  async fetch(url, options) {
    const payload = JSON.parse(options.body);
    requests.push({url: String(url), payload});
    if (payload.backend === 'comfyui-video')
      return {ok: true, status: 200, async json() { return {video: {b64: 'QUJD', filename: 'clip.mp4'}}; },
        async text() { return ''; }};
    return {ok: true, status: 200, async json() { return {data: [{b64_json: 'QUJD'}]}; },
      async text() { return ''; }};
  }});
for (const name of ['speech_tools.js', 'image_generation.js'])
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
  assert.match(document.getElementById('image-result-status').textContent, /Generated/);
  assert.equal(panelClosed, true, 'a generated image closes the settings panel so the result is visible');
  assert.equal(document.getElementById('image-generate').disabled, false);
  document.getElementById('image-backend').value = 'comfyui-video';
  document.getElementById('image-seconds').value = '5';
  await document.getElementById('image-generate').onclick();
  assert.equal(requests[1].url, '/workspace/generate');
  assert.deepEqual(requests[1].payload, {backend: 'comfyui-video', prompt: 'a lighthouse at dawn', resolution: 832, seconds: 5});
  assert.equal(document.getElementById('generation-video').src, 'data:video/mp4;base64,QUJD');
  assert.equal(document.getElementById('generation-video').hidden, false);
  assert.equal(document.getElementById('image-result').hidden, true);
})();
