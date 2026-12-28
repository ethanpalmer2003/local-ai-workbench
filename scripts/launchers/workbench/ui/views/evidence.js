import { api } from '../api.js';
import { card, commandList, el, failure, runTable } from '../components.js';
import * as logs from './logs.js';

export async function render(container) {
  try {
    const ui = await api.ui();
    const groups = Array.isArray(ui.evidence_filters) ? ui.evidence_filters : [];
    const selected = new Map(
      groups.map((group) => [group.id, new Set(Array.isArray(group.defaults) ? group.defaults : [])]),
    );
    const runsPanel = el('div', {});
    const logsPanel = el('div', {});
    let seq = 0;

    const controls = groups.map((group) => {
      const options = (group.options || []).map((option) => {
        const button = el('button', {
          type: 'button',
          class: 'filter-toggle',
          text: option.label,
          'aria-pressed': String(selected.get(group.id).has(option.id)),
        });
        button.addEventListener('click', () => {
          const active = selected.get(group.id);
          if (active.has(option.id)) active.delete(option.id);
          else active.add(option.id);
          button.setAttribute('aria-pressed', String(active.has(option.id)));
          void show().catch((error) => runsPanel.replaceChildren(failure(error)));
        });
        return button;
      });
      return el('div', { class: 'filter-group' }, el('span', { class: 'muted', text: group.label }), ...options);
    });

    async function show() {
      const mine = ++seq;
      let showLogs = false;
      let noRuns = false;
      const params = {};
      for (const group of groups) {
        const active = selected.get(group.id);
        const values = [];
        for (const option of group.options || []) {
          if (!active.has(option.id)) continue;
          if (option.source === 'logs') {
            showLogs = true;
            continue;
          }
          values.push(option.id);
        }
        if (!values.length) {
          if (group.empty === 'none') noRuns = true;
          continue;
        }
        params[group.id] = values;
      }
      logsPanel.replaceChildren();
      if (noRuns) {
        runsPanel.replaceChildren(showLogs ? el('span') : el('p', { class: 'muted', text: 'No run evidence' }));
      } else {
        const rows = await api.runs(params);
        if (mine !== seq) return;
        runsPanel.replaceChildren(rows.length ? runTable(rows) : el('p', { class: 'muted', text: 'No run evidence' }));
      }
      if (showLogs) {
        const holder = el('div', {});
        await logs.render(holder);
        if (mine !== seq) return;
        logsPanel.replaceChildren(...holder.childNodes);
      }
    }

    container.replaceChildren(
      card('Evidence', el('div', { class: 'filter-bar' }, ...controls), runsPanel, logsPanel),
      card('Runners', commandList(ui.commands.benchmarks)),
    );
    await show();
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
