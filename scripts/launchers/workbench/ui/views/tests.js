import { card, el } from '../components.js';

async function frame(container, src) {
  let reachable = false;
  try {
    reachable = (await fetch('/gateway/practice/asr/status', { cache: 'no-store' })).ok;
  } catch {
    reachable = false;
  }
  if (!reachable) {
    container.replaceChildren(
      card('Speech practice', el('p', { class: 'muted' }, 'Speech practice is not running.')),
    );
    return;
  }
  container.replaceChildren(el('iframe', { class: 'frame', src, title: src }));
}

export const speechTest = { render: (container) => frame(container, '/gateway/practice/test/') };
export const ttsTest = { render: (container) => frame(container, '/gateway/practice/test/#comparison') };
export const llamaUi = { render: (container) => frame(container, '/gateway/practice/?ui=llama') };
