import { api } from '../api.js';
import {
  badge,
  card,
  commandList,
  el,
  failure,
  modelText,
  serviceTone,
  sortCell,
  table,
  timeAgo,
} from '../components.js';

export async function render(container, viewId) {
  try {
    const [services, runs, ui] = await Promise.all([api.services(), api.runs(), api.ui()]);
    const stage = ui.stages.find((item) => item.view === viewId);
    const image = services.find((service) => service.id === stage.service_id);
    const imageRuns = runs.filter((run) => run.views.includes(viewId));
    container.replaceChildren(
      card(
        modelText(stage.model, stage.framework),
        image
          ? table(
              ['Service', 'Port', 'State', 'PID'],
              [
                [
                  image.label,
                  sortCell(String(image.port), image.port),
                  badge(image.ready ? 'ready' : 'not ready', serviceTone(image)),
                  sortCell(image.pid ?? '-', image.pid ?? null),
                ],
              ],
            )
          : el('p', { class: 'muted', text: `${modelText(stage.model, stage.framework)} is not configured.` }),
        commandList(ui.commands.images),
      ),
      card(
        'Recent image evidence',
        imageRuns.length
          ? table(
              ['Run', 'Status', 'When'],
              imageRuns.map((run) => [
                sortCell(el('span', { class: 'mono', text: run.name }), run.name),
                run.status,
                sortCell(timeAgo(run.modified), run.modified),
              ]),
            )
          : el('p', { class: 'muted', text: 'No recent image run evidence was found.' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
