/* Image generation for the shared workspace. Empty fields are omitted, so each backend fills its defaults. */
(() => {
  const $ = (id) => document.getElementById(id);
  const IMAGE_KEY = 'workbench-image-on-demand';
  const imageEnabled = () => {
    const stages = globalThis.SpeechLifecycle?.snapshot?.()?.stages;
    if (stages) return Boolean(stages.image && (stages.image.mode || 'load_on_first') !== 'unloaded');
    try {
      return globalThis.localStorage?.getItem(IMAGE_KEY) !== '0';
    } catch {
      return true;
    }
  };
  async function generateImage({ signal, prompt: promptOverride, loras = [], onImage, initImage = '', strength } = {}) {
    const backend = $('image-backend')?.value || 'sdcpp';
    const numbers = {};
    for (const [id, key] of [
      ['image-width', 'width'],
      ['image-height', 'height'],
      ['image-steps', 'steps'],
      ['image-cfg', 'cfg_scale'],
      ['image-seed', 'seed'],
    ]) {
      const element = $(id);
      const value = element ? String(element.value).trim() : '';
      if (value !== '') numbers[key] = Number(value);
    }
    const prompt = promptOverride !== undefined ? String(promptOverride) : String($('box')?.value || '').trim();
    const selectedLoras = Array.isArray(loras) ? loras.filter((row) => row && typeof row === 'object') : [];
    let result, src;
    if (backend === 'sdcpp') {
      const payload = { prompt, response_format: 'b64_json', ...numbers };
      if (selectedLoras.length) payload.loras = selectedLoras;
      if (initImage) {
        payload.init_image = initImage;
        payload.strength = strength === undefined ? 0.75 : strength;
      }
      const response = await SpeechTools.checked(
        await fetch('/v1/images/generations', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal,
        }),
      );
      result = (await response.json()).data?.[0];
      if (!result?.b64_json) throw new Error('Image service returned no image');
      src = `data:image/png;base64,${result.b64_json}`;
    } else {
      const payload = {
        backend,
        prompt,
        width: numbers.width,
        height: numbers.height,
        steps: numbers.steps,
        cfg_scale: numbers.cfg_scale,
        seed: numbers.seed,
      };
      if (selectedLoras.length) payload.loras = selectedLoras;
      if (initImage) {
        payload.init_image = initImage;
        payload.strength = strength === undefined ? 0.75 : strength;
      }
      Object.keys(payload).forEach((key) => {
        if (payload[key] === undefined) delete payload[key];
      });
      const response = await SpeechTools.checked(
        await fetch('/workspace/generate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal,
        }),
      );
      result = (await response.json()).image;
      if (!result?.b64) throw new Error('ComfyUI returned no image');
      src = `data:${result.mime || 'image/png'};base64,${result.b64}`;
    }
    onImage?.(src);
    return result;
  }
  const media = globalThis.SpeechMedia || (globalThis.SpeechMedia = {});
  media.generateImage = generateImage;
  media.imageEnabled = imageEnabled;
})();
