// ── Central Server Console (Dashboard, Alerts, Backups, Node Tokens, Projects & Conversations) ─
function fmtBytesShort(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function syncCentralNavCounts() {
  const copyTextVal = (srcId, dstId) => {
    const s = $(srcId);
    const d = $(dstId);
    if (s && d) {
      d.textContent = s.textContent;
      d.classList.toggle('ok', s.classList.contains('ok'));
    }
  };
  copyTextVal('usersNavCount', 'cNavUsersCount');
  copyTextVal('schedCount', 'cNavSchedCount');
  copyTextVal('notifNavStatus', 'cNavNotifStatus');
  copyTextVal('memoryCount', 'cNavMemCount');
  copyTextVal('projCount', 'cNavProjCount');
  copyTextVal('convCount', 'cNavConvCount');
  copyTextVal('modelsNavCount', 'cNavModelsCount');
  copyTextVal('nodesCount', 'cNavNodesCount');
  copyTextVal('mcpCount', 'cNavMcpsCount');
  if ($('cNavUserGroupLbl') && state.activeUser) {
    $('cNavUserGroupLbl').textContent = `Espacio · @${state.activeUser.username || state.activeUser.id}`;
  }
}

function applyDeviceRoleUI() {
  const isCentral = state.deviceRole !== 'node';
  document.body.classList.toggle('role-central', isCentral);
  document.body.classList.toggle('role-node', !isCentral);

  const sel = $('centralGlobalUserSelect');
  if (sel && state.users && state.users.length) {
    const activeId = (state.activeUser && state.activeUser.id) || 'default';
    sel.innerHTML = state.users.map(u => {
      const lbl = `${u.display_name || u.username} (@${u.username || u.id})`;
      return `<option value="${escHtml(u.id)}">${escHtml(lbl)}</option>`;
    }).join('');
    sel.value = activeId;
  }
  if ($('centralDashActiveUserPill') && state.activeUser) {
    $('centralDashActiveUserPill').textContent = `Usuario activo: ${state.activeUser.display_name || state.activeUser.username}`;
  }
  if ($('privCentralBackupBtn')) {
    const isAdmin = !state.activeUser || state.activeUser.role === 'admin';
    $('privCentralBackupBtn').style.display = (isCentral && isAdmin) ? 'inline-flex' : 'none';
  }
  if ($('nodeTokensCard')) {
    $('nodeTokensCard').style.display = isCentral ? 'block' : 'none';
  }
  syncCentralNavCounts();
  renderNodeTokensList();

  if (isCentral && !state.centralInitialLanded) {
    state.centralInitialLanded = true;
    if (state.activeView === 'chat' && (!state.messages || !state.messages.length)) {
      switchView('central');
    }
  }
}

function renderCentralScopeRibbons() {
  const ribbons = document.querySelectorAll('[data-scope-ribbon]');
  if (!ribbons.length) return;
  const activeU = state.activeUser || { id: 'default', username: 'principal', display_name: 'Usuario principal' };
  const usersOpts = (state.users || [activeU]).map(u => {
    const sel = u.id === activeU.id ? 'selected' : '';
    return `<option value="${escHtml(u.id)}" ${sel}>${escHtml(u.display_name || u.username)} (@${escHtml(u.username || u.id)})</option>`;
  }).join('');

  for (const bar of ribbons) {
    bar.innerHTML = `
      <div class="central-scope-bar-left">
        <span class="status-dot loaded"></span>
        <span>Espacio activo: <strong>${escHtml(activeU.display_name || activeU.username)}</strong> <code>@${escHtml(activeU.username || activeU.id)}</code></span>
      </div>
      <div class="central-scope-bar-right">
        <label style="font-size:11.5px;color:var(--text-soft);">Cambiar usuario:</label>
        <select class="clean-select scope-ribbon-select" aria-label="Cambiar usuario activo">${usersOpts}</select>
      </div>`;
    const rSel = bar.querySelector('.scope-ribbon-select');
    if (rSel) {
      rSel.onchange = (e) => switchUserContext(e.target.value, { stayOnCurrentView: true });
    }
  }
}

async function switchUserContext(targetUid, opts = {}) {
  const stayOnCurrentView = opts.stayOnCurrentView !== false;
  const targetView = opts.targetView || (stayOnCurrentView ? state.activeView : 'central');
  const currentId = (state.activeUser && state.activeUser.id) || 'default';
  if (targetUid && targetUid !== currentId) {
    const r = await fetch('/api/users/switch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_id: targetUid }),
    });
    if (!r.ok) {
      const errD = await r.json().catch(() => ({}));
      return showToast(errD.error || 'No se pudo cambiar de usuario', 'err');
    }
    const d = await r.json().catch(() => ({}));
    const lbl = (d.active_user && (d.active_user.display_name || d.active_user.username)) || targetUid;
    showToast(`Espacio cambiado a ${lbl}`, 'ok');
    cancelActiveGeneration();
    state.selectedModel = '';
    state.activeProjectId = '';
    state.currentConvId = null;
    state.currentConvMeta = null;
    state.messages = [];
    state.projectConvsCache = {};
    state.openProjectFolders = {};
    if (state.notifEs) {
      try { state.notifEs.close(); } catch (_) {}
      state.notifEs = null;
    }
    connectNotificationStream();
    await Promise.all([
      loadUsers(),
      refreshConfigOnly(),
      loadProjects(),
      loadConversations(),
      loadHistory(),
      loadCustomCommands(),
      loadCustomCommandsAndSkills(),
      loadSchedules(),
      loadMcps(),
      loadNodes(),
      loadMemory(),
      loadNotifications(),
      loadPrivacy(),
      loadManagedModels(),
    ]);
  }
  if (targetView) {
    if (targetView === 'project') {
      state.activeProjectId = '';
      if ($('projCreateCard')) $('projCreateCard').style.display = 'none';
      if ($('projDetailArea')) $('projDetailArea').style.display = 'none';
    }
    switchView(targetView);
  }
  if (state.deviceRole !== 'node') {
    loadCentralOverview();
  }
}

