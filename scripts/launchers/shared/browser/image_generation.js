/* Image generation for the shared workspace. Empty fields are omitted, so the sd.cpp proxy fills its defaults. */
(() => {
    const $ = id => document.getElementById(id);
    const button = $('image-generate');
    if (!button) return;
    button.onclick = async () => {
        const figure = $('image-result-figure'), image = $('image-result'), status = $('image-result-status');
        const payload = {prompt: $('image-prompt').value.trim(), response_format: 'b64_json'};
        for (const [id, key] of [['image-width', 'width'], ['image-height', 'height'], ['image-steps', 'steps'],
            ['image-cfg', 'cfg_scale'], ['image-seed', 'seed']]) {
            const value = $(id).value.trim();
            if (value !== '') payload[key] = Number(value);
        }
        button.disabled = true;
        if (status) status.textContent = 'Generating image...';
        try {
            const response = await SpeechTools.checked(await fetch('/v1/images/generations', {
                method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
            }));
            const data = (await response.json()).data?.[0];
            if (!data?.b64_json) throw new Error('The image service returned no image.');
            image.src = `data:image/png;base64,${data.b64_json}`;
            figure.hidden = false;
            if (status) status.textContent = 'Image generated. The server also saves its own copy.';
            if ($('settings-panel')?.classList.contains('open')) $('settings-close')?.click();
        } catch (error) {
            if (status) status.textContent = `Image failed: ${error.message}`;
        } finally {
            button.disabled = false;
        }
    };
})();
