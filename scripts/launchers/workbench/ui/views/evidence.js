import { api } from '../api.js';
import { card, commandList, el, failure, runTable } from '../components.js';
import * as logs from './logs.js';

export async function render(container) {
  try {
    const [runs, ui] = await Promise.all([api.runs(), api.ui()]);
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
      const kindRuns = await api.runs(kind);
      panel.replaceChildren(
        card(
          kind === 'images' ? 'Image evidence' : 'Video evidence',
          kindRuns.length ? runTable(kindRuns) : el('p', { class: 'muted', text: `No ${kind} evidence` }),
        ),
      );
    }

    container.replaceChildren(
      card('Evidence', el('div', { class: 'output-picker' }, el('span', { text: 'Type' }), select), panel),
      card(
        'Benchmark and test evidence',
        runs.length ? runTable(runs) : el('p', { class: 'muted', text: 'No run evidence' }),
      ),
      card('Runners', commandList(ui.commands.benchmarks)),
    );
    await show('images');
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
