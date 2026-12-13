import { api } from '../api.js';
import { badge, card, el, failure, serviceTone, table, timeAgo } from '../components.js';

export async function render(container) {
  try {
    const [services, runs] = await Promise.all([api.services(), api.runs()]);
    const image = services.find((service) => service.id === 'sdcpp');
    const videoRun = (run) => /video|ltx/i.test(`${run.area} ${run.name}`);
    const imageRuns = runs.filter((run) => /sdcpp|comfyui/i.test(`${run.area} ${run.name}`) && !videoRun(run));
    container.replaceChildren(
      card(
        'sd.cpp',
        image
          ? table(
              ['Service', 'Port', 'State', 'PID'],
              [[image.label, String(image.port), badge(image.ready ? 'ready' : 'down', serviceTone(image)), image.pid ?? '-']],
            )
          : el('p', { class: 'muted', text: 'sd.cpp is not configured.' }),
        el('p', { class: 'muted', text: 'Image generation still starts through the sd.cpp and ComfyUI launchers.' }),
        el('div', { class: 'grid' }, ...['bat/browser/launch_sdcpp.bat', 'bat/browser/comfyui/launch_comfyui.bat'].map((command) => el('code', { class: 'command', text: command }))),
      ),
      card(
        'Recent image evidence',
        imageRuns.length
          ? table(
              ['Run', 'Status', 'When'],
              imageRuns.map((run) => [el('span', { class: 'mono', text: run.name }), run.status, timeAgo(run.modified)]),
            )
          : el('p', { class: 'muted', text: 'No recent image run evidence was found.' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
