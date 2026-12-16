import { api } from '../api.js';
import { card, commandServiceTable, el, failure, modelText, runTable } from '../components.js';

export async function render(container, viewId) {
  try {
    const [services, runs, ui] = await Promise.all([api.services(), api.runs(), api.ui()]);
    const stage = ui.stages.find((item) => item.view === viewId);
    const videoRuns = runs.filter((run) => run.views.includes(viewId));
    container.replaceChildren(
      card(
        modelText(stage.model, stage.framework),
        ui.commands.video.length
          ? commandServiceTable(ui.commands.video, services)
          : el('p', { class: 'muted', text: `${modelText(stage.model, stage.framework)} is not configured.` }),
      ),
      card(
        'Recent video evidence',
        videoRuns.length
          ? runTable(videoRuns)
          : el('p', { class: 'muted', text: 'No recent video run evidence was found.' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
