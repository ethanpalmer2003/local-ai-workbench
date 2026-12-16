/* Image generation for the shared workspace. Empty fields are omitted, so each backend fills its defaults. */
(() => {
    const $ = id => document.getElementById(id);
    const button = $('image-generate');
    if (!button) return;
    const IMAGE_KEY = 'workbench-image-on-demand';
    let busy = false;
    const imageEnabled = () => {
        const stages = globalThis.SpeechLifecycle?.snapshot?.()?.stages;
        if (stages) return Boolean(stages.image && (stages.image.mode || 'on_demand_load') !== 'unloaded');
        try {
            return globalThis.localStorage?.getItem(IMAGE_KEY) !== '0';
        } catch {
            return true;
        }
    };
    const locked = () => busy || Boolean(globalThis.SpeechWorkspace?.busy?.());
    const syncButton = () => { button.disabled = locked() || !imageEnabled(); };
    globalThis.addEventListener?.('storage', event => { if (event.key === IMAGE_KEY) syncButton(); });
    globalThis.SpeechLifecycle?.onChange?.(() => syncButton());
    syncButton();
    async function generateImage({signal, prompt: promptOverride, onImage} = {}) {
        const figure = $('image-result-figure'), image = $('image-result'), status = $('image-result-status');
        const backend = $('image-backend')?.value || 'sdcpp';
        const numbers = {};
        for (const [id, key] of [['image-width', 'width'], ['image-height', 'height'], ['image-steps', 'steps'],
            ['image-cfg', 'cfg_scale'], ['image-seed', 'seed']]) {
            const value = $(id).value.trim();
            if (value !== '') numbers[key] = Number(value);
        }
        const prompt = promptOverride !== undefined ? String(promptOverride) : $('image-prompt').value.trim();
        if (status) status.textContent = 'Generating...';
        try {
            let result, src;
            if (backend === 'sdcpp') {
                const payload = {prompt, response_format: 'b64_json', ...numbers};
                const response = await SpeechTools.checked(await fetch('/v1/images/generations', {
                    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload), signal,
                }));
                result = (await response.json()).data?.[0];
                if (!result?.b64_json) throw new Error('The image service returned no image.');
                src = `data:image/png;base64,${result.b64_json}`;
            } else {
                const payload = {backend: 'comfyui-image', prompt, width: numbers.width, height: numbers.height,
                    steps: numbers.steps, cfg_scale: numbers.cfg_scale, seed: numbers.seed};
                Object.keys(payload).forEach(key => { if (payload[key] === undefined) delete payload[key]; });
                const response = await SpeechTools.checked(await fetch('/workspace/generate', {
                    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload), signal,
                }));
                result = (await response.json()).image;
                if (!result?.b64) throw new Error('ComfyUI returned no image.');
                src = `data:${result.mime || 'image/png'};base64,${result.b64}`;
            }
            image.src = src;
            image.hidden = false;
            figure.hidden = false;
            onImage?.(src);
            if (status) status.textContent = '';
            if ($('settings-panel')?.classList.contains('open')) $('settings-close')?.click();
            return result;
        } catch (error) {
            if (status) status.textContent = `Generation failed: ${error.message}`;
            throw error;
        }
    }
    button.onclick = async () => {
        if (locked() || !imageEnabled()) return;
        const now = () => globalThis.performance?.now?.() ?? Date.now();
        const started = now();
        let result = 'complete';
        busy = true;
        globalThis.SpeechWorkspace?.setBusy?.(true);
        syncButton();
        try {
            await generateImage();
        } catch (error) {
            result = error?.name === 'AbortError' ? 'canceled' : `failed · ${error?.message || String(error)}`;
        } finally {
            busy = false;
            globalThis.SpeechWorkspace?.setBusy?.(false);
            syncButton();
            globalThis.SpeechWorkspace?.record?.('Image request', now() - started, result,
                $('image-model-display')?.textContent || 'Not recorded');
        }
    };
    const media = globalThis.SpeechMedia || (globalThis.SpeechMedia = {});
    const syncers = media.syncers || (media.syncers = []);
    if (!media.sync) media.sync = () => { for (const sync of syncers) sync(); };
    syncers.push(syncButton);
    media.generateImage = generateImage;
    media.imageEnabled = imageEnabled;
})();
