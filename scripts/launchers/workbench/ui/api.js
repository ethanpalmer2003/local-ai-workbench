/** Fetch helpers for the workbench API. On a token-gated LAN bind, a 401 asks once for the
 * workbench token (from data/.env on the PC) and retries with it stored locally. Concurrent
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
      const token = (prompt('Workbench token (WORKBENCH_TOKEN in data/.env on the PC):') ?? '').trim();
      if (token) {
        try {
          localStorage.setItem('workbench-token', token);
        } catch {
          // storage unavailable: the retry below still carries this entry's token via tokenHeaders
        }
      }
      asking = null;
      return token;
    })();
  }
  return asking;
}

async function request(path, options = {}) {
  const send = () =>
    fetch(path, {
      ...options,
      headers: { Accept: 'application/json', ...tokenHeaders(), ...(options.headers || {}) },
    });
  let response = await send();
  if (response.status === 401) {
    const token = await askToken();
    if (token) response = await send();
  }
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`${response.status} ${response.statusText}: ${text}`);
  }
  return response.json();
}

function getJson(path) {
  return request(path);
}

function postJson(path, payload) {
  return request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export const api = {
  health: () => getJson('/api/health'),
  status: () => getJson('/api/status'),
  models: () => getJson('/api/models'),
  services: () => getJson('/api/services'),
  actions: () => getJson('/api/actions'),
  runs: () => getJson('/api/runs'),
  logs: () => getJson('/api/logs'),
  logTail: (path, lines = 200) =>
    getJson(`/api/log-tail?path=${encodeURIComponent(path)}&lines=${encodeURIComponent(lines)}`),
  action: (service, action) => postJson('/api/action', { service, action }),
  startMany: (services) => postJson('/api/start-many', { services }),
};