function downloadCentralFullBackup() {
  window.location.href = '/api/central/backup';
  showToast('Generando backup completo del servidor (.zip)...', 'ok');
}

function renderNodeTokensList() {
  const box = $('nodeTokensList');
  if (!box) return;
  const activeU = state.activeUser;
  const tokens = (activeU && Array.isArray(activeU.node_tokens)) ? activeU.node_tokens : [];
  box.innerHTML = '';
  if (!tokens.length) {
    box.innerHTML = '<div style="font-size:12px;color:var(--muted);">No hay tokens de nodo creados para este usuario. Genera uno para vincular nodos sin compartir la clave maestra.</div>';
    return;
  }
  for (const tk of tokens) {
    const row = document.createElement('div');
    row.className = 'priv-row';
    row.innerHTML = `
      <div>
        <div style="font-size:13px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span>${escHtml(tk.label || 'Nodo')}</span>
          <code style="font-size:11.5px;">${escHtml(tk.prefix || '')}…</code>
        </div>
        <div style="font-size:11.5px;color:var(--muted);margin-top:2px;">
          Creado: ${escHtml(tk.created_at || '-')} ${tk.last_used_at ? `· Último uso: ${escHtml(tk.last_used_at)}` : '· Sin uso aún'}
        </div>
      </div>
      <button type="button" class="btn btn-sm btn-danger revoke-nt-btn">${ICONS.trash}<span>Revocar</span></button>`;
    row.querySelector('.revoke-nt-btn').onclick = async () => {
      if (!await uiConfirm(`¿Revocar el token «${tk.label || tk.prefix}»? El nodo dejará de sincronizar hasta que actualices su clave.`, { title: 'Revocar token de nodo', confirmLabel: 'Revocar', danger: true })) return;
      const r = await fetch(`/api/users/node-tokens/${encodeURIComponent(tk.id)}`, { method: 'DELETE' });
      if (!r.ok) return showToast('No se pudo revocar el token', 'err');
      showToast('Token de nodo revocado', 'ok');
      await loadUsers();
    };
    box.appendChild(row);
  }
}

async function loadCentralOverview() {
  try {
    const r = await fetch('/api/central/overview');
    if (!r.ok) return;
    const d = await r.json();
    state.centralOverview = d;
    if ($('centralVerTag') && d.server_version) {
      $('centralVerTag').textContent = `v${d.server_version}`;
    }
    renderCentralDashboard(d);
    syncCentralNavCounts();
  } catch (_) {}
}

