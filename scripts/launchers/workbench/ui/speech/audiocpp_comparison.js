/* Batch WAV comparisons for the standalone audio.cpp test page. */
(() => {
  const view = document.documentElement?.dataset.view;
  if (view && view !== 'comparison') return;
  const voices = document.getElementById('comparison-voices');
  const models = document.getElementById('comparison-models');
  const variants = document.getElementById('comparison-variants');
  const status = document.getElementById('comparison-status');
  const run = document.getElementById('comparison-run');
  const load = document.getElementById('comparison-load');
  const comparisonText = document.getElementById('comparison-text');
  const modeControl = document.getElementById('comparison-mode');
  const imageMode = () => modeControl?.value === 'image';
  const allButtons = ['comparison-all-voices', 'comparison-all-models', 'comparison-all-variants'].map((id) =>
    document.getElementById(id),
  );
  const urls = new Set();
  const batches = new Set();
  let token = 0;
  let controller;
  let choicesLoaded = false;
  const voiceInfo = new Map();
  const modelInfo = new Map();
  const client = new SpeechClient(PROXY_URL);
  const log =
    document.getElementById('comparison-batches') ||
    document.getElementById('comparison-results') ||
    document.getElementById('log');

  const selected = (control) => [...control.selectedOptions].map((option) => option.value);
  const combinations = (voiceIds, modelIds, variantIds) =>
    modelIds.flatMap((model) => variantIds.flatMap((variant) => voiceIds.map((voice) => ({ model, voice, variant }))));
  function setStatus(message, state = 'idle') {
    status.textContent = message;
    status.dataset.state = state;
    status.setAttribute('aria-busy', String(state === 'loading'));
  }
  function jobLabel(job) {
    return job.variant ? `${job.voice} · ${job.variant} · ${job.model}` : `${job.voice} · ${job.model}`;
  }
  function updateCount() {
    if (imageMode()) return;
    const voiceCount = selected(voices).length;
    const modelCount = selected(models).length;
    const variantCount = selected(variants).length;
    const jobs = voiceCount * modelCount * variantCount;
    run.disabled = !choicesLoaded || !comparisonText.value.trim() || jobs === 0;
    const next = !voiceCount
      ? 'select a voice'
      : !modelCount
        ? 'select a model'
        : !variantCount
          ? 'select a reference clip'
          : !comparisonText.value.trim()
            ? 'enter text'
            : 'ready';
    if (choicesLoaded)
      setStatus(
        `${voiceCount} voices × ${variantCount} clips × ${modelCount} models = ${jobs} WAVs · ${next}`,
        jobs ? 'success' : 'idle',
      );
  }
  // - the clip list follows the chosen voices: their built references, with the one a clone actually
  // - uses marked, and a clip disabled when some chosen voice never built it
  function refreshClipChoices() {
    const chosen = selected(voices).filter((id) => voiceInfo.has(id));
    const scopes = chosen.length ? chosen : [...voiceInfo.keys()].filter((id) => voiceInfo.get(id).variants.length);
    const defaults = scopes.map((id) => voiceInfo.get(id).default_variant);
    const shared = defaults.length && defaults.every((value) => value === defaults[0]) ? defaults[0] : '';
    const union = [...new Set(scopes.flatMap((id) => voiceInfo.get(id).variants))].sort();
    const previous = selected(variants);
    // - a checkpoint with a small context refuses a long reference: cap by the smallest chosen model
    const limits = selected(models)
      .map((id) => modelInfo.get(id)?.reference_seconds_limit)
      .filter((value) => typeof value === 'number');
    const limit = limits.length ? Math.min(...limits) : Infinity;
    const tightest = selected(models)
      .filter((id) => modelInfo.get(id)?.reference_seconds_limit === limit)
      .map((id) => id.split('/').pop())
      .join(', ');
    const options = union.map((id) => {
      const missing = scopes.filter((voice) => !voiceInfo.get(voice).variants.includes(id));
      const seconds = Math.max(0, ...scopes.map((voice) => voiceInfo.get(voice).variant_seconds?.[id] || 0));
      const tooLong = seconds > limit;
      const option = document.createElement('option');
      option.value = id;
      option.textContent =
        id +
        (id === shared ? ' (default)' : '') +
        (tooLong ? ` (${seconds.toFixed(0)}s too long for ${tightest})` : '') +
        (missing.length ? ` (not built for ${missing.join(', ')})` : '');
      option.disabled = tooLong || missing.length > 0;
      option.selected = !option.disabled && (previous.includes(id) || (!previous.length && id === shared));
      return option;
    });
    if (!options.some((option) => option.selected)) {
      const first = options.find((option) => !option.disabled);
      if (first) first.selected = true;
    }
    variants.replaceChildren(...options);
    variants.disabled = !options.some((option) => !option.disabled);
  }
  function populate(control, entries, current, available) {
    const options = entries.map((entry) => {
      const option = document.createElement('option');
      option.value = entry.id;
      option.disabled = !entry[available];
      option.textContent =
        entry.id + (option.disabled ? ` (${available === 'installed' ? 'not installed' : 'unavailable'})` : '');
      option.selected =
        !option.disabled && (Array.isArray(current) ? current.includes(entry.id) : entry.id === current);
      return option;
    });
    if (!options.some((option) => option.selected)) {
      const firstAvailable = options.find((option) => !option.disabled);
      if (firstAvailable) firstAvailable.selected = true;
    }
    control.replaceChildren(...options);
    control.disabled = false;
  }
  async function loadChoices() {
    if (imageMode()) return;
    choicesLoaded = false;
    run.disabled = true;
    load.disabled = true;
    allButtons.forEach((button) => {
      button.disabled = true;
    });
    voices.disabled = true;
    models.disabled = true;
    variants.disabled = true;
    setStatus('Loading choices...', 'loading');
    try {
      const response = await fetch(new URL('/proxy/comparison-catalog', PROXY_URL), { cache: 'no-store' });
      if (!response.ok) throw new Error(`${response.status}: ${await response.text()}`);
      const catalog = await response.json();
      if (!Array.isArray(catalog.voices) || !Array.isArray(catalog.models)) throw new Error('Invalid choices catalog');
      populate(
        voices,
        catalog.voices,
        document.getElementById('voice')?.value.trim() || activeDefaults?.voice || '',
        'available',
      );
      voiceInfo.clear();
      for (const voice of catalog.voices) {
        voiceInfo.set(voice.id, {
          variants: Array.isArray(voice.variants) ? voice.variants : [],
          variant_seconds: voice.variant_seconds || {},
          default_variant: voice.default_variant || '',
        });
      }
      modelInfo.clear();
      for (const model of catalog.models) modelInfo.set(model.id, model);
      refreshClipChoices();
      const cloneModels = catalog.models.filter((model) => model.clone);
      const requestedModels = cloneModels
        .filter((model) => model.installed && /(?:breeze-tts-2|ming3)/i.test(model.id))
        .map((model) => model.id);
      populate(
        models,
        cloneModels,
        requestedModels.length
          ? requestedModels
          : document.getElementById('tts-model')?.value.trim() || activeDefaults?.model || '',
        'installed',
      );
      choicesLoaded = true;
      allButtons.forEach((button) => {
        button.disabled = false;
      });
      updateCount();
    } catch (error) {
      voices.replaceChildren();
      models.replaceChildren();
      variants.replaceChildren();
      setStatus(`Choices unavailable: ${error.message}`, 'error');
    } finally {
      load.disabled = false;
    }
  }
  load.onclick = () => {
    if (!imageMode()) return loadChoices();
    return undefined;
  };
  for (const [id, control] of [
    ['voices', voices],
    ['models', models],
    ['variants', variants],
  ]) {
    control.addEventListener(
      'change',
      id === 'variants'
        ? updateCount
        : () => {
            refreshClipChoices();
            updateCount();
          },
    );
    document.getElementById('comparison-all-' + id).onclick = () => {
      for (const option of control.options) option.selected = !option.disabled;
      // - programmatic selection fires no change event, so the clip list follows by hand
      if (id !== 'variants') refreshClipChoices();
      updateCount();
    };
  }
  comparisonText.addEventListener('input', updateCount);
  loadChoices();
  function cancel() {
    token++;
    controller?.abort();
    setStatus('Canceled.');
  }
  document.getElementById('comparison-stop').onclick = () => {
    if (!imageMode()) cancel();
  };
  document.getElementById('comparison-clear').onclick = () => {
    if (imageMode()) return;
    cancel();
    batches.forEach((batch) => {
      batch.querySelectorAll('audio').forEach((audio) => {
        audio.pause();
        audio.removeAttribute('src');
        audio.load();
      });
      batch.remove();
    });
    urls.forEach((url) => {
      URL.revokeObjectURL(url);
      recordings.delete(url);
    });
    urls.clear();
    batches.clear();
    setStatus('WAVs cleared.');
  };
  // - results are a table: one section per voice, rows are the chosen clips, columns the models.
  // - With a single clip there is no clip axis, so the voices themselves become the rows.
  function headerRow(labels) {
    const row = document.createElement('tr');
    for (const label of labels) {
      const cell = document.createElement('th');
      cell.textContent = label;
      row.append(cell);
    }
    return row;
  }
  function createBatch(text, jobs) {
    empty?.remove();
    const batch = document.createElement('section');
    const heading = document.createElement('h2');
    heading.textContent = 'Comparison';
    const input = document.createElement('p');
    input.className = 'text';
    input.textContent = text;
    const models = [...new Set(jobs.map((job) => job.model))];
    const variants = [...new Set(jobs.map((job) => job.variant))].sort();
    const voiced = [...new Set(jobs.map((job) => job.voice))];
    batch.append(heading, input);
    log.prepend(batch);
    batches.add(batch);
    const cells = new Map();
    const single = variants.length <= 1;
    const tables = single ? [['', voiced]] : voiced.map((voice) => [voice, variants]);
    for (const [caption, rows] of tables) {
      const section = document.createElement('div');
      section.className = 'comparison-table';
      if (caption) {
        const title = document.createElement('h3');
        title.textContent = caption;
        section.append(title);
      }
      const table = document.createElement('table');
      table.append(headerRow([single ? 'Voice' : 'Clip', ...models]));
      for (const label of rows) {
        const row = document.createElement('tr');
        const name = document.createElement('th');
        name.textContent = label;
        row.append(name);
        for (const model of models) {
          const cell = document.createElement('td');
          const state = document.createElement('p');
          state.className = 'status';
          state.textContent = 'Queued';
          cell.append(state);
          row.append(cell);
          cells.set(single ? `${label}|${model}` : `${label}|${model}`, { cell, state });
        }
        table.append(row);
      }
      section.append(table);
      batch.append(section);
    }
    return jobs.map((job) => {
      // - in the single-clip table the row is the voice; otherwise the row is the clip type
      const rowKey = single ? job.voice : job.variant;
      const found = cells.get(`${rowKey}|${job.model}`) || {};
      return { ...job, cell: found.cell, state: found.state };
    });
  }
  async function generate(job, payload, text) {
    controller = new AbortController();
    controllers.add(controller);
    const activeController = controller;
    const started = performance.now();
    if (!job.state) return;
    job.state.textContent = 'Generating...';
    try {
      const response = await client.audioResponse(text, { voice: job.voice }, false, activeController.signal, {
        ...payload,
        model: job.model,
        voice: job.voice,
        reference_variant: job.variant,
      });
      if (!response.ok || response.status === 204)
        throw new Error(`${response.status}: ${(await response.text()).slice(0, 300) || 'No audio returned'}`);
      const type = response.headers.get('Content-Type') || '';
      if (!/audio\/(wav|wave|x-wav)|application\/octet-stream/i.test(type))
        throw new Error(`Expected a complete WAV, received ${type}`);
      const blob = await response.blob();
      if (activeController.signal.aborted) throw new DOMException('Stopped', 'AbortError');
      if ((await blob.slice(0, 4).text()) !== 'RIFF') throw new Error('Response is not a WAV file');
      const url = URL.createObjectURL(blob);
      urls.add(url);
      recordings.add(url);
      const audio = document.createElement('audio');
      audio.controls = true;
      audio.preload = 'metadata';
      audio.src = url;
      const download = document.createElement('a');
      download.href = url;
      download.download = `${job.model}-${job.voice}${job.variant ? '-' + job.variant : ''}.wav`.replace(
        /[^\w.-]/g,
        '_',
      );
      download.textContent = 'Save WAV';
      job.cell.append(audio, download);
      job.state.textContent = `Ready · ${((performance.now() - started) / 1000).toFixed(2)}s · ${(blob.size / 1024).toFixed(0)} KiB`;
    } catch (error) {
      job.state.textContent = error.name === 'AbortError' ? 'Canceled' : `Failed: ${error.message}`;
    } finally {
      controllers.delete(activeController);
      controller = undefined;
    }
  }
  async function execute(jobs, config, text, batchToken, epoch) {
    let finished = 0;
    try {
      for (const job of jobs) {
        if (batchToken !== token || epoch !== generation) break;
        status.textContent = `Generating ${++finished}/${jobs.length}: ${jobLabel(job)}`;
        await generate(job, config, text);
      }
      for (const job of jobs) if (job.state.textContent === 'Queued') job.state.textContent = 'Canceled';
      if (batchToken === token) status.textContent = epoch === generation ? `Done · ${finished} WAVs` : 'Stopped.';
    } finally {
      run.disabled = false;
    }
  }
  run.onclick = () => {
    if (imageMode()) return;
    const text = comparisonText.value.trim();
    const jobs = combinations(selected(voices), selected(models), selected(variants));
    if (!text || !jobs.length) {
      setStatus('Enter text, select voice, reference clip and model', 'error');
      return;
    }
    if (![...document.querySelectorAll('#settings input')].every((input) => input.reportValidity())) return;
    let payload;
    try {
      payload = settings().payload;
    } catch (error) {
      status.textContent = error.message;
      return;
    }
    const options = { ...payload.options };
    for (const key of ['stream_frames_per_event', 'stream_lookahead_margin', 'stream_chunk_policy'])
      delete options[key];
    payload = { ...payload, options, _comparison: true };
    const batchToken = ++token,
      epoch = generation;
    const cards = createBatch(text, jobs);
    run.disabled = true;
    status.textContent = `Queued ${jobs.length} WAVs`;
    pending = pending.then(() => execute(cards, payload, text, batchToken, epoch));
  };
  modeControl?.addEventListener('change', () => {
    if (!imageMode()) updateCount();
  });
})();
