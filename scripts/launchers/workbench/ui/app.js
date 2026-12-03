import { api } from './api.js';
import * as benchmarks from './views/benchmarks.js';
import * as images from './views/images.js';
import * as logs from './views/logs.js';
import * as models from './views/models.js';
import * as overview from './views/overview.js';
import * as services from './views/services.js';
import * as speech from './views/speech.js';

const views = { overview, models, services, speech, images, benchmarks, logs };
const tabs = [...document.querySelectorAll('#tabs button')];
const view = document.getElementById('view');
const connection = document.getElementById('connection');
const refresh = document.getElementById('refresh');

function currentView() {
  const name = location.hash.replace('#', '') || 'overview';
  return name in views ? name : 'overview';
}

function selectTab(name) {
  for (const tab of tabs) tab.setAttribute('aria-selected', String(tab.dataset.view === name));
}

async function render(name = currentView()) {
  selectTab(name);
  view.replaceChildren();
  await views[name].render(view);
}

async function refreshConnection() {
  try {
    await api.status();
    connection.textContent = 'connected';
    connection.dataset.tone = 'success';
  } catch (error) {
    connection.textContent = 'offline';
    connection.dataset.tone = 'error';
    connection.title = error instanceof Error ? error.message : String(error);
  }
}

for (const tab of tabs) {
  tab.addEventListener('click', () => {
    location.hash = tab.dataset.view;
  });
}
refresh.addEventListener('click', () => {
  void render();
  void refreshConnection();
});
window.addEventListener('hashchange', () => void render());

void render();
void refreshConnection();
setInterval(refreshConnection, 10000);