function renderCentralDashboard(d) {
  if (!d) return;
  const tot = d.totals || {};
  const sch = d.schedules || {};
  const mod = d.models || {};
  const nds = d.nodes || {};
  const alerts = Array.isArray(d.alerts) ? d.alerts : [];

  const alertsBox = $('centralAlertsBox');
  if (alertsBox) {
    if (!alerts.length) {
      alertsBox.style.display = 'none';
      alertsBox.innerHTML = '';
    } else {
      alertsBox.style.display = 'flex';
      alertsBox.innerHTML = '';
      for (const a of alerts) {
        const row = document.createElement('div');
        row.className = `central-alert-row level-${a.level === 'err' ? 'err' : 'warn'}`;
        row.innerHTML = `
          <div>
            <strong>${escHtml(a.title || 'Aviso')}</strong>
            <span>${escHtml(a.detail || '')}</span>
          </div>
          ${a.view ? `<button type="button" class="btn btn-sm" data-alert-view="${escHtml(a.view)}">Revisar</button>` : ''}`;
        const btn = row.querySelector('[data-alert-view]');
        if (btn) btn.onclick = () => switchView(btn.dataset.alertView);
        alertsBox.appendChild(row);
      }
    }
  }

  if ($('ckpiUsers')) $('ckpiUsers').textContent = String(tot.users || 1);
  if ($('ckpiUsersSub')) {
    const au = (d.users || []).find(u => u.id === d.active_user_id);
    $('ckpiUsersSub').textContent = au ? `Activo: ${au.display_name || au.username}` : 'Espacios aislados';
  }
  if ($('ckpiTasks')) $('ckpiTasks').textContent = String(sch.total || 0);
  if ($('ckpiTasksSub')) $('ckpiTasksSub').textContent = `${sch.global_total || 0} globales · ${sch.user_total || 0} por usuario`;
  if ($('ckpiModels')) $('ckpiModels').textContent = `${mod.loaded || 0}/${mod.total || 0}`;
  if ($('ckpiModelsSub')) {
    const gpu = mod.gpu || {};
    $('ckpiModelsSub').textContent = (gpu.vram_total_gb > 0 && gpu.vram_used_gb != null)
      ? `VRAM ${gpu.vram_used_gb}/${gpu.vram_total_gb} GB`
      : `Límite paralelo: ${mod.models_max || 1}`;
  }
  if ($('ckpiNodes')) $('ckpiNodes').textContent = `${nds.online || 0}/${nds.total || 0}`;
  if ($('ckpiNodesSub')) $('ckpiNodesSub').textContent = nds.total ? `${nds.online || 0} online` : 'Sin nodos hijos';
  if ($('ckpiContext')) $('ckpiContext').textContent = String((tot.conversations || 0) + (tot.projects || 0));
  if ($('ckpiContextSub')) $('ckpiContextSub').textContent = `${tot.conversations || 0} chats · ${tot.projects || 0} proy · ${tot.memory_facts || 0} mem`;
  if ($('ckpiStorage')) $('ckpiStorage').textContent = fmtBytesShort(tot.storage_bytes || 0);

  if ($('cdeckUsers')) $('cdeckUsers').textContent = String(tot.users || 1);
  if ($('cdeckTasks')) $('cdeckTasks').textContent = `${sch.total || 0} (${sch.global_total || 0} global)`;
  if ($('cdeckMemory')) $('cdeckMemory').textContent = `${tot.memory_facts || 0} recuerdos`;
  if ($('cdeckConvs')) $('cdeckConvs').textContent = `${tot.conversations || 0} chats`;
  if ($('cdeckProjs')) $('cdeckProjs').textContent = `${tot.projects || 0} proyectos`;
  if ($('cdeckModels')) $('cdeckModels').textContent = `${mod.loaded || 0}/${mod.total || 0}`;
  if ($('cdeckNodes')) $('cdeckNodes').textContent = `${nds.online || 0}/${nds.total || 0}`;
  if ($('cdeckData')) $('cdeckData').textContent = fmtBytesShort(tot.storage_bytes || 0);

  const matrix = $('centralUsersMatrix');
  if (!matrix) return;
  matrix.innerHTML = '';
  for (const u of (d.users || [])) {
    const isAct = u.id === d.active_user_id;
    const st = u.stats || {};
    const nf = u.notifications || {};
    const initials = String(u.display_name || u.username || 'U').trim().slice(0, 2);
    const row = document.createElement('div');
    row.className = `cmatrix-row ${isAct ? 'is-active' : ''}`;
    row.innerHTML = `
      <div class="cmatrix-top">
        <div class="cmatrix-ident">
          <div class="user-avatar">${escHtml(initials)}</div>
          <div>
            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
              <strong>${escHtml(u.display_name || u.username)}</strong>
              <span class="tool-badge">@${escHtml(u.username || u.id)}</span>
              <span class="tag-soft ${u.role === 'admin' ? 'ok' : ''}">${u.role === 'admin' ? 'Admin' : 'Miembro'}</span>
              ${u.has_password ? '<span class="tag-soft ok">Clave propia</span>' : ''}
              ${isAct ? '<span class="tag-soft ok">Activo</span>' : ''}
            </div>
          </div>
        </div>
        <div class="cmatrix-notifs">
          <span class="tag-soft ${nf.browser_push_enabled ? 'ok' : ''}" title="Avisos en la Web UI">App ${nf.browser_push_enabled ? 'ON' : 'OFF'}</span>
          <span class="tag-soft ${nf.telegram_enabled ? 'ok' : ''}" title="Bot de Telegram del usuario">TG ${nf.telegram_enabled ? 'ON' : 'OFF'}</span>
          <span class="tag-soft ${nf.discord_enabled ? 'ok' : ''}" title="Webhook de Discord del usuario">Discord ${nf.discord_enabled ? 'ON' : 'OFF'}</span>
        </div>
      </div>
      <div class="cmatrix-actions">
        <button type="button" class="cmatrix-jump" data-u="${escHtml(u.id)}" data-v="scheduled">Tareas <strong>${st.schedules || 0}</strong></button>
        <button type="button" class="cmatrix-jump" data-u="${escHtml(u.id)}" data-v="notifications">Notificaciones</button>
        <button type="button" class="cmatrix-jump" data-u="${escHtml(u.id)}" data-v="memory">Memorias <strong>${st.memory_facts || 0}</strong></button>
        <button type="button" class="cmatrix-jump" data-u="${escHtml(u.id)}" data-v="conversations">Chats <strong>${st.conversations || 0}</strong></button>
        <button type="button" class="cmatrix-jump" data-u="${escHtml(u.id)}" data-v="project">Proyectos <strong>${st.projects || 0}</strong></button>
        <button type="button" class="cmatrix-jump" data-u="${escHtml(u.id)}" data-v="nodes">Nodos <strong>${st.nodes || 0}</strong></button>
        <button type="button" class="cmatrix-jump" data-u="${escHtml(u.id)}" data-v="privacy">Datos <strong>${fmtBytesShort(st.storage_bytes || 0)}</strong></button>
      </div>`;
    for (const jbtn of row.querySelectorAll('.cmatrix-jump')) {
      jbtn.onclick = () => switchUserContext(jbtn.dataset.u, { targetView: jbtn.dataset.v });
    }
    matrix.appendChild(row);
  }
}

