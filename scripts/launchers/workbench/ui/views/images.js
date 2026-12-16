import { api } from '../api.js';
import { card, commandServiceTable, el, failure, modelText, runTable } from '../components.js';

export async function render(container, viewId) {
  try {
    const [services, runs, ui] = await Promise.all([api.services(), api.runs(), api.ui()]);
    const stage = ui.stages.find((item) => item.view === viewId);
    const imageRuns = runs.filter((run) => run.views.includes(viewId));
    container.replaceChildren(
      card(
        modelText(stage.model, stage.framework),
        ui.commands.images.length
          ? commandServiceTable(ui.commands.images, services)
          : el('p', { class: 'muted', text: `${modelText(stage.model, stage.framework)} is not configured.` }),
      ),
      card(
        'Recent image evidence',
        imageRuns.length
          ? runTable(imageRuns)
          : el('p', { class: 'muted', text: 'No recent image run evidence was found.' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
