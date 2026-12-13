import { api } from '../api.js';
import { card, el, failure } from '../components.js';

export async function render(container) {
  try {
    const services = await api.services();
    const practice = services.find((service) => service.id === 'practice');
    if (!practice?.ready) {
      container.replaceChildren(
        card(
          'Speech test page',
          el(
            'p',
            { class: 'muted' },
            'Speech practice is not running. Start it from the Services tab, then reopen this page.',
          ),
        ),
      );
      return;
    }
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
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
