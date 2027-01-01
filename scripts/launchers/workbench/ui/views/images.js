import { api } from '../api.js';
import { card, el, failure, pathLink } from '../components.js';

function fileDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(reader.error || new Error('Image read failed'));
    reader.readAsDataURL(file);
  });
}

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
    negativeIndex >= 0
      ? negativeIndex
      : settingsIndex >= 0
        ? settingsIndex
        : scriptIndex >= 0
          ? scriptIndex
          : lines.length;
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
  parsed.seed =
    pick(/Seed:\s*(\d+)/, settings) || pick(/\bseed\s*:?\s*=\s*(\d+)/i, text) || pick(/\bseed\s+(\d+)/i, text);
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
  else if (modelName.includes('z-image')) parsed.model = byToken('z-image');
  else if (modelName.includes('anima')) parsed.model = byToken('anima');
  else if (modelName.includes('nova')) parsed.model = byToken('nova');
  const foundLoras = new Map();
  for (const match of text.matchAll(/<lora:([^:>\s]+)(?::([0-9]*\.?[0-9]+))?>/g)) {
    const key = match[1].toLowerCase();
    if (!foundLoras.has(key)) {
      foundLoras.set(key, { name: match[1], weight: match[2] ? roundWeight(match[2]) : '' });
    }
  }
  parsed.loras = [...foundLoras.values()];
  parsed.prompt = parsed.prompt
    .replace(/<lora:[^>]+>/gi, '')
    .replace(/\s+,/g, ',')
    .replace(/,\s*,/g, ',')
    .replace(/\s+/g, ' ')
    .trim();
  return parsed;
}

