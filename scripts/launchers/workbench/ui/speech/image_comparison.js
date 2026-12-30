/* Batch image comparisons in the shared comparison tab. */
(() => {
  const view = document.documentElement?.dataset.view;
  if (view && view !== 'comparison') return;
  const modeControl = document.getElementById('comparison-mode');
  const select = document.getElementById('comparison-image-models');
  const countInput = document.getElementById('comparison-image-count');
  const seedInput = document.getElementById('comparison-image-seed');
  const allButton = document.getElementById('comparison-all-image-models');
  const speechChoices = document.getElementById('comparison-speech-choices');
  const imageChoices = document.getElementById('comparison-image-choices');
  const loadButton = document.getElementById('comparison-load');
  const runButton = document.getElementById('comparison-run');
  const stopButton = document.getElementById('comparison-stop');
  const clearButton = document.getElementById('comparison-clear');
  const text = document.getElementById('comparison-text');
  const status = document.getElementById('comparison-status');
  const results = document.getElementById('comparison-batches');
  const imageMode = () => modeControl?.value === 'image';
  const selectedModels = () => [...select.selectedOptions].map((option) => option.value);
  const batches = new Set();
  let choiceLoaded = false;
  let models = [];
  let defaults = {};
  let pending = Promise.resolve();
  let token = 0;
  let controller;

  function setStatus(message, state = 'idle') {
    status.textContent = message;
    status.dataset.state = state;
    status.setAttribute('aria-busy', String(state === 'loading'));
  }
  function imageHeaders() {
    try {
      const token = globalThis.localStorage?.getItem('workbench-token') || '';
      return token ? { 'X-Workbench-Token': token } : {};
    } catch {
      return {};
    }
  }
  function countValue() {
    const value = Number.parseInt(countInput.value, 10);
    return Number.isFinite(value) ? Math.max(1, Math.min(4, value)) : 1;
  }
  function baseSeed() {
    const value = Number.parseInt(seedInput.value, 10);
    if (Number.isFinite(value)) return value;
    const first = selectedModels()[0] || models[0];
    return Number(defaults[first]?.seed ?? 42);
  }
  function jobCount() {
    return selectedModels().length * countValue();
  }
  function syncDisabled() {
    runButton.disabled = !choiceLoaded || !text.value.trim() || jobCount() === 0;
  }
  function updateCount() {
    if (!imageMode()) return;
    syncDisabled();
    const modelCount = selectedModels().length;
    const count = countValue();
    const jobs = modelCount * count;
    const next = !choiceLoaded
      ? 'loading'
      : !modelCount
        ? 'select models'
        : !text.value.trim()
          ? 'enter prompt'
          : 'ready';
    if (choiceLoaded)
      setStatus(`${modelCount} models × ${count} = ${jobs} images · ${next}`, jobs ? 'success' : 'idle');
  }
  function populate(entries, current) {
    select.replaceChildren(
      ...entries.map((id) => {
        const option = document.createElement('option');
        option.value = id;
        option.textContent = id;
        option.selected = id === current;
        return option;
      }),
    );
  }
  async function loadImageChoices() {
    if (!imageMode()) return;
    choiceLoaded = false;
    runButton.disabled = true;
    allButton.disabled = true;
    select.disabled = true;
    loadButton.disabled = true;
    setStatus('Loading image models...', 'loading');
    try {
      const response = await fetch('/api/ui', { cache: 'no-store', headers: imageHeaders() });
      if (!response.ok) throw new Error(`${response.status}: ${(await response.text()).slice(0, 200)}`);
      const ui = await response.json();
      models = (Array.isArray(ui.image_models) ? ui.image_models : [])
        .map(String)
        .sort((left, right) => left.localeCompare(right, undefined, { numeric: true, sensitivity: 'base' }));
      defaults = ui.image_defaults && typeof ui.image_defaults === 'object' ? ui.image_defaults : {};
      if (!models.length) throw new Error('No image models');
      const active = (Array.isArray(ui.stages) ? ui.stages : []).find((row) => row.view === 'images')?.model;
      populate(models, models.includes(active) ? active : models[0]);
      seedInput.placeholder = String(defaults[selectedModels()[0]]?.seed ?? 42);
      choiceLoaded = true;
      allButton.disabled = false;
      select.disabled = false;
      updateCount();
    } catch (error) {
      setStatus(`Image models unavailable: ${error.message}`, 'error');
    } finally {
      loadButton.disabled = false;
    }
  }
  function syncMode() {
    const image = imageMode();
    speechChoices.hidden = image;
    imageChoices.hidden = !image;
    const label = image ? 'Generate comparison images' : 'Generate comparison WAVs';
    runButton.setAttribute('aria-label', label);
    runButton.title = label;
    clearButton.textContent = image ? 'Clear all images' : 'Clear all WAVs';
    if (image) {
      if (choiceLoaded) updateCount();
      else loadImageChoices();
    }
  }
  function createBatch(prompt, jobs) {
    document.getElementById('empty')?.remove();
    const batch = document.createElement('section');
    batch.className = 'comparison-batch';
    const heading = document.createElement('h2');
    heading.textContent = 'Image comparison';
    const input = document.createElement('p');
    input.className = 'text';
    input.textContent = prompt;
    batch.append(heading, input);
    const groups = new Map();
    for (const job of jobs) {
      let group = groups.get(job.model);
      if (!group) {
        const section = document.createElement('section');
        section.className = 'comparison-image-model';
        const title = document.createElement('h3');
        title.textContent = job.model;
        const grid = document.createElement('div');
        grid.className = 'comparison-image-grid';
        section.append(title, grid);
        batch.append(section);
        group = { grid };
        groups.set(job.model, group);
      }
      const card = document.createElement('figure');
      card.className = 'comparison-image-card';
      const state = document.createElement('p');
      state.className = 'status';
      state.textContent = 'Queued';
      card.append(state);
      group.grid.append(card);
      job.card = card;
      job.state = state;
    }
    results.prepend(batch);
    batches.add(batch);
    return jobs;
  }
  async function generateJob(job, prompt) {
    controller = new AbortController();
    const active = controller;
    const started = performance.now();
    job.state.textContent = 'Generating...';
    try {
      const modelDefaults = defaults[job.model] || defaults[models[0]] || {};
      const payload = {
        model: job.model,
        prompt,
        response_format: 'b64_json',
        seed: job.seed,
        width: Number(modelDefaults.width ?? 832),
        height: Number(modelDefaults.height ?? 1216),
      };
      const response = await fetch('/api/generate-image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...imageHeaders() },
        body: JSON.stringify(payload),
        signal: active.signal,
      });
      if (!response.ok) throw new Error(`${response.status}: ${(await response.text()).slice(0, 200)}`);
      const result = await response.json();
      const encoded = result?.data?.[0]?.b64_json;
      if (!encoded) throw new Error('No image returned');
      if (active.signal.aborted) throw new DOMException('Stopped', 'AbortError');
      const image = document.createElement('img');
      image.src = `data:image/png;base64,${encoded}`;
      image.alt = `${job.model} ${job.seed}`;
      image.loading = 'lazy';
      const link = document.createElement('a');
      link.href = image.src;
      link.download = `${job.model}-${job.seed}.png`.replace(/[^\w.-]/g, '_');
      link.textContent = 'Save PNG';
      const actions = document.createElement('p');
      actions.className = 'actions';
      actions.append(link);
      job.card.prepend(image);
      job.card.append(actions);
      job.state.textContent = `Ready · ${((performance.now() - started) / 1000).toFixed(2)}s`;
    } catch (error) {
      job.state.textContent = error.name === 'AbortError' ? 'Canceled' : `Failed: ${error.message}`;
    } finally {
      if (controller === active) controller = undefined;
    }
  }
  async function execute(jobs, prompt, batchToken) {
    let finished = 0;
    for (const job of jobs) {
      if (batchToken !== token) break;
      setStatus(`Generating ${++finished}/${jobs.length}: ${job.model}`);
      await generateJob(job, prompt);
    }
    for (const job of jobs) if (job.state.textContent === 'Queued') job.state.textContent = 'Canceled';
    if (batchToken === token) setStatus(`Done · ${finished} images`, 'success');
  }
  function runImages() {
    const prompt = text.value.trim();
    const count = countValue();
    const seed = baseSeed();
    const jobs = selectedModels().flatMap((model) =>
      Array.from({ length: count }, (_, index) => ({ model, seed: seed + index })),
    );
    if (!prompt || !jobs.length) {
      setStatus('Enter prompt and select models', 'error');
      return;
    }
    const batchToken = ++token;
    const cards = createBatch(prompt, jobs);
    runButton.disabled = true;
    setStatus(`Queued ${jobs.length} images`);
    pending = pending
      .then(() => execute(cards, prompt, batchToken))
      .catch((error) => setStatus(`Failed: ${error.message}`, 'error'))
      .finally(syncDisabled);
  }
  function cancel() {
    token++;
    controller?.abort();
    if (imageMode()) setStatus('Canceled.');
  }
  modeControl.addEventListener('change', syncMode);
  loadButton.addEventListener('click', () => {
    if (imageMode()) loadImageChoices();
  });
  runButton.addEventListener('click', () => {
    if (imageMode()) runImages();
  });
  stopButton.addEventListener('click', () => {
    if (imageMode()) cancel();
  });
  clearButton.addEventListener('click', () => {
    if (!imageMode()) return;
    cancel();
    for (const batch of batches) batch.remove();
    batches.clear();
    setStatus('Images cleared.');
  });
  allButton.addEventListener('click', () => {
    for (const option of select.options) option.selected = !option.disabled;
    updateCount();
  });
  for (const control of [select, countInput, seedInput]) control.addEventListener('change', updateCount);
  text.addEventListener('input', updateCount);
  syncMode();
})();
