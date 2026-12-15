import { api } from '../api.js';
import { card, commandList, el, failure, modelText, sortCell, table, timeAgo } from '../components.js';

export async function render(container, viewId) {
  try {
    const [runs, ui] = await Promise.all([api.runs(), api.ui()]);
    const stage = ui.stages.find((item) => item.view === viewId);
    const videoRuns = runs.filter((run) => run.views.includes(viewId));
    container.replaceChildren(
      card(modelText(stage.model, stage.framework), commandList(ui.commands.video)),
      card(
        'Recent video evidence',
        videoRuns.length
          ? table(
              ['Run', 'Status', 'When'],
              videoRuns.map((run) => [
                sortCell(el('span', { class: 'mono', text: run.name }), run.name),
                run.status,
                sortCell(timeAgo(run.modified), run.modified),
              ]),
            )
          : el('p', { class: 'muted', text: 'No recent video run evidence was found.' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
