import { card, el } from '../components.js';

function frame(container, src) {
  const loading = el('span', { class: 'frame-loading', text: 'Loading...' });
  const view = el('iframe', { class: 'frame', src, title: src });
  view.addEventListener('load', () => loading.remove());
  container.replaceChildren(el('div', { class: 'frame-wrap' }, loading, view));
}

export const langPractice = { render: (container) => frame(container, '/practice?embed=workbench') };
export const speechTest = { render: (container) => frame(container, '/test/?embed=workbench') };
export const ttsTest = { render: (container) => frame(container, '/test/?embed=workbench#comparison') };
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