function buildImageComparison(imageModels, activeModel, defaults) {
  const prompt = el('textarea', { rows: 2, placeholder: 'Prompt', 'aria-label': 'Comparison prompt' });
  const modelSelect = el(
    'select',
    { multiple: '', size: String(Math.min(6, Math.max(2, imageModels.length))), 'aria-label': 'Comparison models' },
    ...imageModels.map((model) => el('option', { value: model, text: model })),
  );
  const initialModel = imageModels.includes(activeModel) ? activeModel : imageModels[0];
  for (const option of modelSelect.options) option.selected = option.value === initialModel;
  const placeholder = el('p', { class: 'muted', text: 'No comparisons' });
  const results = el('div', { class: 'image-compare-results' }, placeholder);
  const status = el('p', {
    class: 'muted image-compare-status',
    'data-state': 'idle',
    'aria-live': 'polite',
    text: 'select models',
  });
  const runButton = el('button', { type: 'button', text: 'Generate' });
  const stopButton = el('button', { type: 'button', text: 'Stop' });
  const allButton = el('button', { type: 'button', text: 'All image models' });
  const clearButton = el('button', { type: 'button', text: 'Clear all images' });
  let running = false;
  let controller;
  let token = 0;
  const selectedModels = () => [...modelSelect.selectedOptions].map((option) => option.value);
  const setStatus = (message, state = 'idle') => {
    status.textContent = message;
    status.dataset.state = state;
  };
  const syncButtons = () => {
    const count = selectedModels().length;
    runButton.disabled = running || !count || !prompt.value.trim();
  };
  const syncControls = () => {
    syncButtons();
    if (running) return;
    const count = selectedModels().length;
    const hasPrompt = Boolean(prompt.value.trim());
    setStatus(
      !count ? 'select models' : !hasPrompt ? 'enter prompt' : `${count} models · ready`,
      count && hasPrompt ? 'success' : 'idle',
    );
  };
  const createBatch = (text, jobs) => {
    placeholder.remove();
    const batch = el('section', { class: 'comparison-batch' });
    batch.append(el('h2', { text: 'Image comparison' }), el('p', { class: 'text', text }));
    const groups = new Map();
    for (const job of jobs) {
      let group = groups.get(job.model);
      if (!group) {
        const section = el('section', { class: 'comparison-image-model' });
        const title = el('h3', { text: job.model });
        const grid = el('div', { class: 'comparison-image-grid' });
        section.append(title, grid);
        batch.append(section);
        group = { grid };
        groups.set(job.model, group);
      }
      const card = el('figure', { class: 'comparison-image-card' });
      const state = el('p', { class: 'status', text: 'Queued' });
      card.append(state);
      group.grid.append(card);
      job.card = card;
      job.state = state;
    }
    results.prepend(batch);
    return jobs;
  };
  const generateJob = async (job, text) => {
    controller = new AbortController();
    const active = controller;
    const started = performance.now();
    job.state.textContent = 'Generating...';
    try {
      const modelDefault = defaults[job.model] || defaults[imageModels[0]] || {};
      const result = await api.generateImage(
        {
          model: job.model,
          prompt: text,
          response_format: 'b64_json',
          seed: job.seed,
          width: Number(modelDefault.width ?? 832),
          height: Number(modelDefault.height ?? 1216),
        },
        active.signal,
      );
      const encoded = result && result.data && result.data[0] ? result.data[0].b64_json : '';
      if (!encoded) throw new Error('No image data');
      if (active.signal.aborted) throw new DOMException('Stopped', 'AbortError');
      const src = `data:image/png;base64,${encoded}`;
      const image = el('img', { src, alt: `${job.model} ${job.seed}`, loading: 'lazy' });
      const link = el('a', {
        href: src,
        download: `${job.model}-${job.seed}.png`.replace(/[^\w.-]/g, '_'),
        text: 'Save PNG',
      });
      job.card.prepend(image);
      job.card.append(el('p', { class: 'actions' }, link));
      job.state.textContent = `Ready · ${((performance.now() - started) / 1000).toFixed(2)}s`;
    } catch (error) {
      job.state.textContent =
        error && error.name === 'AbortError'
          ? 'Canceled'
          : `Failed: ${error && error.message ? error.message : String(error)}`;
    } finally {
      if (controller === active) controller = undefined;
    }
  };
  const execute = async (jobs, text, batchToken) => {
    let finished = 0;
    for (const job of jobs) {
      if (batchToken !== token) break;
      setStatus(`Generating ${++finished}/${jobs.length}: ${job.model}`, 'loading');
      await generateJob(job, text);
    }
    for (const job of jobs) if (job.state.textContent === 'Queued') job.state.textContent = 'Canceled';
    if (batchToken === token) setStatus(`Done · ${finished} images`, 'success');
  };
  const run = async () => {
    const text = prompt.value.trim();
    const models = selectedModels();
    if (!text || !models.length) {
      setStatus('Enter prompt and select models', 'error');
      return;
    }
    const seed = Number((defaults[models[0]] || {}).seed ?? 42);
    const jobs = createBatch(
      text,
      models.map((model) => ({ model, seed })),
    );
    const batchToken = ++token;
    running = true;
    syncButtons();
    setStatus(`Queued ${jobs.length} images`);
    try {
      await execute(jobs, text, batchToken);
    } catch (error) {
      if (batchToken === token) {
        setStatus(`Failed: ${error && error.message ? error.message : String(error)}`, 'error');
      }
    } finally {
      running = false;
      syncButtons();
    }
  };
  allButton.addEventListener('click', () => {
    for (const option of modelSelect.options) option.selected = true;
    syncControls();
  });
  modelSelect.addEventListener('change', syncControls);
  prompt.addEventListener('input', syncControls);
  stopButton.addEventListener('click', () => {
    token++;
    controller?.abort();
    setStatus('Canceled.');
  });
  clearButton.addEventListener('click', () => {
    token++;
    controller?.abort();
    results.replaceChildren(placeholder);
    setStatus('Images cleared.');
  });
  runButton.addEventListener('click', () => void run());
  syncControls();
  const promptField = el(
    'div',
    {},
    el(
      'div',
      { class: 'composer-shell' },
      prompt,
      el('div', { class: 'composer-footer' }, el('div', { class: 'composer-actions' }, stopButton, runButton)),
    ),
  );
  const controls = el(
    'div',
    { class: 'image-compare-left' },
    promptField,
    el('label', { class: 'gen-field' }, el('span', { text: 'Models' }), modelSelect),
    el('div', { class: 'actions' }, allButton, clearButton),
    status,
  );
  return el('div', { class: 'image-compare io-columns', hidden: '' }, controls, results);
}

