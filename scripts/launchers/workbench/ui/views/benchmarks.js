import { api } from '../api.js';
import { badge, card, commandList, el, failure, table, timeAgo } from '../components.js';

export async function render(container) {
  try {
    const [runs, ui] = await Promise.all([api.runs(), api.ui()]);
    container.replaceChildren(
      card(
        'Benchmark and test evidence',
        runs.length
          ? table(
              ['Area', 'Run', 'Status', 'Outcome', 'When'],
              runs.map((run) => [
                run.area,
                el('span', { class: 'mono', text: run.name }),
                badge(run.status, run.status === 'completed' ? 'success' : 'neutral'),
                run.outcome,
                timeAgo(run.modified),
              ]),
            )
          : el('p', { class: 'muted', text: 'No run evidence was found.' }),
      ),
      card('Runners', commandList(ui.commands.benchmarks)),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
