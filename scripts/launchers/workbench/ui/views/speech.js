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
      el('p', {}, el('a', { href: '/gateway/practice/test/', target: '_blank', rel: 'noopener', text: 'Open the speech test page in a new tab' })),
    ),
    el('iframe', { class: 'frame', src: '/gateway/practice/test/', title: 'Speech test page' }),
  );
}
