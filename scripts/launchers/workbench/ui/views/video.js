import { api } from '../api.js';
import { card, el, failure, table, timeAgo } from '../components.js';

export async function render(container) {
  try {
    const runs = await api.runs();
    const videoRuns = runs.filter(
      (run) => /comfyui|sdcpp/i.test(`${run.area} ${run.name}`) && /video|ltx/i.test(`${run.area} ${run.name}`),
    );
    container.replaceChildren(
      card(
        'ComfyUI',
        el('p', {
          class: 'muted',
          text: 'LTX 2.5 video generation starts through the ComfyUI launcher; sd.cpp video runs through its launcher.',
        }),
        el(
          'div',
          { class: 'grid' },
          ...['bat/browser/comfyui/launch_comfyui.bat', 'bat/browser/launch_sdcpp.bat'].map((command) =>
            el('code', { class: 'command', text: command }),
          ),
        ),
      ),
      card(
        'Recent video evidence',
        videoRuns.length
          ? table(
              ['Run', 'Status', 'When'],
              videoRuns.map((run) => [el('span', { class: 'mono', text: run.name }), run.status, timeAgo(run.modified)]),
            )
          : el('p', { class: 'muted', text: 'No recent video run evidence was found.' }),
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