function renderProjectsOverview() {
  const area = $('projOverviewArea');
  const grid = $('projOverviewGrid');
  if (!area || !grid) return;
  $('projViewTitle').textContent = 'Proyectos';
  $('projViewSub').textContent = 'Gestiona los proyectos aislados del usuario activo, sus instrucciones y sus documentos RAG.';
  $('projCreateCard').style.display = 'none';
  $('projDetailArea').style.display = 'none';
  area.style.display = 'block';

  const actBox = $('projViewActions');
  if (actBox) {
    actBox.innerHTML = '';
    const addBtn = document.createElement('button');
    addBtn.type = 'button';
    addBtn.className = 'btn btn-primary';
    addBtn.textContent = '+ Nuevo proyecto';
    addBtn.onclick = () => showNewProjectForm();
    actBox.appendChild(addBtn);
  }

  grid.innerHTML = '';
  const projs = state.projects || [];
  if (!projs.length) {
    grid.innerHTML = '<div class="card" style="grid-column:1/-1;color:var(--muted);font-size:13px;">Este usuario aún no tiene proyectos. Pulsa <strong>+ Nuevo proyecto</strong> para crear uno.</div>';
    return;
  }
  for (const p of projs) {
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'proj-overview-card';
    card.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;">
        <span style="display:inline-flex;align-items:center;gap:8px;font-weight:600;font-size:14px;">
          <span class="proj-dot" style="width:10px;height:10px;background:${escHtml(p.color || '#6ea8fe')}"></span>
          <span>${escHtml(p.name)}</span>
        </span>
        <span class="tag-soft">${p.conversation_count || 0} chats</span>
      </div>
      <div style="font-size:12px;color:var(--text-soft);line-height:1.45;">${escHtml(p.description || p.instructions || 'Sin descripción')}</div>`;
    card.onclick = () => openProjectWorkspace(p.id);
    grid.appendChild(card);
  }
}

function renderConversationsManager() {
  const list = $('convMgrList');
  if (!list) return;
  const projFilter = $('convMgrProjectFilter');
  if (projFilter) {
    const prev = projFilter.value || 'all';
    const opts = [
      '<option value="all">Todos los proyectos</option>',
      '<option value="none">Sin proyecto</option>',
      ...(state.projects || []).map(p => `<option value="${escHtml(p.id)}">${escHtml(p.name)}</option>`),
    ];
    projFilter.innerHTML = opts.join('');
    if ([...projFilter.options].some(o => o.value === prev)) projFilter.value = prev;
  }
  const q = ($('convMgrSearch')?.value || '').trim().toLowerCase();
  const pf = projFilter ? projFilter.value : 'all';
  list.innerHTML = '';

  if (state.convMgrTab === 'reports') {
    const reps = (state.allReports || []).filter(r => !q || String(r.topic || '').toLowerCase().includes(q));
    if (!reps.length) {
      list.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">No hay informes Deep Research para este usuario.</div>';
      return;
    }
    for (const r of reps) {
      const row = document.createElement('div');
      row.className = 'item-card';
      row.innerHTML = `
        <div class="item-top">
          <div>
            <div style="font-size:14px;font-weight:600;">${escHtml(r.topic || 'Informe')}</div>
            <div style="font-size:11.5px;color:var(--muted);margin-top:4px;">${escHtml(r.created_at || '')} · Rigor ${r.rigor_level || 3}/5 · ${escHtml(r.depth || 'standard')}</div>
          </div>
          <div class="item-actions">
            <button type="button" class="btn btn-sm btn-primary cm-open-rep">Abrir informe</button>
          </div>
        </div>`;
      row.querySelector('.cm-open-rep').onclick = () => openReport(r.id);
      list.appendChild(row);
    }
    return;
  }

  const projById = {};
  for (const p of (state.projects || [])) projById[p.id] = p;
  const convs = (state.conversations || []).filter(c => {
    if (pf === 'none' && c.project_id) return false;
    if (pf !== 'all' && pf !== 'none' && c.project_id !== pf) return false;
    if (q && !String(c.title || '').toLowerCase().includes(q)) return false;
    return true;
  });
  if (!convs.length) {
    list.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">No hay conversaciones que coincidan con este filtro.</div>';
    return;
  }
  for (const c of convs) {
    const proj = c.project_id ? projById[c.project_id] : null;
    const row = document.createElement('div');
    row.className = 'item-card';
    row.innerHTML = `
      <div class="item-top">
        <div>
          <div style="font-size:14px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span>${escHtml(c.title || 'Sin título')}</span>
            ${proj ? `<span class="tag-soft" style="border-left:3px solid ${escHtml(proj.color || '#6ea8fe')};">${escHtml(proj.name)}</span>` : ''}
          </div>
          <div style="font-size:11.5px;color:var(--muted);margin-top:4px;">${c.message_count || 0} mensajes · Actualizada: ${escHtml(c.updated_at || c.created_at || '')}</div>
        </div>
        <div class="item-actions">
          <button type="button" class="btn btn-sm btn-primary cm-open-btn">Abrir en chat</button>
          <button type="button" class="btn btn-sm btn-danger cm-del-btn" title="Eliminar conversación" aria-label="Eliminar conversación">${ICONS.trash}</button>
        </div>
      </div>`;
    row.querySelector('.cm-open-btn').onclick = () => openConversation(c.id);
    row.querySelector('.cm-del-btn').onclick = async () => {
      if (!await uiConfirm(`¿Eliminar la conversación «${c.title || 'Sin título'}»?`, { title: 'Eliminar conversación', confirmLabel: 'Eliminar', danger: true })) return;
      await fetch(`/api/conversations/${encodeURIComponent(c.id)}`, { method: 'DELETE' });
      await loadConversations();
      renderConversationsManager();
      syncCentralNavCounts();
      showToast('Conversación eliminada');
    };
    list.appendChild(row);
  }
}

// Central Server Console & Node Tokens bindings
if ($('centralGlobalUserSelect')) {
  $('centralGlobalUserSelect').onchange = (e) => switchUserContext(e.target.value, { stayOnCurrentView: true });
}
if ($('centralQuickAddUserBtn')) {
  $('centralQuickAddUserBtn').onclick = () => {
    switchView('account');
    const det = $('createUserDisclosure');
    if (det) det.open = true;
    $('newUserUsername')?.focus();
  };
}
if ($('cdNewGlobalTaskBtn')) {
  $('cdNewGlobalTaskBtn').onclick = () => {
    switchView('scheduled');
    if ($('schedTargetUser')) {
      $('schedTargetUser').value = '';
      $('schedTargetUser').dataset.touched = '1';
      syncSchedOfflineFields();
    }
    $('schedTitle')?.focus();
  };
}
if ($('cdNewUserBtn')) {
  $('cdNewUserBtn').onclick = () => {
    switchView('account');
    const det = $('createUserDisclosure');
    if (det) det.open = true;
    $('newUserUsername')?.focus();
  };
}
if ($('cdSyncNodesBtn')) {
  $('cdSyncNodesBtn').onclick = async () => {
    try {
      const r = await fetch('/api/nodes/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) {
        showToast(d.error || 'No se pudo sincronizar los nodos', 'err');
        return;
      }
      showToast('Sincronización de nodos completada', 'ok');
      loadCentralOverview();
      loadNodes();
    } catch (_) {
      showToast('Error de red al sincronizar los nodos', 'err');
    }
  };
}
if ($('cdFullBackupBtn')) $('cdFullBackupBtn').onclick = () => downloadCentralFullBackup();
if ($('privCentralBackupBtn')) $('privCentralBackupBtn').onclick = () => downloadCentralFullBackup();
if ($('cdOpenChatBtn')) {
  $('cdOpenChatBtn').onclick = () => resetToEmptyState({ keepProject: false });
}
if ($('createNodeTokenBtn')) {
  $('createNodeTokenBtn').onclick = async () => {
    const label = ($('nodeTokenLabelInput')?.value || '').trim() || 'Nodo secundario';
    const r = await fetch('/api/users/node-tokens', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.token) return showToast(d.error || 'No se pudo generar el token', 'err');
    if ($('nodeTokenLabelInput')) $('nodeTokenLabelInput').value = '';
    const box = $('nodeTokenRevealBox');
    if (box) {
      box.style.display = 'flex';
      box.innerHTML = `
        <div style="flex:1;min-width:0;">
          <div style="font-size:12px;font-weight:600;color:var(--ok);">Token generado (cópialo ahora; no volverá a mostrarse):</div>
          <code style="display:block;margin-top:4px;word-break:break-all;font-size:12px;">${escHtml(d.token)}</code>
        </div>
        <button type="button" class="btn btn-sm btn-primary" id="copyNewNodeTokBtn">Copiar</button>`;
      const cb = box.querySelector('#copyNewNodeTokBtn');
      if (cb) cb.onclick = () => copyText(d.token, 'Token de nodo copiado');
    }
    showToast('Token de nodo creado', 'ok');
    await loadUsers();
  };
}
for (const jb of document.querySelectorAll('.central-kpi-card[data-jump-view], .central-deck-card[data-jump-view], .card button[data-jump-view]')) {
  jb.onclick = () => {
    const v = jb.dataset.jumpView;
    if (v === 'project') state.activeProjectId = '';
    if (v) switchView(v);
  };
}
if ($('convMgrNewChatBtn')) $('convMgrNewChatBtn').onclick = () => resetToEmptyState({ keepProject: false });
if ($('convMgrSearch')) $('convMgrSearch').addEventListener('input', () => renderConversationsManager());
if ($('convMgrProjectFilter')) $('convMgrProjectFilter').addEventListener('change', () => renderConversationsManager());
if ($('convMgrTabSeg')) {
  for (const b of $('convMgrTabSeg').querySelectorAll('button')) {
    b.onclick = () => {
      state.convMgrTab = b.dataset.tab || 'convs';
      for (const x of $('convMgrTabSeg').querySelectorAll('button')) x.classList.toggle('active', x === b);
      renderConversationsManager();
    };
  }
}

syncChatOptsUI();
applyTheme(document.documentElement.getAttribute('data-theme') || 'dark');
init();
