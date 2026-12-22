import { api } from '../api.js';
import { card, commandServiceTable, el, failure, modelText, runTable } from '../components.js';

function parseSettings(text, models = [], pathHint = '') {
  const parsed = {
    prompt: '',
    negative: '',
    steps: '',
    cfg: '',
    seed: '',
    sampler: '',
    width: '',
    height: '',
    clip: '',
    model: '',
    loras: [],
  };
  if (!text) return parsed;
  const lines = text.split('\n');
  const negativeIndex = lines.findIndex((line) => line.startsWith('Negative prompt:'));
  const settingsIndex = lines.findIndex((line) => line.includes('Steps:') && line.includes('Sampler:'));
  const scriptIndex = lines.findIndex((line) => line.startsWith('{') || line.startsWith('import '));
  const promptEnd =
    negativeIndex >= 0 ? negativeIndex : settingsIndex >= 0 ? settingsIndex : scriptIndex >= 0 ? scriptIndex : lines.length;
  parsed.prompt = lines.slice(0, promptEnd).join('\n').trim();
  if (negativeIndex >= 0) {
    const end = settingsIndex > negativeIndex ? settingsIndex : lines.length;
    parsed.negative = lines
      .slice(negativeIndex, end)
      .join(' ')
      .replace(/^Negative prompt:\s*/, '')
      .trim();
  }
  const settings = settingsIndex >= 0 ? lines[settingsIndex] : '';
  const pick = (pattern, source) => {
    const match = source.match(pattern);
    return match ? match[1].trim() : '';
  };
  // float32 weights print as 0.800000011920929; round that display noise away.
  const roundWeight = (raw) => String(Number(Number.parseFloat(raw).toFixed(3)));
  parsed.cfg =
    pick(/CFG scale:\s*([0-9.]+)/, settings) ||
    pick(/cfg_scale\s*=\s*([0-9.]+)/, text) ||
    pick(/\bcfg\s+([0-9]*\.?[0-9]+)/i, text);
  parsed.seed = pick(/Seed:\s*(\d+)/, settings) || pick(/\bseed\s*:?\s*=\s*(\d+)/i, text) || pick(/\bseed\s+(\d+)/i, text);
  parsed.steps =
    pick(/Steps:\s*(\d+)/, settings) || pick(/^\s*steps\s*=\s*(\d+)/m, text) || pick(/\bsteps\s+(\d+)/i, text);
  const size = settings.match(/Size:\s*(\d+)x(\d+)/) || text.match(/(\d+)x(\d+)/);
  if (size) {
    parsed.width = size[1];
    parsed.height = size[2];
  }
  const sampler = pick(/Sampler:\s*([^,]+)/, settings) || pick(/Settings:\s*([A-Za-z0-9_+]+)/, text);
  parsed.sampler = sampler ? sampler.toLowerCase().replace(/\s+/g, '_') : '';
  parsed.clip = pick(/Clip skip:\s*(\d+)/, settings) || pick(/clip_skip\s*=\s*(\d+)/, text);
  const modelName = (pick(/Model:\s*([^,]+)/, settings) || pick(/Model:\s*([^\n,]+)/, text) || pathHint).toLowerCase();
  const byToken = (token) => models.find((model) => model.toLowerCase().includes(token)) || '';
  if (modelName.includes('flux')) parsed.model = byToken('flux');
  else if (modelName.includes('qwen')) parsed.model = byToken('qwen');
  else if (modelName.includes('nova')) parsed.model = byToken('nova');
  const foundLoras = new Map();
  for (const match of text.matchAll(/<lora:([^:>\s]+)(?::([0-9]*\.?[0-9]+))?>/g)) {
    const key = match[1].toLowerCase();
    if (!foundLoras.has(key)) {
      foundLoras.set(key, { name: match[1], weight: match[2] ? roundWeight(match[2]) : '' });
    }
  }
  parsed.loras = [...foundLoras.values()];
  parsed.prompt = parsed.prompt.replace(
    /<lora:([^:>\s]+):([0-9]*\.?[0-9]+)>/g,
    (_whole, name, weight) => `<lora:${name}:${roundWeight(weight)}>`,
  );
  return parsed;
}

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

    const fileInput = el('input', {
      type: 'file',
      accept: 'image/*',
      class: 'hidden-file',
      onchange: () => {
        const file = fileInput.files && fileInput.files[0];
        if (file) showExternalFile(file).catch((error) => detail.replaceChildren(failure(error)));
      },
    });
    const folderInput = el('input', {
      type: 'file',
      accept: 'image/*',
      class: 'hidden-file',
      webkitdirectory: '',
      directory: '',
      onchange: () => {
        if (folderInput.files && folderInput.files.length) showExternalFolder(folderInput.files);
      },
    });
    const hideNoMeta = el('input', {
      type: 'checkbox',
      class: 'hide-no-metadata',
      onchange: () => applyHideToggle(),
    });
    hideNoMeta.checked = true;
    let listedImages = [];
    let listedFolders = [];
    let listedMetaFolders = [];
    const loraRows = el('div', { class: 'lora-rows' });
    const promptBox = el('textarea', { rows: 4, placeholder: 'Prompt' });
    const negativeBox = el('textarea', { rows: 2, placeholder: 'Negative prompt (empty means none)' });
    const samplerValues = ui.image_samplers && ui.image_samplers.length ? ui.image_samplers : ['euler_a'];
    const samplerInput = el(
      'select',
      { class: 'sampler-select' },
      ...samplerValues.map((name) => el('option', { value: name, text: name })),
    );
    const stepsInput = el('input', { type: 'number', min: 1, placeholder: '20' });
    const cfgInput = el('input', { type: 'number', step: '0.1', min: 0, placeholder: '4.5' });
    const seedInput = el('input', { type: 'text', placeholder: 'random via proxy default when blank' });
    const clipInput = el('input', { type: 'number', min: 1, placeholder: '2' });
    const widthInput = el('input', { type: 'number', min: 64, step: 64, placeholder: '832' });
    const heightInput = el('input', { type: 'number', min: 64, step: 64, placeholder: '1216' });
    const imageModels = ui.image_models && ui.image_models.length ? ui.image_models : [stage.model];
    const modelSelect = el(
      'select',
      {},
      ...imageModels.map((model) => el('option', { value: model, text: model })),
    );
    modelSelect.value = imageModels.includes(stage.model) ? stage.model : imageModels[0];
    const genStatus = el('p', { class: 'muted', text: 'Nothing loaded yet. Click an image above.' });

    function field(label, control, wide = false) {
      return el('label', { class: `gen-field${wide ? ' wide' : ''}` }, el('span', { text: label }), control);
    }

    function addLoraRow(file = '', weight = '0.8') {
      const files = ui.image_loras && ui.image_loras.length ? ui.image_loras : [];
      const wanted = file
        ? files.find((name) => name === file || name.replace(/\.safetensors$/i, '') === file) || file
        : '';
      const options = [...files];
      if (wanted && !options.includes(wanted)) options.unshift(wanted);
      const select = el(
        'select',
        { class: 'lora-file' },
        ...options.map((name) => el('option', { value: name, text: name })),
      );
      if (wanted) select.value = wanted;
      const weightInput = el('input', { type: 'number', step: '0.1', min: 0, class: 'lora-weight', placeholder: '0.8' });
      weightInput.value = weight;
      const row = el(
        'div',
        { class: 'lora-row' },
        select,
        weightInput,
        el('button', { type: 'button', title: 'Remove LoRA', onclick: () => row.remove() }, 'Remove'),
      );
      loraRows.append(row);
      return row;
    }

    function fillForm(parsed) {
      promptBox.value = parsed.prompt;
      negativeBox.value = parsed.negative;
      if (parsed.sampler && ![...samplerInput.options].some((option) => option.value === parsed.sampler)) {
        samplerInput.append(el('option', { value: parsed.sampler, text: parsed.sampler }));
      }
      if (parsed.sampler) samplerInput.value = parsed.sampler;
      if (parsed.model) modelSelect.value = parsed.model;
      const defaults = (ui.image_defaults || {})[modelSelect.value] || {};
      stepsInput.value = parsed.steps || (defaults.steps ? String(defaults.steps) : '');
      cfgInput.value = parsed.cfg || (defaults.cfg ? String(defaults.cfg) : '');
      seedInput.value = parsed.seed;
      clipInput.value = parsed.clip;
      widthInput.value = parsed.width;
      heightInput.value = parsed.height;
      loraRows.replaceChildren();
      for (const lora of parsed.loras || []) addLoraRow(lora.name, lora.weight || '1.0');
      genStatus.textContent = 'Loaded from the clicked image. Edit anything, then press Generate.';
    }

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
      fillForm(parseSettings(info.metadata || '', imageModels, info.path));
    }

    async function showExternalFile(file) {
      const url = URL.createObjectURL(file);
      if (detailUrl) URL.revokeObjectURL(detailUrl);
      detailUrl = url;
      const settings = el('pre', { class: 'log-output output-settings', text: 'Reading metadata...' });
      detail.replaceChildren(
        el('img', { class: 'output-large', src: url, alt: file.name }),
        el('div', { class: 'output-meta' }, el('h3', { text: file.name }), settings),
      );
      const info = await api.imageFileInfo(file);
      settings.textContent = info.metadata || 'No generation metadata stored in this file.';
      fillForm(parseSettings(info.metadata || '', imageModels, file.name));
      genStatus.textContent = info.metadata
        ? 'Loaded external file. Edit anything, then press Generate.'
        : 'Loaded external file. It carries no generation metadata; type the settings yourself.';
    }

    async function generate() {
      genStatus.textContent = 'Generating through the image proxy. This can take up to about 30 seconds.';
      // The proxy server applies only structured loras, never inline prompt tags (sd-cli alone parses tags).
      const byFile = new Map();
      const putLora = (file, weight) => {
        if (file && Number.isFinite(weight)) {
          byFile.set(file.replace(/\.safetensors$/i, '').toLowerCase(), { file, weight });
        }
      };
      for (const match of promptBox.value.matchAll(/<lora:([^:>\s]+)(?::([0-9]*\.?[0-9]+))?>/gi)) {
        const installed = (ui.image_loras || []).find(
          (name) => name === match[1] || name.replace(/\.safetensors$/i, '') === match[1],
        );
        putLora(installed || match[1], match[2] ? Number(Number.parseFloat(match[2]).toFixed(3)) : 1);
      }
      for (const row of loraRows.children) {
        putLora(row.querySelector('.lora-file')?.value || '', Number(row.querySelector('.lora-weight')?.value));
      }
      const promptText = promptBox.value
        .replace(/<lora:[^>]+>/gi, '')
        .replace(/\s+,/g, ',')
        .replace(/,\s*,/g, ',')
        .trim();
      const payload = { model: modelSelect.value, prompt: promptText, negative_prompt: negativeBox.value };
      if (byFile.size) payload.loras = [...byFile.values()];
      const putNumber = (key, control) => {
        if (control.value.trim()) payload[key] = Number(control.value);
      };
      putNumber('steps', stepsInput);
      putNumber('cfg_scale', cfgInput);
      putNumber('seed', seedInput);
      putNumber('clip_skip', clipInput);
      putNumber('width', widthInput);
      putNumber('height', heightInput);
      if (samplerInput.value.trim()) payload.sampler_name = samplerInput.value.trim();
      const result = await api.generateImage(payload);
      const encoded = result && result.data && result.data[0] ? result.data[0].b64_json : '';
      if (!encoded) throw new Error('The proxy returned no image data.');
      if (detailUrl) URL.revokeObjectURL(detailUrl);
      detailUrl = null;
      detail.replaceChildren(
        el('img', { class: 'output-large', src: `data:image/png;base64,${encoded}`, alt: 'Generated image' }),
        el('p', { class: 'muted', text: result.saved_path ? `Saved to ${result.saved_path}.` : 'Generated.' }),
      );
      genStatus.textContent = 'Done. The folder grid below was refreshed.';
      await loadFolder(result.saved_path ? result.saved_path.split('/').slice(0, -1).join('/') : folderSelect.value);
    }

    function makeThumb(name, urlPromise, onPick) {
      const img = el('img', { class: 'output-thumb-img', alt: name, loading: 'lazy' });
      urlPromise
        .then((url) => {
          img.src = url;
        })
        .catch(() => {});
      return el(
        'button',
        { type: 'button', class: 'output-thumb', title: name, onclick: onPick },
        img,
        el('span', { class: 'output-name', text: name }),
      );
    }

    function thumb(item) {
      return makeThumb(item.name, api.outputImageUrl(item.path), () =>
        showDetails(item).catch((error) => detail.replaceChildren(failure(error))),
      );
    }

    function externalThumb(file) {
      return makeThumb(file.name, Promise.resolve(URL.createObjectURL(file)), () =>
        showExternalFile(file).catch((error) => detail.replaceChildren(failure(error))),
      );
    }

    function showExternalFolder(files) {
      const images = [...files]
        .filter((file) => file.type.startsWith('image/') || /\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(file.name))
        .sort((a, b) => (a.webkitRelativePath || a.name).localeCompare(b.webkitRelativePath || b.name, undefined, { numeric: true }));
      const first = images[0];
      const folderName = first ? (first.webkitRelativePath || first.name).split('/')[0] : 'folder';
      grid.replaceChildren(
        ...(images.length ? images.map(externalThumb) : [el('p', { class: 'muted', text: 'No images in the selected folder.' })]),
      );
      detail.replaceChildren(
        el('p', { class: 'muted', text: `Loaded folder ${folderName} with ${images.length} images. Click one to load its settings.` }),
      );
      genStatus.textContent = `External folder ${folderName}: ${images.length} images.`;
    }

    const folderSelect = el('select', {
      class: 'output-folder',
      onchange: () => loadFolder(folderSelect.value).catch((error) => detail.replaceChildren(failure(error))),
    });

    function fillFolders(folders, current, foldersWithMetadata = []) {
      listedFolders = folders;
      listedMetaFolders = foldersWithMetadata;
      const visible = hideNoMeta.checked ? foldersWithMetadata : folders;
      folderSelect.replaceChildren(
        el('option', { value: '', text: 'all images' }),
        ...visible.map((folder) => el('option', { value: folder, text: folder })),
      );
      folderSelect.value = current;
    }

    function applyHideToggle() {
      const current = folderSelect.value;
      const filteredOut = hideNoMeta.checked && current && !listedMetaFolders.includes(current);
      fillFolders(listedFolders, filteredOut ? '' : current, listedMetaFolders);
      if (filteredOut) {
        loadFolder('').catch((error) => detail.replaceChildren(failure(error)));
        return;
      }
      renderGrid();
    }

    function fillGrid(images) {
      listedImages = images;
      renderGrid();
    }

    function renderGrid() {
      const visible = hideNoMeta.checked ? listedImages.filter((item) => item.has_metadata) : listedImages;
      grid.replaceChildren(
        ...(visible.length
          ? visible.map(thumb)
          : [
              el('p', {
                class: 'muted',
                text: listedImages.length
                  ? 'All images here have no metadata. Untick the hide toggle to show them.'
                  : 'No images in this folder.',
              }),
            ]),
      );
    }

    async function loadFolder(folder) {
      const data = await api.outputImages(folder);
      fillFolders(data.folders, data.folder, data.folders_with_metadata);
      fillGrid(data.images);
    }

    const generateForm = el(
      'div',
      { class: 'gen-form' },
      el('h3', { text: 'Generate from these settings' }),
      field('Prompt', promptBox),
      field('Negative prompt', negativeBox),
      el(
        'div',
        { class: 'gen-row' },
        field('Model', modelSelect, true),
        field('Sampler', samplerInput, true),
        field('Steps', stepsInput),
        field('CFG', cfgInput),
        field('Seed', seedInput),
        field('Clip skip', clipInput),
        field('Width', widthInput),
        field('Height', heightInput),
      ),
      el(
        'div',
        { class: 'gen-field' },
        el('span', { text: 'LoRAs (structured; blank rows omitted)' }),
        loraRows,
        el(
          'div',
          { class: 'actions' },
          el('button', { type: 'button', onclick: () => addLoraRow() }, 'Add LoRA'),
        ),
      ),
      el(
        'div',
        { class: 'actions' },
        el(
          'button',
          {
            type: 'button',
            onclick: () =>
              generate().catch((error) => {
                genStatus.textContent = '';
                detail.replaceChildren(failure(error));
              }),
          },
          'Generate',
        ),
      ),
      genStatus,
    );

    const pickerRow = el(
      'div',
      { class: 'output-picker' },
      el('span', { text: 'Folder' }),
      folderSelect,
      fileInput,
      folderInput,
      el('button', { type: 'button', onclick: () => fileInput.click() }, 'Open file...'),
      el('button', { type: 'button', onclick: () => folderInput.click() }, 'Select folder...'),
      el('label', { class: 'hide-metadata-option' }, hideNoMeta, el('span', { text: 'Hide images and folders without metadata' })),
    );
    fillFolders(outputs.folders, outputs.folder, outputs.folders_with_metadata);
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
        el(
          'div',
          { class: 'output-browser' },
          el('div', { class: 'output-left' }, pickerRow, generateForm, detail),
          el('div', { class: 'output-right' }, grid),
        ),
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
