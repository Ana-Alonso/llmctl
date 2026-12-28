// ── Enterprise Teams Management & Multi-User Scheduled Task Targeting ──
async function loadTeams() {
  try {
    const { ok, data } = await apiJson('/api/teams');
    if (!ok) return;
    state.teams = Array.isArray(data.teams) ? data.teams : [];
    renderTeamsCard();
    renderSchedMultiTargetPickers();
  } catch (_) {}
}

function renderTeamsCard() {
  const card = $('teamsCard');
  const list = $('teamsList');
  const picker = $('teamMembersPicker');
  if (!card || !list || !picker) return;
  const isCentral = state.deviceRole !== 'node';
  card.style.display = isCentral ? '' : 'none';
  if (!isCentral) return;

  const users = Array.isArray(state.users) ? state.users : [];
  const userNameById = {};
  for (const u of users) {
    userNameById[u.id] = u.display_name || u.username || u.id;
  }

  picker.innerHTML = '';
  for (const u of users) {
    const lbl = document.createElement('label');
    lbl.className = 'tag-soft';
    lbl.style.cssText = 'display:inline-flex;align-items:center;gap:6px;cursor:pointer;padding:4px 8px;';
    lbl.innerHTML = `<input type="checkbox" class="team-member-chk" value="${escHtml(u.id)}" /><span>${escHtml(u.display_name || u.username)}</span>`;
    picker.appendChild(lbl);
  }

  const teams = Array.isArray(state.teams) ? state.teams : [];
  list.innerHTML = '';
  if (!teams.length) {
    list.innerHTML = '<div style="font-size:12px;color:var(--muted);">No hay equipos creados todavía. Crea uno abajo para enviar tareas a varios usuarios a la vez.</div>';
    return;
  }
  for (const tm of teams) {
    const membersTxt = (tm.member_ids || []).map((id) => userNameById[id] || id).join(', ') || 'Sin miembros';
    const modelsBadge = (tm.allowed_models || []).length
      ? `Modelos: ${(tm.allowed_models || []).join(', ')}`
      : 'Todos los modelos';
    const nodesBadge = (tm.allowed_nodes || []).length
      ? `Nodos: ${(tm.allowed_nodes || []).join(', ')}`
      : 'Todos los nodos';
    const row = document.createElement('div');
    row.className = 'priv-row';
    row.innerHTML = `
      <div>
        <div style="font-size:13px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span>👥 ${escHtml(tm.name)}</span>
          <span class="tag-soft">${(tm.member_ids || []).length} miembro(s)</span>
          <span class="tag-soft">${escHtml(modelsBadge)}</span>
          <span class="tag-soft">${escHtml(nodesBadge)}</span>
        </div>
        <div style="font-size:11.5px;color:var(--muted);margin-top:2px;">
          ${tm.description ? `${escHtml(tm.description)} · ` : ''}${escHtml(membersTxt)}
        </div>
      </div>
      <button type="button" class="btn btn-sm btn-danger team-del-btn" aria-label="Eliminar equipo ${escHtml(tm.name)}">${ICONS.trash}<span>Eliminar</span></button>`;
    row.querySelector('.team-del-btn').onclick = async () => {
      if (!(await uiConfirm(`¿Eliminar el equipo «${tm.name}»?`, { title: 'Eliminar equipo', confirmLabel: 'Eliminar', danger: true }))) return;
      const res = await apiJson(`/api/teams/${encodeURIComponent(tm.id)}`, { method: 'DELETE' });
      if (!res.ok) return showToast(res.error || 'No se pudo eliminar el equipo', 'err');
      showToast(`Equipo «${tm.name}» eliminado`, 'ok');
      await loadTeams();
    };
    list.appendChild(row);
  }
}

