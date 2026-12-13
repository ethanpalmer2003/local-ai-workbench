import { card, el } from '../components.js';

function frame(container, src) {
  container.replaceChildren(el('iframe', { class: 'frame', src, title: src }));
}

export const langPractice = { render: (container) => frame(container, '/practice') };
export const speechTest = { render: (container) => frame(container, '/test/') };
export const ttsTest = { render: (container) => frame(container, '/test/#comparison') };
export const llamaUi = {
  render: (container) =>
    container.replaceChildren(
      card(
        'Llama UI',
        el(
          'p',
          {},
          el('a', { href: '/?ui=llama', target: '_blank', rel: 'noopener', text: 'Open Llama UI in a new tab' }),
        ),
      ),
    ),
};
