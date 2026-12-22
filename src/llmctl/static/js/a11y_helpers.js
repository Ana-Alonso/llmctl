// ── Accessibility Helpers (keyboard activation, static ARIA/label wiring) ──

function makeKeyboardActivatable(el, handler) {
  if (!el) return;
  el.setAttribute('role', 'button');
  el.tabIndex = 0;
  el.onclick = handler;
  el.onkeydown = (ev) => {
    if (ev.target !== el) return;
    if (ev.key === 'Enter' || ev.key === ' ') {
      ev.preventDefault();
      handler(ev);
    }
  };
}

function enhanceStaticA11y() {
  document.querySelectorAll('svg.ic').forEach((svg) => {
    if (!svg.hasAttribute('aria-label') && !svg.hasAttribute('role')) {
      svg.setAttribute('aria-hidden', 'true');
    }
  });
  let autoId = 0;
  document.querySelectorAll('.field').forEach((field) => {
    const lbl = field.querySelector('label:not([for])');
    const ctrl = field.querySelector('input:not([type="hidden"]), select, textarea');
    if (lbl && ctrl) {
      if (!ctrl.id) ctrl.id = `llmctlAutoField_${++autoId}`;
      lbl.setAttribute('for', ctrl.id);
    }
  });
}
