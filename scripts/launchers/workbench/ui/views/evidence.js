import { api } from '../api.js';
import { card, el, failure, runTable } from '../components.js';
import * as logs from './logs.js';

export async function render(container) {
  try {
    const panel = el('div', {});
    const select = el('select', {
      class: 'evidence-kind',
      onchange: () => show(select.value).catch((error) => panel.replaceChildren(failure(error))),
    });
    select.replaceChildren(
      el('option', { value: 'images', text: 'Images' }),
      el('option', { value: 'videogen', text: 'Videos' }),
      el('option', { value: 'logs', text: 'Logs' }),
    );

    async function show(kind) {
      if (kind === 'logs') {
        await logs.render(panel);
        return;
      }
      const runs = await api.runs(kind);
      panel.replaceChildren(
        card(
          kind === 'images' ? 'Image evidence' : 'Video evidence',
          runs.length
            ? runTable(runs)
            : el('p', { class: 'muted', text: `No recent ${kind} evidence was found.` }),
        ),
      );
    }

    container.replaceChildren(
      card(
        'Evidence',
        el('div', { class: 'output-picker' }, el('span', { text: 'Type' }), select),
        panel,
      ),
    );
    await show('images');
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
