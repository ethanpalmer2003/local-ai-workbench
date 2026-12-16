/* Video generation for the shared workspace. Empty fields are omitted, so the workflow fills its defaults. */
(() => {
    const $ = id => document.getElementById(id);
    const button = $('video-generate');
    if (!button) return;
    let busy = false;
    const videoEnabled = () => {
        const stages = globalThis.SpeechLifecycle?.snapshot?.()?.stages;
        if (stages) return Boolean(stages.video && (stages.video.mode || 'on_demand') !== 'disabled');
        return true;
    };
    const locked = () => busy || Boolean(globalThis.SpeechWorkspace?.busy?.());
    const syncButton = () => { button.disabled = locked() || !videoEnabled(); };
    globalThis.SpeechLifecycle?.onChange?.(() => syncButton());
    syncButton();
    async function generateVideo({signal} = {}) {
        const figure = $('video-result-figure'), video = $('video-result'), status = $('video-result-status');
        const numbers = {};
        for (const [id, key] of [['video-resolution', 'resolution'], ['video-seconds', 'seconds'], ['video-fps', 'fps']]) {
            const value = $(id).value.trim();
            if (value !== '') numbers[key] = Number(value);
        }
        const prompt = $('video-prompt').value.trim();
        if (status) status.textContent = 'Generating...';
        try {
            const payload = {backend: 'comfyui-video', prompt, ...numbers};
            const response = await SpeechTools.checked(await fetch('/workspace/generate', {
                method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload), signal,
            }));
            const result = (await response.json()).video;
            if (!result?.b64) throw new Error('ComfyUI returned no video.');
            video.src = `data:video/mp4;base64,${result.b64}`;
            video.hidden = false;
            figure.hidden = false;
            if (status) status.textContent = 'Generated. The server also saves its own copy.';
            if ($('settings-panel')?.classList.contains('open')) $('settings-close')?.click();
            return result;
        } catch (error) {
            if (status) status.textContent = `Generation failed: ${error.message}`;
            throw error;
        }
    }
    button.onclick = async () => {
        if (locked() || !videoEnabled()) return;
        const now = () => globalThis.performance?.now?.() ?? Date.now();
        const started = now();
        let result = 'complete';
        busy = true;
        globalThis.SpeechWorkspace?.setBusy?.(true);
        syncButton();
        try {
            await generateVideo();
        } catch (error) {
            result = error?.name === 'AbortError' ? 'canceled' : `failed · ${error?.message || String(error)}`;
        } finally {
            busy = false;
            globalThis.SpeechWorkspace?.setBusy?.(false);
            syncButton();
            globalThis.SpeechWorkspace?.record?.('Video request', now() - started, result,
                $('video-model-display')?.textContent || 'Not recorded');
        }
    };
    const media = globalThis.SpeechMedia || (globalThis.SpeechMedia = {});
    const syncers = media.syncers || (media.syncers = []);
    if (!media.sync) media.sync = () => { for (const sync of syncers) sync(); };
    syncers.push(syncButton);
    media.generateVideo = generateVideo;
    media.videoEnabled = videoEnabled;
})();
