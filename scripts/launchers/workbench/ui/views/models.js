import { api } from '../api.js';
import { bytes, card, el, failure, flag, sortCell, table } from '../components.js';

const vram = (mb) => bytes(mb === null || mb === undefined ? null : mb * 1024 * 1024);

export async function render(container) {
  try {
    const models = await api.models();
    const status = el('span', { class: 'muted', text: `${models.length} catalog entries` });
    const search = el('input', { type: 'search', placeholder: 'Filter models, categories, filenames or notes' });
    const results = el('div');
    /** @type {{ column: number | null, direction: 'asc' | 'desc' }} */
    const sort = { column: null, direction: 'asc' };
    const draw = () => {
      const query = search.value.trim().toLowerCase();
      const rows = models
        .filter((model) =>
          [model.id, model.category, model.filename, model.notes].join(' ').toLowerCase().includes(query),
        )
        .map((model) => [
          sortCell(el('span', { class: 'mono', text: model.id }), model.id),
          model.category,
          sortCell(flag(model.installed), model.installed),
          sortCell(bytes(model.size_bytes), model.size_bytes),
          sortCell(vram(model.estimated_vram_mb), model.estimated_vram_mb),
          sortCell(vram(model.real_vram_mb), model.real_vram_mb),
          model.filename || '-',
          model.notes || '-',
        ]);
      results.replaceChildren(
        rows.length
          ? table(
              ['id', 'category', 'installed', 'size_bytes', 'estimated_vram_mb', 'real_vram_mb', 'filename', 'notes'],
              rows,
              { sort },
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