function renderSchedMultiTargetPickers() {
  const box = $('schedMultiTargetBox');
  const sel = $('schedTargetUser');
  const teamsBox = $('schedTargetTeamsChips');
  const usersBox = $('schedTargetUsersChips');
  if (!box || !sel || !teamsBox || !usersBox) return;

  const isMulti = state.deviceRole !== 'node' && sel.value === '__multi__';
  box.style.display = isMulti ? 'block' : 'none';
  if (!isMulti) return;

  const prevTeams = new Set(
    [...teamsBox.querySelectorAll('input.sched-team-chk:checked')].map((el) => el.value),
  );
  const prevUsers = new Set(
    [...usersBox.querySelectorAll('input.sched-user-chk:checked')].map((el) => el.value),
  );

  teamsBox.innerHTML = '';
  const teams = Array.isArray(state.teams) ? state.teams : [];
  if (!teams.length) {
    teamsBox.innerHTML = '<span style="font-size:11.5px;color:var(--muted);">Sin equipos creados (puedes crearlos en Cuenta → Equipos).</span>';
  } else {
    for (const tm of teams) {
      const lbl = document.createElement('label');
      lbl.className = 'tag-soft';
      lbl.style.cssText = 'display:inline-flex;align-items:center;gap:6px;cursor:pointer;padding:4px 8px;';
      const checked = prevTeams.has(tm.id) ? 'checked' : '';
      lbl.innerHTML = `<input type="checkbox" class="sched-team-chk" value="${escHtml(tm.id)}" ${checked} /><span>👥 ${escHtml(tm.name)} (${(tm.member_ids || []).length})</span>`;
      teamsBox.appendChild(lbl);
    }
  }

  usersBox.innerHTML = '';
  for (const u of (state.users || [])) {
    const lbl = document.createElement('label');
    lbl.className = 'tag-soft';
    lbl.style.cssText = 'display:inline-flex;align-items:center;gap:6px;cursor:pointer;padding:4px 8px;';
    const checked = prevUsers.has(u.id) ? 'checked' : '';
    lbl.innerHTML = `<input type="checkbox" class="sched-user-chk" value="${escHtml(u.id)}" ${checked} /><span>👤 ${escHtml(u.display_name || u.username)}</span>`;
    usersBox.appendChild(lbl);
  }
}

function getSelectedSchedRecipients() {
  const targetTeams = [...document.querySelectorAll('#schedTargetTeamsChips input.sched-team-chk:checked')]
    .map((el) => el.value);
  const targetUsers = [...document.querySelectorAll('#schedTargetUsersChips input.sched-user-chk:checked')]
    .map((el) => el.value);
  return { target_users: targetUsers, target_teams: targetTeams };
}

if ($('createTeamBtn')) {
  $('createTeamBtn').onclick = async () => {
    const name = $('teamNameInput') ? $('teamNameInput').value.trim() : '';
    const description = $('teamDescInput') ? $('teamDescInput').value.trim() : '';
    const member_ids = [...document.querySelectorAll('#teamMembersPicker input.team-member-chk:checked')]
      .map((el) => el.value);
    const parseCsv = (id) =>
      ($(id) ? $(id).value : '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
    const allowed_models = parseCsv('teamAllowedModelsInput');
    const allowed_nodes = parseCsv('teamAllowedNodesInput');
    if (!name) return showToast('Escribe un nombre para el equipo', 'err');
    const res = await apiJson('/api/teams', {
      method: 'POST',
      json: { name, description, member_ids, allowed_models, allowed_nodes },
    });
    if (!res.ok) return showToast(res.error || 'Error creando equipo', 'err');
    if ($('teamNameInput')) $('teamNameInput').value = '';
    if ($('teamDescInput')) $('teamDescInput').value = '';
    if ($('teamAllowedModelsInput')) $('teamAllowedModelsInput').value = '';
    if ($('teamAllowedNodesInput')) $('teamAllowedNodesInput').value = '';
    for (const chk of document.querySelectorAll('#teamMembersPicker input.team-member-chk')) {
      chk.checked = false;
    }
    showToast(`Equipo «${name}» creado`, 'ok');
    await loadTeams();
  };
}
