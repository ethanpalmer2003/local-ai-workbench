/** Fetch helpers for the workbench API. On a token-gated LAN bind, a 401 asks once for the
 * workbench token (from the env file on the PC) and retries with it stored locally. Concurrent
 * 401s share the single prompt instead of stacking dialogs. */

function storedToken() {
  try {
    return localStorage.getItem('workbench-token') ?? '';
  } catch {
    return '';
  }
}

function tokenHeaders() {
  const token = storedToken().trim();
  return token ? { 'X-Workbench-Token': token } : {};
}

let asking = null;

async function askToken() {
  if (!asking) {
    asking = (async () => {
      const token = (prompt('Workbench token (WORKBENCH_TOKEN on the PC):') ?? '').trim();
      asking = null;
      if (!token) return '';
      try {
        localStorage.setItem('workbench-token', token);
      } catch {
        // storage unavailable: the retry below still carries this entry's token via tokenHeaders
      }
      // Exchange for the HttpOnly cookie so top-level gateway navigation authenticates too.
      const login = await fetch('/api/token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token }),
      }).catch(() => null);
      return login && login.ok ? token : '';
    })();
  }
  return asking;
}

const cache = new Map();

/** @param {string} path @param {RequestInit & { silent401?: boolean, fresh?: boolean }} [options] */
async function request(path, options = {}) {
  const { silent401 = false, fresh = false, ...fetchOptions } = options;
  const isGet = !fetchOptions.method || fetchOptions.method === 'GET';
  const hit = isGet && !fresh ? cache.get(path) : null;
  if (hit) return hit.data;
  const send = () =>
    fetch(path, {
      ...fetchOptions,
      headers: {
        Accept: 'application/json',
        ...(hit?.etag ? { 'If-None-Match': hit.etag } : {}),
        ...tokenHeaders(),
        ...(fetchOptions.headers || {}),
      },
    });
  let response = await send();
  if (response.status === 401 && !silent401) {
    const token = await askToken();
    if (token) response = await send();
  }
  if (response.status === 304 && hit?.etag) {
    hit.at = Date.now();
    return hit.data;
  }
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`${response.status} ${response.statusText}: ${text}`);
  }
  const data = await response.json();
  if (isGet && !fresh) {
    cache.set(path, { data });
  } else if (!isGet) {
    cache.clear();
  }
  return data;
}

function getJson(path, options) {
  return request(path, options);
}

function postJson(path, payload, signal) {
  return request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    ...(signal ? { signal } : {}),
  });
}

async function blobUrl(path) {
  const send = () => fetch(path, { headers: { Accept: 'image/*', ...tokenHeaders() } });
  let response = await send();
  if (response.status === 401) {
    const token = await askToken();
    if (token) response = await send();
  }
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}: ${await response.text()}`);
  return URL.createObjectURL(await response.blob());
}

async function postBytes(path, file) {
  const send = () =>
    fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': file.type || 'application/octet-stream', ...tokenHeaders() },
      body: file,
    });
  let response = await send();
  if (response.status === 401) {
    const token = await askToken();
    if (token) response = await send();
  }
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}: ${await response.text()}`);
  return response.json();
}

export const api = {
  refresh: () => {
    cache.clear();
  },
  health: () => getJson('/api/health'),
  ui: () => getJson('/api/ui'),
  taxonomy: () => getJson('/api/taxonomy'),
  status: (options) => getJson('/api/status', options),
  models: () => getJson('/api/models'),
  vramMeasurements: () => getJson('/api/vram-measurements'),
  llmTestData: () => getJson('/api/llm-test-data'),
  engines: () => getJson('/api/engines'),
  services: () => getJson('/api/services'),
  harnesses: () => getJson('/api/harnesses'),
  subUsage: () => getJson('/api/sub-usage'),
  memoryUsage: () => getJson('/api/memory-consumers', { fresh: true }),
  actions: () => getJson('/api/actions'),
  runs: (filters = {}) => {
    const params = new URLSearchParams();
    if (filters.view) params.set('view', filters.view);
    if (filters.content?.length) params.set('content', filters.content.join(','));
    if (filters.media?.length) params.set('media', filters.media.join(','));
    const query = params.toString();
    return getJson(query ? `/api/runs?${query}` : '/api/runs');
  },
  logs: () => getJson('/api/logs'),
  docs: () => getJson('/api/docs'),
  review: () => getJson('/api/review'),
  outputImages: (folder = '') =>
    getJson(folder ? `/api/output-images?folder=${encodeURIComponent(folder)}` : '/api/output-images'),
  outputImageInfo: (path) => getJson(`/api/output-image-info?path=${encodeURIComponent(path)}`),
  outputImageUrl: (path) => blobUrl(`/api/output-image?path=${encodeURIComponent(path)}`),
  imageFileInfo: (file) => postBytes('/api/image-file-info', file),
  generateImage: (payload, signal) => postJson('/api/generate-image', payload, signal),
  logTail: (path, lines = 200) =>
    getJson(`/api/log-tail?path=${encodeURIComponent(path)}&lines=${encodeURIComponent(lines)}`),
  action: (service, action, extra = {}) => postJson('/api/action', { service, action, ...extra }),
  setMemoryUnit: (unit) => postJson('/api/memory-unit', { unit }),
  harnessAction: (harness, action) => postJson('/api/harness', { harness, action }),
  startMany: (services) => postJson('/api/start-many', { services }),
  speechModels: () => getJson('/api/speech-models'),
  speechSelect: async (choices) => {
    const routes = (await getJson('/api/ui')).routes || {};
    return postJson(`${routes.practice}/models`, choices);
  },
  speechLifecycle: () => getJson('/api/speech-lifecycle'),
  speechStage: (stage, mode) => postJson('/api/speech-stage', { stage, mode }),
  speechPriorityOrder: (order) => postJson('/api/speech-stage', { order }),
  speechCombination: (combination) => postJson('/api/speech-combination', { combination }),
  speechLoadCombination: (combination) => postJson('/api/speech-load-combination', { combination }),
  speechDefault: () => postJson('/api/speech-default', {}),
  setToken: async (raw) => {
    const token = String(raw ?? '').trim();
    if (!token) throw new Error('Token is required');
    const login = await fetch('/api/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    });
    if (!login.ok) {
      const detail = await login.text();
      throw new Error(`${login.status} ${login.statusText}: ${detail}`);
    }
    try {
      localStorage.setItem('workbench-token', token);
    } catch {
      // storage unavailable: the cookie still authenticates this browser
    }
    cache.clear();
    return true;
  },
  clearToken: async () => {
    try {
      localStorage.removeItem('workbench-token');
    } catch {
      // storage unavailable: nothing was persisted before the request
    }
    cache.clear();
    await postJson('/api/token/clear', {});
  },
};
