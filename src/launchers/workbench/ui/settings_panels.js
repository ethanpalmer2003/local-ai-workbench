/** Settings side panels and embedded frames for the workbench. */

import { api } from './api.js';
import { el } from './components.js';
import * as memoryView from './views/memory.js';
import * as subusageView from './views/nonlocal.js';

export function createPanels({ getUiMetadata, initStageSwitches }) {
  const embeds = [];
  function syncPanelScrollLock() {
    document.documentElement.classList.toggle(
      'panel-open',
      embeds.some((embed) => embed.opened),
    );
  }

  function setOpen(panelElement, toggleElement, open) {
    panelElement.setAttribute('aria-hidden', String(!open));
    toggleElement.setAttribute('aria-expanded', String(open));
  }

  function closeAll() {
    for (const embed of embeds) {
      embed.opened = false;
      setOpen(embed.panel, embed.toggle, false);
    }
    syncPanelScrollLock();
    const backdrop = document.getElementById('settings-backdrop');
    if (backdrop) backdrop.hidden = true;
  }

  async function openEmbed(embed) {
    for (const other of embeds) {
      other.opened = false;
      setOpen(other.panel, other.toggle, false);
    }
    embed.opened = true;
    setOpen(embed.panel, embed.toggle, true);
    syncPanelScrollLock();
    const backdrop = document.getElementById('settings-backdrop');
    if (backdrop) backdrop.hidden = false;
    if (embed.renderer) {
      await embed.renderer(embed.body, embed.id, '');
      return;
    }
    if (embed.frame) return;
    const loading = el('p', { class: 'muted', text: 'Loading...' });
    embed.body.replaceChildren(loading);
    try {
      const ui = getUiMetadata() || (await api.ui());
      const routeKey = embed.routeKey || (ui.header_sliders || []).find((row) => row.id === embed.id)?.route_key || '';
      embed.frame = document.createElement('iframe');
      embed.frame.className = 'settings-embed-frame';
      embed.frame.title = ui.routes[routeKey];
      embed.frame.addEventListener('load', () => {
        loading.remove();
        const fit = () => {
          const content = embed.frame?.contentDocument;
          if (!content) return;
          const height = Math.max(content.body?.scrollHeight || 0, content.documentElement?.scrollHeight || 0);
          if (height) embed.frame.style.height = `${height}px`;
        };
        const content = embed.frame?.contentDocument;
        if (content) {
          fit();
          content.addEventListener(
            'wheel',
            (event) => {
              embed.panel.scrollBy({ top: event.deltaY, left: event.deltaX });
              event.preventDefault();
            },
            { passive: false },
          );
          if (typeof ResizeObserver !== 'undefined') {
            const observer = new ResizeObserver(fit);
            observer.observe(content.documentElement);
            if (content.body) observer.observe(content.body);
          }
        }
      });
      embed.frame.src = ui.routes[routeKey];
      embed.body.replaceChildren(loading, embed.frame);
    } catch (error) {
      embed.body.replaceChildren(el('p', { class: 'muted', text: String(error.message || error) }));
    }
  }

  function init() {
    const backdrop = document.getElementById('settings-backdrop');
    const definitions = [
      { id: 'subusage', routeKey: '', renderer: subusageView.render },
      { id: 'model-settings', routeKey: '', renderer: null },
      { id: 'memory', routeKey: '', renderer: memoryView.render },
    ];
    for (const options of definitions) {
      const embed = {
        id: options.id,
        panel: document.getElementById(`${options.id}-panel`),
        body: document.getElementById(`${options.id}-body`),
        toggle: document.getElementById(`${options.id}-toggle`),
        routeKey: options.routeKey,
        renderer: options.renderer,
        opened: false,
        frame: null,
      };
      embeds.push(embed);
      embed.toggle.addEventListener('click', () => {
        if (embed.opened) closeAll();
        else void openEmbed(embed);
      });
      document.getElementById(`${options.id}-close`).addEventListener('click', closeAll);
    }
    backdrop?.addEventListener('click', closeAll);
    initStageSwitches();
  }
  return init;
}
