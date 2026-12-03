import { api } from '../api.js';
import { badge, card, el, failure, serviceTone, stat, table, timeAgo } from '../components.js';

export async function render(container) {
  try {
    const status = await api.status();
    const services = status.services;
    const gpu = status.gpu;
    const runs = status.recent_runs;
    const up = services.filter((service) => service.ready).length;
    const installed = status.models.installed;
    const active = status.models.active;
    container.replaceChildren(
      el(
        'section',
        { class: 'grid' },
        stat('Services ready', `${up} / ${services.length}`, 'configured endpoints'),
        stat('Models installed', `${installed} / ${status.models.total}`, `${active} marked active`),
        stat(
          'GPU memory',
          gpu ? `${(gpu.used_mb / 1024).toFixed(1)} GiB` : 'unavailable',
          gpu?.available_mb === null || gpu?.available_mb === undefined
            ? 'no adapter total'
            : `${(gpu.available_mb / 1024).toFixed(1)} GiB available`,
        ),
        stat('Recent runs', `${runs.length}`, 'newest evidence folders'),
      ),
      card(
        'Services',
        table(
          ['Service', 'Role', 'Port', 'State', 'PID'],
          services.map((service) => [
            service.label,
            service.role,
            String(service.port),
            badge(service.ready ? 'ready' : service.listening ? 'listening' : 'down', serviceTone(service)),
            service.pid ? String(service.pid) : '-',
          ]),
        ),
      ),
      card(
        'Recent runs',
        runs.length
          ? table(
              ['Run', 'Status', 'Outcome', 'When'],
              runs.map((run) => [
                el('span', { class: 'mono', text: run.name }),
                badge(run.status, run.status === 'completed' ? 'success' : 'neutral'),
                run.outcome,
                timeAgo(run.modified),
              ]),
            )
          : el('p', { class: 'muted', text: 'No recent run evidence was found.' }),
      ),
      card(
        'Workbench',
        el(
          'p',
          { class: 'muted' },
          `Loopback dashboard on ${status.workbench.host}:${status.workbench.port}.`,
          el('br'),
          status.workbench.platform,
        ),
        gpu ? el('p', { class: 'muted', text: `Adapter ${gpu.adapter_id ?? 'unknown'}` }) : null,
      ),
    );
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
