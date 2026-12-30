(() => {
  "use strict";

  const state = {
    sessionId: "",
    activeProfile: "local",
    activeModel: "",
    policy: "ask",
    providers: [],
    streaming: false,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdown(raw) {
    const src = String(raw || "");
    const parts = src.split(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g);
    let html = "";
    for (let i = 0; i < parts.length; i++) {
      if (i % 3 === 1) continue;
      if (i % 3 === 2) {
        html += `<pre><code>${escapeHtml(parts[i])}</code></pre>`;
        continue;
      }
      const lines = parts[i].split("\n");
      let inUl = false;
      for (const ln of lines) {
        const trimmed = ln.trim();
        if (!trimmed) {
          if (inUl) {
            html += "</ul>";
            inUl = false;
          }
          continue;
        }
        const fmt = (t) =>
          escapeHtml(t)
            .replace(/`([^`]+)`/g, "<code>$1</code>")
            .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
        const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
        if (hMatch) {
          if (inUl) {
            html += "</ul>";
            inUl = false;
          }
          const lvl = hMatch[1].length;
          html += `<h${lvl}>${fmt(hMatch[2])}</h${lvl}>`;
          continue;
        }
        const liMatch = trimmed.match(/^[-*]\s+(.+)$/);
        if (liMatch) {
          if (!inUl) {
            html += "<ul>";
            inUl = true;
          }
          html += `<li>${fmt(liMatch[1])}</li>`;
          continue;
        }
        if (inUl) {
          html += "</ul>";
          inUl = false;
        }
        html += `<p>${fmt(trimmed)}</p>`;
      }
      if (inUl) html += "</ul>";
    }
    return html || `<p>${escapeHtml(src)}</p>`;
  }

  function attachCopyFooter(container, getText) {
    const footer = document.createElement("div");
    footer.className = "msg-footer";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-sm btn-ghost";
    btn.textContent = "Copiar";
    btn.addEventListener("click", () => {
      navigator.clipboard?.writeText(getText()).then(() => {
        btn.textContent = "Copiado ✓";
        setTimeout(() => (btn.textContent = "Copiar"), 1400);
      });
    });
    footer.appendChild(btn);
    container.appendChild(footer);
  }

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function appendTerminal(title, body, isErr = false) {
    const log = $("terminal-log");
    const entry = document.createElement("div");
    entry.className = "term-entry";
    entry.innerHTML =
      `<div class="term-cmd">${escapeHtml(title)}</div>` +
      `<div class="${isErr ? "term-err" : ""}">${escapeHtml(body)}</div>`;
    log.appendChild(entry);
    log.scrollTop = log.scrollHeight;
  }

  function renderDiffHtml(diffText) {
    return String(diffText || "")
      .split("\n")
      .map((ln) => {
        if (ln.startsWith("+") && !ln.startsWith("+++")) {
          return `<div class="diff-add">${escapeHtml(ln)}</div>`;
        }
        if (ln.startsWith("-") && !ln.startsWith("---")) {
          return `<div class="diff-del">${escapeHtml(ln)}</div>`;
        }
        if (ln.startsWith("@@") || ln.startsWith("+++") || ln.startsWith("---")) {
          return `<div class="diff-hdr">${escapeHtml(ln)}</div>`;
        }
        return `<div>${escapeHtml(ln)}</div>`;
      })
      .join("");
  }

  async function loadStatus() {
    const data = await apiJson("/api/work/status");
    $("workspace-pill").textContent = data.workspace_root || ".";
    const gitPill = $("git-pill");
    if (data.git && data.git.is_git) {
      gitPill.textContent = `git:${data.git.branch || "HEAD"} (${data.git.changed})`;
      gitPill.classList.remove("hidden");
    } else {
      gitPill.classList.add("hidden");
    }
    state.activeProfile = data.active_profile || "local";
    state.policy = data.approval_policy || "ask";
    $("policy-select").value = state.policy;
    $("skills-badge").textContent = `${data.skills_count || 0} skill(s) disponibles`;
  }

  async function loadProviders() {
    const data = await apiJson("/api/work/providers");
    state.providers = data.providers || [];
    state.activeProfile = data.active_profile || "local";

    const sel = $("provider-select");
    sel.innerHTML = "";
    for (const p of state.providers) {
      const opt = document.createElement("option");
      opt.value = p.name;
      opt.textContent = `${p.name} (${p.kind})`;
      if (p.name === state.activeProfile) opt.selected = true;
      sel.appendChild(opt);
    }
    await loadModels(state.activeProfile);

    const list = $("providers-table");
    list.innerHTML = "";
    for (const p of state.providers) {
      const row = document.createElement("div");
      row.className = "prov-row" + (p.active ? " active" : "");
      row.innerHTML = `
        <div>
          <strong>${escapeHtml(p.name)}</strong>
          <span class="muted-small">(${escapeHtml(p.kind)} · ${escapeHtml(p.model || "auto")})</span>
          <div class="muted-small">${escapeHtml(p.api_key_masked || (p.kind === "local" ? "Local llama-server" : "Sin clave"))}</div>
        </div>
        <div class="topbar-right">
          <button type="button" class="btn btn-sm btn-secondary" data-act="test" data-name="${escapeHtml(p.name)}">Probar</button>
          ${p.active ? "" : `<button type="button" class="btn btn-sm btn-primary" data-act="use" data-name="${escapeHtml(p.name)}">Usar</button>`}
          ${p.name === "local" ? "" : `<button type="button" class="btn btn-sm btn-danger" data-act="rm" data-name="${escapeHtml(p.name)}">Borrar</button>`}
        </div>
      `;
      list.appendChild(row);
    }
  }

  async function loadModels(providerName) {
    const sel = $("model-select");
    if (!sel) return;
    try {
      const data = await apiJson(
        `/api/work/models?provider=${encodeURIComponent(providerName || state.activeProfile)}`,
      );
      const list = data.models || [];
      sel.innerHTML = "";
      if (!list.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "(sin modelos)";
        sel.appendChild(opt);
        state.activeModel = "";
        return;
      }
      const preferred =
        list.some((m) => m.id === state.activeModel) ? state.activeModel : data.default_model || list[0].id;
      state.activeModel = preferred;
      for (const m of list) {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.loaded ? `● ${m.id}` : m.id;
        if (m.id === preferred) opt.selected = true;
        sel.appendChild(opt);
      }
    } catch (_) {
      state.activeModel = "";
    }
  }

  async function loadFiles() {
    const ul = $("files-list");
    try {
      const data = await apiJson("/api/work/files?path=.&depth=2");
      ul.innerHTML = "";
      const entries = data.entries || [];
      if (!entries.length) {
        const li = document.createElement("li");
        li.className = "muted-small";
        li.textContent = "(Carpeta vacía)";
        ul.appendChild(li);
        return;
      }
      for (const entry of entries) {
        const li = document.createElement("li");
        li.textContent = entry.path;
        if (entry.type === "file") {
          li.addEventListener("click", () => openFilePreview(entry.path));
        }
        ul.appendChild(li);
      }
    } catch (err) {
      ul.innerHTML = `<li class="muted-small">Error cargando archivos: ${escapeHtml(err.message)}</li>`;
    }
  }

  async function openFilePreview(relPath) {
    try {
      const data = await apiJson(`/api/work/file?path=${encodeURIComponent(relPath)}`);
      $("file-preview-title").textContent = data.path;
      $("file-preview-body").textContent = data.content;
      $("file-preview-section").classList.remove("hidden");
    } catch (err) {
      appendTerminal(`Error abriendo ${relPath}`, err.message, true);
    }
  }

  async function loadSessions() {
    const data = await apiJson("/api/work/sessions");
    const ul = $("sessions-list");
    ul.innerHTML = "";
    for (const s of data.sessions || []) {
      const li = document.createElement("li");
      if (s.id === state.sessionId) li.className = "active";
      const titleSpan = document.createElement("span");
      titleSpan.className = "sess-title";
      titleSpan.textContent = s.title;
      titleSpan.title = s.title;
      const countSpan = document.createElement("span");
      countSpan.className = "muted-small";
      countSpan.textContent = String(s.message_count || 0);
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "sess-del";
      delBtn.setAttribute("aria-label", `Eliminar sesión ${s.title}`);
      delBtn.textContent = "✕";
      delBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await apiJson(`/api/work/sessions/${encodeURIComponent(s.id)}`, { method: "DELETE" });
        if (state.sessionId === s.id) {
          state.sessionId = "";
          $("chat-feed").innerHTML = "";
        }
        loadSessions();
      });
      li.appendChild(titleSpan);
      li.appendChild(countSpan);
      li.appendChild(delBtn);
      li.addEventListener("click", () => selectSession(s.id));
      ul.appendChild(li);
    }
  }

  async function selectSession(sid) {
    const data = await apiJson(`/api/work/sessions/${encodeURIComponent(sid)}`);
    const sess = data.session;
    state.sessionId = sess.id;
    const feed = $("chat-feed");
    feed.innerHTML = "";
    for (const m of sess.messages || []) {
      if (m.role === "user") {
        const div = document.createElement("div");
        div.className = "msg msg-user";
        div.textContent = m.content || "";
        feed.appendChild(div);
      } else if (m.role === "assistant") {
        const div = document.createElement("div");
        div.className = "msg msg-assistant";
        const body = document.createElement("div");
        body.className = "md-body";
        body.innerHTML = renderMarkdown(m.content || "");
        div.appendChild(body);
        attachCopyFooter(div, () => m.content || "");
        feed.appendChild(div);
      }
    }
    feed.scrollTop = feed.scrollHeight;
    loadSessions();
  }

  function addApprovalCard(req) {
    const feed = $("chat-feed");
    const card = document.createElement("div");
    card.className = "approval-card";
    card.innerHTML = `
      <div class="approval-head">
        <span>⚠ Aprobación requerida (${escapeHtml(req.kind)})</span>
        <span class="mono">${escapeHtml(req.target)}</span>
      </div>
      <div>${escapeHtml(req.summary)}</div>
      ${req.diff ? `<div class="diff-view">${renderDiffHtml(req.diff)}</div>` : ""}
      <div class="approval-actions">
        <button type="button" class="btn btn-sm btn-primary" data-dec="approve">Aprobar</button>
        <button type="button" class="btn btn-sm btn-secondary" data-dec="session">Aprobar sesión</button>
        <input type="text" class="reject-reason" placeholder="Motivo opcional si rechazas...">
        <button type="button" class="btn btn-sm btn-danger" data-dec="reject">Rechazar</button>
      </div>
    `;
    const decide = async (approved, approveSession) => {
      const reason = card.querySelector(".reject-reason").value.trim();
      card.querySelectorAll("button").forEach((b) => (b.disabled = true));
      try {
        const res = await apiJson("/api/work/approve", {
          method: "POST",
          body: JSON.stringify({
            action_id: req.action_id,
            approved,
            approve_session: approveSession,
            reason,
          }),
        });
        if (res.policy) {
          state.policy = res.policy;
          $("policy-select").value = res.policy;
        }
        const badge = document.createElement("div");
        badge.className = "muted-small";
        badge.textContent = approved
          ? approveSession
            ? "✅ Aprobado (sesión completa activada)"
            : "✅ Aprobado"
          : `❌ Rechazado${reason ? ": " + reason : ""}`;
        card.querySelector(".approval-actions").replaceWith(badge);
      } catch (err) {
        appendTerminal("Error enviando aprobación", err.message, true);
      }
    };
    card.querySelector('[data-dec="approve"]').addEventListener("click", () => decide(true, false));
    card.querySelector('[data-dec="session"]').addEventListener("click", () => decide(true, true));
    card.querySelector('[data-dec="reject"]').addEventListener("click", () => decide(false, false));
    feed.appendChild(card);
    feed.scrollTop = feed.scrollHeight;
  }

  async function sendPrompt(promptText) {
    if (state.streaming || !promptText.trim()) return;
    state.streaming = true;
    $("btn-send").disabled = true;
    $("btn-cancel").classList.remove("hidden");

    const feed = $("chat-feed");
    const empty = feed.querySelector(".empty-state");
    if (empty) empty.remove();

    const userDiv = document.createElement("div");
    userDiv.className = "msg msg-user";
    userDiv.textContent = promptText;
    feed.appendChild(userDiv);

    const assistDiv = document.createElement("div");
    assistDiv.className = "msg msg-assistant";
    const thinkEl = document.createElement("div");
    thinkEl.className = "thinking-box hidden";
    const bodyEl = document.createElement("div");
    bodyEl.className = "md-body";
    let rawReply = "";
    assistDiv.appendChild(thinkEl);
    assistDiv.appendChild(bodyEl);
    feed.appendChild(assistDiv);
    feed.scrollTop = feed.scrollHeight;

    try {
      const res = await fetch("/api/work/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: promptText,
          session_id: state.sessionId,
          provider: state.activeProfile,
          model: state.activeModel,
          policy: state.policy,
          work_mode: state.workMode || "act",
          caveman: state.caveman || "off",
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${res.status}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const frames = buf.split("\n\n");
        buf = frames.pop() || "";
        for (const frame of frames) {
          let evName = "message";
          let dataLine = "";
          for (const ln of frame.split("\n")) {
            if (ln.startsWith("event:")) evName = ln.slice(6).trim();
            else if (ln.startsWith("data:")) dataLine += ln.slice(5).trim();
          }
          if (!dataLine) continue;
          const payload = JSON.parse(dataLine);
          if (evName === "session" && payload.session_id) {
            state.sessionId = payload.session_id;
          } else if (evName === "thinking") {
            thinkEl.classList.remove("hidden");
            thinkEl.textContent += payload.text || "";
          } else if (evName === "token") {
            rawReply += payload.text || "";
            bodyEl.innerHTML = renderMarkdown(rawReply);
          } else if (evName === "tool_start") {
            const card = document.createElement("div");
            card.className = "tool-card mono";
            card.textContent = `⚙ ${payload.tool}(${JSON.stringify(payload.args || {})})`;
            feed.appendChild(card);
            appendTerminal(`> ${payload.tool}`, JSON.stringify(payload.args || {}));
          } else if (evName === "approval_required") {
            addApprovalCard(payload);
          } else if (evName === "tool_done") {
            appendTerminal(`✓ ${payload.tool}`, payload.result || "");
          } else if (evName === "usage" && payload.usage) {
            const pTok = payload.usage.prompt_tokens || 0;
            const cTok = payload.usage.completion_tokens || 0;
            $("usage-badge").textContent = `Tokens: ${pTok} in / ${cTok} out`;
            const barWrap = $("ctx-bar-wrap");
            const barFill = $("ctx-bar-fill");
            if (barWrap && barFill && pTok > 0) {
              const pct = Math.min(100, Math.round((pTok / 32768) * 100));
              barWrap.classList.remove("hidden");
              barFill.style.width = `${Math.max(4, pct)}%`;
              barFill.classList.toggle("warn", pct >= 75);
            }
          } else if (evName === "done" && payload.checkpoint_id && state.sessionId) {
            const ckBtn = document.createElement("button");
            ckBtn.type = "button";
            ckBtn.className = "btn btn-sm btn-ghost ckpt-btn";
            ckBtn.textContent = `↩ Revertir cambios (${payload.checkpoint_id.slice(0, 6)})`;
            const sidCap = state.sessionId;
            const cidCap = payload.checkpoint_id;
            ckBtn.addEventListener("click", async () => {
              ckBtn.disabled = true;
              const rr = await fetch(`/api/work/sessions/${sidCap}/checkpoints/${cidCap}/restore`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: "{}",
              });
              const rd = await rr.json();
              if (rr.ok && rd.ok) {
                ckBtn.textContent = `✓ Revertido (${(rd.restored || []).length} restaurados)`;
                appendTerminal("Checkpoint restaurado", JSON.stringify(rd));
                loadFiles();
                loadStatus();
              } else {
                ckBtn.disabled = false;
                appendTerminal("Error checkpoint", rd.error || "Error", true);
              }
            });
            assistDiv.appendChild(ckBtn);
          } else if (evName === "error") {
            rawReply += `\n⚠ Error: ${payload.message || "Error inesperado"}`;
            bodyEl.innerHTML = renderMarkdown(rawReply);
            appendTerminal("Error", payload.message || "Error", true);
          }
          feed.scrollTop = feed.scrollHeight;
        }
      }
      if (rawReply.trim()) {
        attachCopyFooter(assistDiv, () => rawReply);
      }
    } catch (err) {
      rawReply += `\n⚠ ${err.message}`;
      bodyEl.innerHTML = renderMarkdown(rawReply);
      appendTerminal("Error de stream", err.message, true);
    } finally {
      state.streaming = false;
      $("btn-send").disabled = false;
      $("btn-cancel").classList.add("hidden");
      loadStatus();
      loadFiles();
      loadSessions();
    }
  }

  function wireEvents() {
    state.workMode = state.workMode || "act";
    state.caveman = state.caveman || "off";

    const setWorkMode = (mode) => {
      state.workMode = mode === "plan" ? "plan" : "act";
      const bp = $("btn-mode-plan");
      const ba = $("btn-mode-act");
      if (bp) bp.classList.toggle("active", state.workMode === "plan");
      if (ba) ba.classList.toggle("active", state.workMode === "act");
      const inp = $("prompt-input");
      if (inp) {
        inp.placeholder =
          state.workMode === "plan"
            ? "Modo PLAN (solo lectura): describe qué quieres investigar o diseñar..."
            : "Modo ACT: describe la tarea o usa @git / @pack / @archivo...";
      }
    };
    if ($("btn-mode-plan")) $("btn-mode-plan").addEventListener("click", () => setWorkMode("plan"));
    if ($("btn-mode-act")) $("btn-mode-act").addEventListener("click", () => setWorkMode("act"));

    const insertMention = (tok) => {
      const inp = $("prompt-input");
      if (!inp) return;
      const cur = inp.value.trim();
      inp.value = cur ? `${cur} ${tok} ` : `${tok} `;
      inp.focus();
    };
    if ($("chip-mention-git")) $("chip-mention-git").addEventListener("click", () => insertMention("@git"));
    if ($("chip-mention-pack")) $("chip-mention-pack").addEventListener("click", () => insertMention("@pack"));

    if ($("caveman-select")) {
      $("caveman-select").addEventListener("change", async (e) => {
        state.caveman = e.target.value;
        try {
          await fetch("/api/work/caveman", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ level: state.caveman }),
          });
        } catch (_) {}
      });
    }

    $("chat-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const input = $("prompt-input");
      const text = input.value.trim();
      if (!text) return;
      input.value = "";
      sendPrompt(text);
    });

    $("prompt-input").addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        $("chat-form").requestSubmit();
      }
    });

    $("chip-auto-skills").addEventListener("click", () => {
      const input = $("prompt-input");
      const suffix = " Llama a las skills que necesites para llevarlo a cabo.";
      if (!input.value.includes("skills que necesites")) {
        input.value = (input.value.trim() + suffix).trim();
      }
      input.focus();
    });

    $("btn-cancel").addEventListener("click", () => {
      apiJson("/api/work/cancel", { method: "POST", body: "{}" }).catch(() => {});
    });

    $("provider-select").addEventListener("change", async (e) => {
      const name = e.target.value;
      await apiJson("/api/work/providers/use", {
        method: "POST",
        body: JSON.stringify({ name }),
      });
      state.activeProfile = name;
      state.activeModel = "";
      await loadProviders();
    });

    $("model-select").addEventListener("change", (e) => {
      state.activeModel = e.target.value;
    });

    $("policy-select").addEventListener("change", async (e) => {
      const policy = e.target.value;
      await apiJson("/api/work/policy", {
        method: "POST",
        body: JSON.stringify({ policy }),
      });
      state.policy = policy;
    });

    $("btn-new-session").addEventListener("click", async () => {
      const data = await apiJson("/api/work/sessions", { method: "POST", body: "{}" });
      state.sessionId = data.session.id;
      $("chat-feed").innerHTML = "";
      loadSessions();
    });

    $("btn-refresh-files").addEventListener("click", loadFiles);
    $("btn-clear-term").addEventListener("click", () => {
      $("terminal-log").innerHTML = "";
    });
    $("btn-close-preview").addEventListener("click", () => {
      $("file-preview-section").classList.add("hidden");
    });

    // Providers modal
    $("btn-providers").addEventListener("click", () => {
      loadProviders();
      $("providers-modal").classList.remove("hidden");
    });
    $("btn-close-modal").addEventListener("click", () => {
      $("providers-modal").classList.add("hidden");
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") $("providers-modal").classList.add("hidden");
    });

    $("providers-table").addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-act]");
      if (!btn) return;
      const act = btn.dataset.act;
      const name = btn.dataset.name;
      try {
        if (act === "use") {
          await apiJson("/api/work/providers/use", {
            method: "POST",
            body: JSON.stringify({ name }),
          });
          await loadProviders();
        } else if (act === "rm") {
          await apiJson(`/api/work/providers/${encodeURIComponent(name)}`, { method: "DELETE" });
          await loadProviders();
        } else if (act === "test") {
          const res = await apiJson("/api/work/providers/test", {
            method: "POST",
            body: JSON.stringify({ name }),
          });
          appendTerminal(`[test ${name}]`, res.message || (res.ok ? "OK" : "Error"), !res.ok);
        }
      } catch (err) {
        appendTerminal(`Error (${act} ${name})`, err.message, true);
      }
    });

    $("provider-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiJson("/api/work/providers", {
          method: "POST",
          body: JSON.stringify({
            name: $("pf-name").value.trim(),
            kind: $("pf-kind").value,
            model: $("pf-model").value.trim(),
            base_url: $("pf-base-url").value.trim(),
            api_key: $("pf-api-key").value.trim(),
            api_key_env: $("pf-api-key-env").value.trim(),
            activate: $("pf-activate").checked,
          }),
        });
        $("pf-api-key").value = "";
        await loadProviders();
        appendTerminal("Proveedor guardado", `Perfil '${$("pf-name").value.trim()}' actualizado.`);
      } catch (err) {
        appendTerminal("Error guardando proveedor", err.message, true);
      }
    });

    // Mobile tabs
    document.querySelectorAll(".mob-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        document.querySelectorAll(".mob-tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        const target = tab.dataset.panel;
        ["left", "center", "right"].forEach((p) => {
          const el = $(`panel-${p}`);
          el.classList.toggle("active-mobile", p === target);
        });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    wireEvents();
    loadStatus().catch(() => {});
    loadProviders().catch(() => {});
    loadFiles().catch(() => {});
    loadSessions().catch(() => {});
  });
})();
