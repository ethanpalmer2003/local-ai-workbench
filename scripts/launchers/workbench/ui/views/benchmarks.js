import { api } from '../api.js';
import { card, commandList, el, failure, runTable } from '../components.js';

export async function render(container) {
  try {
    const [runs, ui] = await Promise.all([api.runs(), api.ui()]);
    container.replaceChildren(
      card(
        'Benchmark and test evidence',
        runs.length ? runTable(runs) : el('p', { class: 'muted', text: 'No run evidence was found.' }),
      ),
      card('Runners', commandList(ui.commands.benchmarks)),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
