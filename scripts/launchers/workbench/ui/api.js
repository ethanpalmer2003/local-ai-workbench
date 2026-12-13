/** Fetch helpers for the workbench API. On a token-gated LAN bind, a 401 asks once for the
 * workbench token (from the token file on the PC) and retries with it stored locally. */

function tokenHeaders() {
  const token = localStorage.getItem('workbench-token');
  return token ? { 'X-Workbench-Token': token } : {};
}

async function request(path, options = {}) {
  const send = () =>
    fetch(path, {
      ...options,
      headers: { Accept: 'application/json', ...tokenHeaders(), ...(options.headers || {}) },
    });
  let response = await send();
  if (response.status === 401) {
    const token = prompt('Workbench token (the token file printed at server startup):');
    if (token) {
      localStorage.setItem('workbench-token', token);
      response = await send();
    }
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
