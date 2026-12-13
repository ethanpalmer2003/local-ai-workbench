import { card, el } from '../components.js';

export async function render(container) {
  let reachable = false;
  try {
    reachable = (await fetch('/gateway/practice/asr/status', { cache: 'no-store' })).ok;
  } catch {
    reachable = false;
  }
  if (!reachable) {
    container.replaceChildren(
      card(
        'Speech test page',
        el(
          'p',
          { class: 'muted' },
          'Speech practice is not running.',
        ),
      ),
    );
    return;
  }
  container.replaceChildren(
    card(
      'Speech test page',
      el('p', {}, el('a', { href: '/gateway/practice/test/', target: '_blank', rel: 'noopener', text: 'Open the speech test page in a new tab' })),
    ),
    el('iframe', { class: 'frame', src: '/gateway/practice/test/', title: 'Speech test page' }),
  );
}
