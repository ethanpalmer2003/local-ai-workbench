/** Fetch helpers for the workbench API. */

async function getJson(path) {
  const response = await fetch(path, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`${response.status} ${response.statusText}: ${text}`);
  }
  return response.json();
}

async function postJson(path, payload) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`${response.status} ${response.statusText}: ${text}`);
  }
  return response.json();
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
