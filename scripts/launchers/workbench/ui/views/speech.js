import { card, el } from '../components.js';

export function render(container) {
  container.replaceChildren(
    card(
      'Speech test page',
      el(
        'p',
        { class: 'muted' },
        'The existing /test/ page remains the owner of speech controls and measurements. Open it directly if the embedded view is cramped.',
      ),
      el('p', {}, el('a', { href: '/test/', target: '_blank', rel: 'noopener', text: 'Open /test/ in a new tab' })),
    ),
    el('iframe', { class: 'frame', src: '/test/', title: 'Speech test page' }),
  );
}
