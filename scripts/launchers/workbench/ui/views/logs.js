import { api } from '../api.js';
import { card, el, failure, sortCell, table, timeAgo } from '../components.js';

export async function render(container) {
  try {
    const logs = await api.logs();
    const output = el('pre', { class: 'log-output', text: 'Select a log file.' });
    const open = async (path) => {
      output.textContent = 'Loading...';
      try {
        const tail = await api.logTail(path);
        output.textContent = tail.text || '(empty file)';
      } catch (error) {
        output.textContent = error instanceof Error ? error.message : String(error);
      }
    };
    const rows = logs.map((log) => [
      sortCell(
        el('button', {
          type: 'button',
          class: 'link-button',
          text: log.path,
          onclick: () => void open(log.path),
        }),
        log.path,
      ),
      sortCell(timeAgo(log.modified), log.modified),
    ]);
    container.replaceChildren(
      card(
        'Logs',
        logs.length
          ? el(
              'div',
              { class: 'logs-view' },
              table(['path', 'modified'], rows, { defaultOrder: 'newest modified first' }),
              output,
            )
          : el('p', { class: 'muted', text: 'No logs found.' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
