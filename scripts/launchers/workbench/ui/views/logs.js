import { api } from '../api.js';
import { card, el, failure } from '../components.js';

export async function render(container) {
  try {
    const logs = await api.logs();
    const output = el('pre', { class: 'log-output', text: 'Select a log file.' });
    const list = el('div', { class: 'log-list' });
    const open = async (path) => {
      output.textContent = 'Loading...';
      try {
        const tail = await api.logTail(path);
        output.textContent = tail.text || '(empty file)';
      } catch (error) {
        output.textContent = error instanceof Error ? error.message : String(error);
      }
    };
    for (const log of logs) {
      list.append(el('button', { type: 'button', text: log.path, onclick: () => open(log.path) }));
    }
    container.replaceChildren(
      card(
        'Logs',
        el('p', { class: 'muted', text: 'Bounded tails from the configured log and generated roots.' }),
        logs.length ? el('div', { class: 'split' }, list, output) : el('p', { class: 'muted', text: 'No logs found.' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
