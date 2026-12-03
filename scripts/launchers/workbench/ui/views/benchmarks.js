import { api } from '../api.js';
import { badge, card, el, failure, table, timeAgo } from '../components.js';

export async function render(container) {
  try {
    const runs = await api.runs();
    container.replaceChildren(
      card(
        'Benchmark and test evidence',
        el(
          'p',
          { class: 'muted' },
          'Newest run folders under the configured evidence roots. Reports stay in their run artifacts.',
        ),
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
      card(
        'Runners',
        el('p', { class: 'muted', text: 'Run benchmarks from their existing batches and modules.' }),
        el(
          'div',
          { class: 'grid' },
          ...['bat/benchmarks/benchmark_framework_compare.bat', 'bat/benchmarks/benchmark_coding_agents.bat'].map(
            (command) => el('code', { class: 'command', text: command }),
          ),
        ),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
