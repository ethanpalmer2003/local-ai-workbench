/* Video generation for the shared workspace. Empty fields are omitted, so the workflow fills its defaults. */
(() => {
    const $ = id => document.getElementById(id);
    const button = $('video-generate');
    if (!button) return;
    button.onclick = async () => {
        const figure = $('video-result-figure'), video = $('video-result'), status = $('video-result-status');
        const numbers = {};
        for (const [id, key] of [['video-resolution', 'resolution'], ['video-seconds', 'seconds'], ['video-fps', 'fps']]) {
            const value = $(id).value.trim();
            if (value !== '') numbers[key] = Number(value);
        }
        const prompt = $('video-prompt').value.trim();
        button.disabled = true;
        if (status) status.textContent = 'Generating...';
        try {
            const payload = {backend: 'comfyui-video', prompt, ...numbers};
            const response = await SpeechTools.checked(await fetch('/workspace/generate', {
                method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
            }));
            const result = (await response.json()).video;
            if (!result?.b64) throw new Error('ComfyUI returned no video.');
            video.src = `data:video/mp4;base64,${result.b64}`;
            video.hidden = false;
            figure.hidden = false;
            if (status) status.textContent = 'Generated. The server also saves its own copy.';
            if ($('settings-panel')?.classList.contains('open')) $('settings-close')?.click();
        } catch (error) {
            if (status) status.textContent = `Generation failed: ${error.message}`;
        } finally {
            button.disabled = false;
        }
    };
})();
