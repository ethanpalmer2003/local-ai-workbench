import { api } from '../api.js';
import { badge, bytes, card, el, failure } from '../components.js';

export async function render(container) {
  try {
    const models = await api.models();
    const status = el('span', { class: 'muted', text: `${models.length} catalog entries` });
    const search = el('input', { type: 'search', placeholder: 'Filter models, groups or roles' });
    const results = el('div');
    const draw = () => {
      const query = search.value.trim().toLowerCase();
      const rows = models
        .filter((model) =>
          [model.id, model.group, model.category, ...model.roles].join(' ').toLowerCase().includes(query),
        )
        .map((model) => [
          el('span', { class: 'mono', text: model.id }),
          model.category,
          model.group,
          model.roles.length ? model.roles.join(', ') : '-',
          badge(model.installed ? 'installed' : 'missing', model.installed ? 'success' : 'neutral'),
          model.in_use ? badge('active', 'info') : badge('inactive'),
          bytes(model.size_bytes),
        ]);
      results.replaceChildren(
        rows.length
          ? el(
              'div',
              { class: 'table-wrap' },
              el(
                'table',
                {},
                el(
                  'thead',
                  {},
                  el(
                    'tr',
                    {},
                    ...['Model', 'Category', 'Framework', 'Roles', 'Install', 'Catalog', 'Size'].map((label) =>
                      el('th', { text: label }),
                    ),
                  ),
                ),
                el(
                  'tbody',
                  {},
                  ...rows.map((row) => el('tr', {}, ...row.map((cell) => el('td', {}, cell)))),
                ),
              ),
            )
          : el('p', { class: 'muted', text: 'No model matches that filter.' }),
      );
    };
    search.addEventListener('input', draw);
    container.replaceChildren(card('Catalog models', el('div', { class: 'toolbar' }, search, status), results));
    draw();
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
