import { el } from '../components.js';

function frame(container, src) {
  container.replaceChildren(el('iframe', { class: 'frame', src, title: src }));
}

export const langPractice = { render: (container) => frame(container, '/practice') };
export const speechTest = { render: (container) => frame(container, '/test/') };
export const ttsTest = { render: (container) => frame(container, '/test/#comparison') };
export const llamaUi = { render: (container) => frame(container, '/?ui=llama') };
