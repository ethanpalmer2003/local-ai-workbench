import { el } from '../components.js';

function frame(container, src) {
  container.replaceChildren(el('iframe', { class: 'frame', src, title: src }));
}

export const langPractice = { render: (container) => frame(container, '/gateway/practice/practice') };
export const speechTest = { render: (container) => frame(container, '/gateway/practice/test/') };
export const ttsTest = { render: (container) => frame(container, '/gateway/practice/test/#comparison') };
export const llamaUi = { render: (container) => frame(container, '/gateway/practice/?ui=llama') };
