import { api } from '../api.js';
import { badge, bytes, card, el, failure, sortCell, table } from '../components.js';

export async function render(container) {
  try {
    const models = await api.models();
    const status = el('span', { class: 'muted', text: `${models.length} catalog entries` });
    const search = el('input', { type: 'search', placeholder: 'Filter models, groups or categories' });
    const results = el('div');
    /** @type {{ column: number | null, direction: 'asc' | 'desc' }} */
    const sort = { column: null, direction: 'asc' };
    const draw = () => {
      const query = search.value.trim().toLowerCase();
      const rows = models
        .filter((model) => [model.id, model.group, model.category].join(' ').toLowerCase().includes(query))
        .map((model) => [
          sortCell(el('span', { class: 'mono', text: model.id }), model.id),
          model.category,
          model.group,
          badge(model.installed ? 'installed' : 'not installed', model.installed ? 'success' : 'neutral'),
          sortCell(bytes(model.size_bytes), model.size_bytes),
        ]);
      results.replaceChildren(
        rows.length
          ? table(['Model', 'Category', 'Group', 'Installed', 'Size'], rows, { sort })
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
