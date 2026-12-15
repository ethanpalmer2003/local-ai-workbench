/* Image generation for the shared workspace. Empty fields are omitted, so each backend fills its defaults. */
(() => {
    const $ = id => document.getElementById(id);
    const button = $('image-generate');
    if (!button) return;
    const IMAGE_KEY = 'workbench-image-on-demand';
    let busy = false;
    const imageEnabled = () => {
        try {
            return globalThis.localStorage?.getItem(IMAGE_KEY) !== '0';
        } catch {
            return true;
        }
    };
    const syncButton = () => { button.disabled = busy || !imageEnabled(); };
    globalThis.addEventListener?.('storage', event => { if (event.key === IMAGE_KEY) syncButton(); });
    syncButton();
    button.onclick = async () => {
        if (!imageEnabled()) return;
        const figure = $('image-result-figure'), image = $('image-result'), status = $('image-result-status');
        const backend = $('image-backend')?.value || 'sdcpp';
        const numbers = {};
        for (const [id, key] of [['image-width', 'width'], ['image-height', 'height'], ['image-steps', 'steps'],
            ['image-cfg', 'cfg_scale'], ['image-seed', 'seed']]) {
            const value = $(id).value.trim();
            if (value !== '') numbers[key] = Number(value);
        }
        const prompt = $('image-prompt').value.trim();
        busy = true;
        syncButton();
        if (status) status.textContent = 'Generating...';
        try {
            let result;
            if (backend === 'sdcpp') {
                const payload = {prompt, response_format: 'b64_json', ...numbers};
                const response = await SpeechTools.checked(await fetch('/v1/images/generations', {
                    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
                }));
                result = (await response.json()).data?.[0];
                if (!result?.b64_json) throw new Error('The image service returned no image.');
                image.src = `data:image/png;base64,${result.b64_json}`;
            } else {
                const payload = {backend: 'comfyui-image', prompt, width: numbers.width, height: numbers.height,
                    steps: numbers.steps, cfg_scale: numbers.cfg_scale, seed: numbers.seed};
                Object.keys(payload).forEach(key => { if (payload[key] === undefined) delete payload[key]; });
                const response = await SpeechTools.checked(await fetch('/workspace/generate', {
                    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
                }));
                result = (await response.json()).image;
                if (!result?.b64) throw new Error('ComfyUI returned no image.');
                image.src = `data:image/png;base64,${result.b64}`;
            }
            image.hidden = false;
            figure.hidden = false;
            if (status) status.textContent = 'Generated. The server also saves its own copy.';
            if ($('settings-panel')?.classList.contains('open')) $('settings-close')?.click();
        } catch (error) {
            if (status) status.textContent = `Generation failed: ${error.message}`;
        } finally {
            busy = false;
            syncButton();
        }
    };
})();