export async function render(container, viewId) {
  try {
    const [ui, outputs] = await Promise.all([api.ui(), api.outputImages('')]);
    const stage = ui.stages.find((item) => item.view === viewId);
    const grid = el('div', { class: 'output-grid' });
    const fileInput = el('input', {
      type: 'file',
      accept: 'image/*',
      class: 'hidden-file',
      onchange: () => {
        const file = fileInput.files && fileInput.files[0];
        if (file) showExternalFile(file).catch((error) => showError(error));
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
    const promptBox = el('textarea', { rows: 4, placeholder: 'Prompt', 'aria-label': 'Prompt' });
    const negativeBox = el('textarea', { rows: 2, placeholder: 'Negative prompt', 'aria-label': 'Negative prompt' });
    const samplerValues = [...(ui.image_samplers && ui.image_samplers.length ? ui.image_samplers : ['euler_a'])].sort(
      (left, right) => String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: 'base' }),
    );
    const samplerInput = el(
      'select',
      { class: 'sampler-select' },
      ...samplerValues.map((name) => el('option', { value: name, text: name })),
    );
    samplerInput.value = samplerValues.includes('euler_a') ? 'euler_a' : samplerValues[0] || '';
    const stepsInput = el('input', { type: 'number', min: 1 });
    const cfgInput = el('input', { type: 'number', step: '0.1', min: 0 });
    const seedInput = el('input', { type: 'number', min: 0, step: 1 });
    const clipInput = el('input', { type: 'number', min: 1 });
    const widthInput = el('input', { type: 'number', min: 64, step: 64 });
    const heightInput = el('input', { type: 'number', min: 64, step: 64 });
    const imageModels = [...(ui.image_models && ui.image_models.length ? ui.image_models : [stage.model])].sort(
      (left, right) => String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: 'base' }),
    );
    const modelSelect = el('select', {}, ...imageModels.map((model) => el('option', { value: model, text: model })));
    modelSelect.value = imageModels.includes(stage.model) ? stage.model : imageModels[0];
    const modeSelect = el(
      'select',
      {},
      el('option', { value: 'text', text: 'Text to image' }),
      el('option', { value: 'image', text: 'Image to image' }),
    );
    const initFileInput = el('input', { type: 'file', accept: 'image/*', class: 'hidden-file' });
    const initName = el('span', { class: 'muted', text: 'No image' });
    const initButton = el('button', { type: 'button', onclick: () => initFileInput.click() }, 'Choose image');
    initFileInput.addEventListener('change', () => {
      initName.textContent = initFileInput.files && initFileInput.files[0] ? initFileInput.files[0].name : 'No image';
    });
    const strengthInput = el('input', { type: 'number', min: '0', max: '1', step: '0.05', value: '0.75' });
    const genStatus = el('p', { class: 'muted', text: '' });

    function showError(error) {
      genStatus.textContent = error instanceof Error ? error.message : String(error);
    }

    function field(label, control, wide = false) {
      return el('label', { class: `gen-field${wide ? ' wide' : ''}` }, el('span', { text: label }), control);
    }

    const sourceField = field('Source', el('div', { class: 'actions' }, initButton, initName, initFileInput));
    const strengthField = field('Strength', strengthInput);
    function syncMode() {
      const imageMode = modeSelect.value === 'image';
      sourceField.hidden = !imageMode;
      strengthField.hidden = !imageMode;
    }
    modeSelect.addEventListener('change', syncMode);
    syncMode();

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
      const weightInput = el('input', {
        type: 'number',
        step: '0.1',
        min: 0,
        class: 'lora-weight',
        placeholder: '0.8',
      });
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

    function fillDefaults() {
      fillForm({
        prompt: '',
        negative: '',
        sampler: '',
        model: '',
        steps: '',
        cfg: '',
        seed: '',
        clip: '',
        width: '',
        height: '',
        loras: [],
      });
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
      stepsInput.value = parsed.steps || (defaults.steps != null ? String(defaults.steps) : '');
      cfgInput.value = parsed.cfg || (defaults.cfg != null ? String(defaults.cfg) : '');
      seedInput.value = parsed.seed || (defaults.seed != null ? String(defaults.seed) : '');
      clipInput.value = parsed.clip || (defaults.clip_skip != null ? String(defaults.clip_skip) : '');
      widthInput.value = parsed.width || (defaults.width != null ? String(defaults.width) : '');
      heightInput.value = parsed.height || (defaults.height != null ? String(defaults.height) : '');
      loraRows.replaceChildren();
      for (const lora of parsed.loras || []) addLoraRow(lora.name, lora.weight || '1.0');
    }

    fillDefaults();

    async function showDetails(item) {
      const info = await api.outputImageInfo(item.path);
      fillForm(parseSettings(info.metadata || '', imageModels, info.path));
    }

    async function showExternalFile(file) {
      const info = await api.imageFileInfo(file);
      fillForm(parseSettings(info.metadata || '', imageModels, file.name));
    }

    async function generate() {
      genStatus.textContent = 'Generating...';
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
      if (modeSelect.value === 'image') {
        const file = initFileInput.files && initFileInput.files[0];
        if (!file) throw new Error('Choose an image');
        payload.init_image = await fileDataUrl(file);
        payload.strength = Number(strengthInput.value || 0.75);
      }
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
      if (!encoded) throw new Error('No image data');
      if (result.saved_path) {
        genStatus.replaceChildren('Saved: ', pathLink(result.saved_path));
      } else {
        genStatus.textContent = '';
      }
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
        showDetails(item).catch((error) => showError(error)),
      );
    }

    function externalThumb(file) {
      return makeThumb(file.name, Promise.resolve(URL.createObjectURL(file)), () =>
        showExternalFile(file).catch((error) => showError(error)),
      );
    }

    function showExternalFolder(files) {
      const images = [...files]
        .filter((file) => file.type.startsWith('image/') || /\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(file.name))
        .sort((a, b) =>
          (a.webkitRelativePath || a.name).localeCompare(b.webkitRelativePath || b.name, undefined, { numeric: true }),
        );
      grid.replaceChildren(
        ...(images.length ? images.map(externalThumb) : [el('p', { class: 'muted', text: 'No images' })]),
      );
    }

    const folderSelect = el('select', {
      class: 'output-folder',
      onchange: () => loadFolder(folderSelect.value).catch((error) => showError(error)),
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
        loadFolder('').catch((error) => showError(error));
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
                text: listedImages.length ? 'No metadata' : 'No images',
              }),
            ]),
      );
    }

    async function loadFolder(folder) {
      const data = await api.outputImages(folder);
      fillFolders(data.folders, data.folder, data.folders_with_metadata);
      fillGrid(data.images);
    }

    const arrow = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    arrow.setAttribute('viewBox', '0 0 24 24');
    arrow.setAttribute('aria-hidden', 'true');
    arrow.setAttribute('focusable', 'false');
    const arrowPath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    arrowPath.setAttribute('d', 'm5 10 7-7 7 7M12 3v18');
    arrow.append(arrowPath);
    const promptField = el(
      'div',
      {},
      el(
        'div',
        { class: 'composer-shell' },
        promptBox,
        el(
          'div',
          { class: 'composer-footer' },
          el(
            'button',
            {
              type: 'button',
              class: 'icon-button',
              title: 'Generate',
              'aria-label': 'Generate',
              onclick: () => generate().catch((error) => showError(error)),
            },
            arrow,
          ),
        ),
      ),
    );
    const generateForm = el(
      'div',
      { class: 'gen-form' },
      el('div', { class: 'gen-field' }, negativeBox),
      el(
        'div',
        { class: 'gen-row' },
        field('Model', modelSelect, true),
        field('Input', modeSelect, true),
        sourceField,
        strengthField,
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
        el('span', { text: 'LoRAs' }),
        loraRows,
        el('div', { class: 'actions' }, el('button', { type: 'button', onclick: () => addLoraRow() }, 'Add LoRA')),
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
      el(
        'label',
        { class: 'hide-metadata-option' },
        hideNoMeta,
        el('span', { text: 'Hide images and folders without metadata' }),
      ),
    );
    fillFolders(outputs.folders, outputs.folder, outputs.folders_with_metadata);
    fillGrid(outputs.images);
    const browserModeSelect = el(
      'select',
      {},
      el('option', { value: 'generate', text: 'Generate' }),
      el('option', { value: 'compare', text: 'Compare' }),
    );
    const modeRow = el('div', { class: 'actions image-mode-row' }, el('label', {}, 'Mode', browserModeSelect));
    const generateBrowser = el(
      'div',
      { class: 'output-browser io-columns' },
      el('div', { class: 'output-left' }, promptField, generateForm, pickerRow),
      el('div', { class: 'output-right' }, grid),
    );
    const compareBrowser = buildImageComparison(imageModels, stage.model, ui.image_defaults || {});
    browserModeSelect.addEventListener('change', () => {
      const compare = browserModeSelect.value === 'compare';
      generateBrowser.hidden = compare;
      compareBrowser.hidden = !compare;
    });
    container.replaceChildren(card('Images', modeRow, generateBrowser, compareBrowser));
  } catch (error) {
    container.replaceChildren(failure(error));
  }
}
