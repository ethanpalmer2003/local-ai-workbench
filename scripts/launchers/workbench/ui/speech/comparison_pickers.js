/* Collapsed multi-select dropdowns for comparison choices. */
(() => {
  const view = document.documentElement?.dataset.view;
  if (view && view !== 'comparison') return;
  for (const picker of document.querySelectorAll('.comparison-picker')) {
    const select = picker.querySelector('select[multiple]');
    const toggle = picker.querySelector('.comparison-picker-toggle');
    const host = picker.querySelector('.comparison-picker-options');
    if (!select || !toggle || !host) continue;
    const title = toggle.dataset.label || toggle.textContent.trim();
    let queued = false;
    function render() {
      queued = false;
      const count = select.selectedOptions.length;
      toggle.textContent = count ? `${title} (${count})` : title;
      host.replaceChildren(
        ...[...select.options].map((option) => {
          const label = document.createElement('label');
          const box = document.createElement('input');
          box.type = 'checkbox';
          box.value = option.value;
          box.checked = option.selected;
          box.disabled = option.disabled;
          box.addEventListener('change', () => {
            option.selected = box.checked;
            select.dispatchEvent(new Event('change', { bubbles: true }));
            schedule();
          });
          label.append(box, document.createTextNode(option.textContent));
          return label;
        }),
      );
    }
    function schedule() {
      if (queued) return;
      queued = true;
      queueMicrotask(render);
    }
    const replace = select.replaceChildren.bind(select);
    select.replaceChildren = (...nodes) => {
      replace(...nodes);
      render();
    };
    select.addEventListener('change', schedule);
    toggle.addEventListener('click', () => {
      host.hidden = !host.hidden;
      toggle.setAttribute('aria-expanded', String(!host.hidden));
    });
    picker.parentElement?.querySelector('.actions button')?.addEventListener('click', schedule);
    if (typeof MutationObserver === 'function') {
      const observer = new MutationObserver(schedule);
      observer.observe(select, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] });
    }
    render();
  }
})();
