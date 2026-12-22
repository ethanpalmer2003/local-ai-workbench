import { api } from '../api.js';
import { card, commandServiceTable, el, failure, modelText, runTable } from '../components.js';

export async function render(container, viewId) {
  try {
    const [services, imageRuns, ui, outputs] = await Promise.all([
      api.services(),
      api.runs(viewId),
      api.ui(),
      api.outputImages(''),
    ]);
    const stage = ui.stages.find((item) => item.view === viewId);
    const grid = el('div', { class: 'output-grid' });
    const detail = el(
      'div',
      { class: 'output-detail' },
      el('p', { class: 'muted', text: 'Click an image to see its exact generation settings.' }),
    );
    let detailUrl = null;

    async function showDetails(item) {
      detail.replaceChildren(el('p', { class: 'muted', text: `Loading ${item.name}...` }));
      const info = await api.outputImageInfo(item.path);
      const url = await api.outputImageUrl(item.path);
      if (detailUrl) URL.revokeObjectURL(detailUrl);
      detailUrl = url;
      detail.replaceChildren(
        el('img', { class: 'output-large', src: url, alt: item.name }),
        el(
          'div',
          { class: 'output-meta' },
          el('h3', { text: item.name }),
          el('p', { class: 'muted', text: `${info.path} | ${info.width || '-'}x${info.height || '-'}` }),
          el('pre', { class: 'log-output output-settings', text: info.metadata || 'No generation metadata stored in this file.' }),
        ),
      );
    }

    function thumb(item) {
      const img = el('img', { class: 'output-thumb-img', alt: item.name, loading: 'lazy' });
      api
        .outputImageUrl(item.path)
        .then((url) => {
          img.src = url;
        })
        .catch(() => {});
      return el(
        'button',
        {
          type: 'button',
          class: 'output-thumb',
          title: item.name,
          onclick: () => showDetails(item).catch((error) => detail.replaceChildren(failure(error))),
        },
        img,
        el('span', { class: 'output-name', text: item.name }),
      );
    }

    const folderSelect = el('select', {
      class: 'output-folder',
      onchange: () => loadFolder(folderSelect.value).catch((error) => detail.replaceChildren(failure(error))),
    });

    function fillFolders(folders, current) {
      folderSelect.replaceChildren(
        el('option', { value: '', text: 'images' }),
        ...folders.map((folder) => el('option', { value: folder, text: folder })),
      );
      folderSelect.value = current;
    }

    function fillGrid(images) {
      grid.replaceChildren(
        ...(images.length ? images.map(thumb) : [el('p', { class: 'muted', text: 'No images in this folder.' })]),
      );
    }

    async function loadFolder(folder) {
      const data = await api.outputImages(folder);
      fillFolders(data.folders, data.folder);
      fillGrid(data.images);
    }

    fillFolders(outputs.folders, outputs.folder);
    fillGrid(outputs.images);
    container.replaceChildren(
      card(
        modelText(stage.model, stage.framework),
        ui.commands.images.length
          ? commandServiceTable(ui.commands.images, services)
          : el('p', { class: 'muted', text: `${modelText(stage.model, stage.framework)} is not configured.` }),
      ),
      card(
        'Output images',
        el('label', { class: 'output-picker', text: 'Folder ' }, folderSelect),
        grid,
        detail,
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
