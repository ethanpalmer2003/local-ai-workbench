const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { browserContext } = require('../../../../shared/browser_harness.cjs');

function node(tag = 'div') {
  const listeners = new Map();
  return {
    tag,
    children: [],
    dataset: {},
    textContent: '',
    append(...children) {
      this.children.push(...children);
    },
    replaceChildren(...children) {
      this.children = children;
    },
    querySelector(selector) {
      return this.query?.[selector] || null;
    },
    querySelectorAll(selector) {
      return this.queries?.[selector] || [];
    },
    addEventListener(type, listener) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(listener);
    },
    dispatchEvent(event) {
      for (const listener of listeners.get(event.type) || []) listener(event);
    },
  };
}
function option(value, textContent, selected = false, disabled = false) {
  return { value, textContent, selected, disabled };
}
const select = node('select');
select.options = [option('nova3d-q4', 'nova3d-q4', true), option('z-image-turbo-q4', 'z-image-turbo-q4')];
Object.defineProperty(select, 'selectedOptions', { get: () => select.options.filter((item) => item.selected) });
select.replaceChildren = function (...items) {
  this.options = items;
};
const toggle = node('button');
toggle.dataset.label = 'Models';
toggle.setAttribute = () => {};
const host = node('div');
host.hidden = true;
const button = node('button');
const picker = node('details');
picker.querySelector = (selector) =>
  ({ 'select[multiple]': select, '.comparison-picker-toggle': toggle, '.comparison-picker-options': host })[selector] ||
  null;
picker.parentElement = { querySelector: (selector) => (selector === '.actions button' ? button : null) };
const document = {
  documentElement: { dataset: { view: 'comparison' } },
  querySelectorAll: (selector) => (selector === '.comparison-picker' ? [picker] : []),
  createElement: (tag) => node(tag),
  createTextNode: (text) => ({ textContent: text }),
};
const context = browserContext({
  document,
  Event: class {
    constructor(type) {
      this.type = type;
    }
  },
  queueMicrotask,
});
const source = fs.readFileSync(
  path.join(__dirname, '../../../../../launchers/workbench/ui/speech/comparison_pickers.js'),
  'utf8',
);
context.evaluate(source, context);

(async () => {
  assert.equal(toggle.textContent, 'Models (1)');
  assert.equal(host.hidden, true);
  assert.equal(host.children.length, 2);
  assert.equal(host.children[0].children[0].checked, true);
  toggle.dispatchEvent({ type: 'click' });
  assert.equal(host.hidden, false);
  const second = host.children[1].children[0];
  second.checked = true;
  second.dispatchEvent({ type: 'change' });
  assert.equal(select.options[1].selected, true);
  await Promise.resolve();
  assert.equal(toggle.textContent, 'Models (2)');
  button.dispatchEvent({ type: 'click' });
  await Promise.resolve();
  assert.equal(select.selectedOptions.length, 2);
  console.log('PASS: collapsed comparison pickers sync toggle, selections and change events');
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
