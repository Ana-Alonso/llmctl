// ── Self-Updater & Hybrid Node SSH Propagation ──────────────────────────────
async function checkLlmctlUpdates() {
  const badge = $('updateStatusBadge');
  const box = $('updateResultBox');
  if (badge) badge.textContent = 'Comprobando...';
  try {
    const r = await fetch('/api/update/check');
    const d = await r.json();
    if (!r.ok) {
      if (badge) badge.textContent = 'Error al comprobar';
      return showToast(d.error || 'No se pudo comprobar actualizaciones', 'err');
    }
    if (badge) {
      badge.className = `tag-soft ${d.update_available ? 'warn' : 'ok'}`;
      badge.textContent = d.update_available
        ? `Nueva v${d.latest_version} (actual v${d.current_version})`
        : `Al día (v${d.current_version})`;
    }
    if (box) {
      box.style.display = 'block';
      const readyNodes = Number(d.nodes_with_ssh || 0) + Number(d.nodes_auto_sync || 0);
      const sshNote = d.nodes_total > 0
        ? ` · Nodos actualizables (SSH/auto-sync): ${readyNodes}/${d.nodes_total}.`
        : '';
      box.innerHTML = d.update_available
        ? `Disponible <strong>v${escHtml(d.latest_version)}</strong>${d.release_url && /^https?:\/\//i.test(String(d.release_url).trim()) ? ` (<a href="${safeUrl(d.release_url)}" target="_blank" rel="noopener noreferrer">ver release</a>)` : ''}${escHtml(sshNote)}`
        : `Tu instalación ya está en la última versión <strong>v${escHtml(d.current_version)}</strong>${escHtml(sshNote)}`;
    }
  } catch (_) {
    if (badge) badge.textContent = 'Sin conexión';
    showToast('Error de red al comprobar actualizaciones', 'err');
  }
}

async function runLlmctlUpdate(scope) {
  const label = scope === 'nodes'
    ? '¿Propagar la última versión de llmctl a todos tus nodos híbridos activos (por SSH o vía auto-sync)?'
    : '¿Actualizar llmctl en este equipo y reiniciar el servicio?';
  if (!(await uiConfirm(label, { title: 'Actualizar llmctl', confirmLabel: 'Actualizar' }))) return;
  const box = $('updateResultBox');
  if (box) {
    box.style.display = 'block';
    box.textContent = scope === 'nodes'
      ? 'Propagando actualización a los nodos (SSH / auto-sync)...'
      : 'Actualizando llmctl en este equipo...';
  }
  try {
    const r = await fetch('/api/update/apply', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope, restart: true }),
    });
    const d = await r.json();
    const lines = [];
    if (d.local) {
      const restartLbl = d.restart_scheduled
        ? ' (reiniciando servicio en segundo plano...)'
        : (d.local.restarted ? ' (reiniciado)' : '');
      lines.push(d.local.ok
        ? `Local (${d.local.method}): v${d.local.previous_version} → v${d.local.new_version}${restartLbl}`
        : `Local ERROR: ${d.local.error || d.local.output || 'fallo'}`);
    }
    if (Array.isArray(d.nodes) && d.nodes.length) {
      for (const n of d.nodes) {
        const icon = n.ok ? '✅' : (n.status === 'no_ssh' ? 'ℹ️' : '⚠️');
        lines.push(`${icon} ${n.node_name} (@${n.slug}): [${n.status}] ${n.detail || ''}`);
      }
    } else if (scope === 'nodes') {
      lines.push('No hay nodos híbridos activos registrados.');
    }
    if (box) box.innerHTML = lines.map(l => `<div>${escHtml(l)}</div>`).join('');
    showToast(
      d.restart_scheduled
        ? 'Actualización aplicada. Reiniciando servicio; la interfaz reconectará en unos segundos...'
        : (d.ok ? 'Actualización completada' : 'Actualización finalizada con avisos'),
      d.ok ? 'ok' : 'warn'
    );
    if (d.restart_scheduled) {
      setTimeout(() => { checkLlmctlUpdates().catch(() => {}); }, 5000);
    }
  } catch (_) {
    showToast('Error ejecutando la actualización', 'err');
  }
}

if ($('checkUpdateBtn')) $('checkUpdateBtn').onclick = () => checkLlmctlUpdates();
if ($('applyLocalUpdateBtn')) $('applyLocalUpdateBtn').onclick = () => runLlmctlUpdate('local');
if ($('applyNodesUpdateBtn')) $('applyNodesUpdateBtn').onclick = () => runLlmctlUpdate('nodes');
if ($('propagateUpdateBtn')) $('propagateUpdateBtn').onclick = () => runLlmctlUpdate('nodes');

// ── Embedded Conversational Scheduled-Task Builder ("Crear tarea chateando") ─
let schedChatMessages = [];
let schedChatBusy = false;

function renderSchedChatLog() {
  const box = $('schedChatLog');
  if (!box) return;
  box.innerHTML = '';
  for (const m of schedChatMessages) {
    const row = document.createElement('div');
    row.style.cssText = m.role === 'user'
      ? 'align-self:flex-end;background:var(--accent-soft, rgba(99,102,241,0.16));border:1px solid var(--border);border-radius:10px;padding:8px 11px;font-size:12.5px;max-width:85%;white-space:pre-wrap;'
      : 'align-self:flex-start;background:var(--bg-surface);border:1px solid var(--border);border-radius:10px;padding:8px 11px;font-size:12.5px;max-width:92%;';
    if (m.role === 'user') row.textContent = m.content;
    else row.innerHTML = renderMarkdown(splitThinkBlocks(m.content || '').body || m.content || '...');
    box.appendChild(row);
  }
  box.scrollTop = box.scrollHeight;
}

async function sendSchedChatMessage() {
  if (schedChatBusy) return;
  const inp = $('schedChatInput');
  if (!inp) return;
  const text = inp.value.trim();
  if (!text) return;
  const model = state.selectedModel || (state.cfg && state.cfg.default_model) || ((state.cfg && state.cfg.models && state.cfg.models[0]) ? state.cfg.models[0].alias : '');
  if (!model) return showToast('Selecciona o añade un modelo primero', 'err');

  inp.value = '';
  state.selectedModel = model;
  resetToEmptyState({ keepProject: false });
  state.pendingAssistantMode = 'schedule_builder';
  showToast('Abriendo nueva conversación para crear tu tarea programada...', 'ok');
  await sendChat(text);
  await loadSchedules();
}

if ($('schedChatSendBtn')) $('schedChatSendBtn').onclick = () => sendSchedChatMessage();
if ($('schedChatResetBtn')) {
  $('schedChatResetBtn').onclick = () => {
    schedChatMessages = [];
    renderSchedChatLog();
  };
}
if ($('schedChatInput')) {
  $('schedChatInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendSchedChatMessage();
    }
  });
}
