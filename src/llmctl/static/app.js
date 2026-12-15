// Purge any stale Service Worker / Cache Storage left by llama-server's native WebUI on this origin
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.getRegistrations()
    .then((regs) => Promise.all(regs.map((r) => r.unregister())))
    .catch(() => {});
}
if ('caches' in window) {
  caches.keys()
    .then((keys) => Promise.all(keys.map((k) => caches.delete(k))))
    .catch(() => {});
}

const ICONS = {
  eye: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/></svg>',
  wrench: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>',
  spark: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="m12 3 1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/></svg>',
  code: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/></svg>',
  audio: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/></svg>',
  layers: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="m12 2 9 4.5-9 4.5-9-4.5z"/><path d="m3 12 9 4.5 9-4.5"/><path d="m3 17.5 9 4.5 9-4.5"/></svg>',
  file: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>',
  download: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/></svg>',
  copy: '<svg class="ic ic-sm" viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
  x: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M18 6 6 18M6 6l12 12"/></svg>',
  ext: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6"/><path d="M10 14 21 3"/></svg>',
  check: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M20 6 9 17l-5-5"/></svg>',
  play: '<svg class="ic ic-sm" viewBox="0 0 24 24"><polygon points="6 4 20 12 6 20 6 4"/></svg>',
  trash: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/></svg>',
  loader: '<svg class="ic ic-sm spin" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>',
  chevRight: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="m9 18 6-6-6-6"/></svg>',
  folder: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>',
  plus: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  edit: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>',
  send: '<svg class="ic" viewBox="0 0 24 24"><path d="M12 19V5"/><path d="m5 12 7-7 7 7"/></svg>',
  stop: '<svg class="ic ic-sm" viewBox="0 0 24 24"><rect x="5" y="5" width="14" height="14" rx="2.5" fill="currentColor" stroke="none"/></svg>',
  undo: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/></svg>',
  refresh: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>',
  sun: '<svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
  moon: '<svg class="ic" viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
  warn: '<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
};

const HERO_PHRASES = [
  '¿Por dónde empezamos?',
  '¿Qué investigamos hoy?',
  '¿En qué te puedo ayudar?',
  'Cuéntame qué tienes en mente',
  '¿Qué construimos hoy?',
];

const state = {
  cfg: null,
  activeView: 'chat',
  drMode: false,
  drPanelOpen: false,
  tempChat: false,
  selectedModel: '',
  rigorLevel: 3,
  depth: 'standard',
  attachments: [],
  messages: [],
  currentConvId: null,
  conversations: [],
  convLimit: 6,
  convTotal: 0,
  convHasMore: false,
  pendingAssistantMode: '',
  users: [],
  activeUser: null,
  nodeHierarchy: [],
  nodeSharing: null,
  convCollapsed: false,
  convDebounce: null,
  allReports: [],
  reportLimit: 6,
  reportTotal: 0,
  reportHasMore: false,
  reportCollapsed: false,
  reportDebounce: null,
  rigorProfiles: {},
  schedTasks: [],
  schedGlobalTasks: [],
  schedAllUserTasks: [],
  schedSuggestions: [],
  schedFilter: 'all',
  centralOverview: null,
  centralInitialLanded: false,
  convMgrTab: 'convs',
  notifCfg: null,
  notifEs: null,
  inAppNotifs: [],
  mcpServers: [],
  mcpCatalog: [],
  customCommands: [],
  mcpCatFilter: 'all',
  mcpTransport: 'stdio',
  expandedMcpTools: {},
  nodes: [],
  projects: [],
  projCollapsed: false,
  activeProjectId: '',
  projNewColor: '#6ea8fe',
  projEditColor: '#6ea8fe',
  openProjectFolders: {},
  projectConvsCache: {},
  homelabRequireLogin: false,
  busyCount: 0,
  slashItems: [],
  slashIdx: 0,
  slashOpen: false,
  atItems: [],
  atIdx: 0,
  atOpen: false,
  atQuery: '',
  atStart: -1,
  atEnd: -1,
  atDebounce: null,
  memoryEnabled: true,
  memoryFacts: [],
  openSchedRuns: {},
  schedRunsCache: {},
  typeTimer: null,
  isGenerating: false,
  chatAbortCtrl: null,
  researchEs: null,
  vramPollTimer: null,
  loadingModelAlias: '',
  mcpSearchQuery: '',
  chatTempCustom: false,
  chatTemp: 0.7,
  chatSystemPrompt: '',
  reasoningEffort: (typeof localStorage !== 'undefined' && localStorage.getItem('llmctl_reasoning_effort')) || 'auto',
  deviceRole: 'central',
  managedPresets: [],
  projectFiles: [],
};

const DEFAULT_CHAT_PLACEHOLDER = 'Escribe un mensaje... Usa @ para adjuntar archivos/carpetas (locales o servidor) y / para MCPs o /learn';

function applyTheme(theme) {
  const t = theme === 'light' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', t);
  try { localStorage.setItem('llmctl_theme', t); } catch (_) {}
  const btn = $('themeToggleBtn');
  if (btn) {
    btn.innerHTML = t === 'light' ? ICONS.moon : ICONS.sun;
    btn.title = t === 'light' ? 'Cambiar a modo oscuro' : 'Cambiar a modo claro';
  }
}

function toggleTheme() {
  const cur = document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
  applyTheme(cur === 'light' ? 'dark' : 'light');
}

function cleanUiError(raw) {
  let txt = String(raw || '').trim();
  if (!txt) return 'Ha ocurrido un error.';
  for (const marker of ['\n\nCómo solucionarlo:', '\n\nHow to fix:']) {
    const idx = txt.indexOf(marker);
    if (idx > 0) txt = txt.slice(0, idx).trim();
  }
  txt = txt.replace(/^\*{0,2}Error ejecutando tarea:\*{0,2}\s*/i, '').trim();
  const embMatch = txt.match(/HTTP\s+\d{3}\s*:\s*(\{[\s\S]*\})\s*$/i);
  if (embMatch) txt = embMatch[1].trim();
  txt = txt.replace(/^HTTP\s+\d{3}\s*:\s*/i, '').trim();
  if (txt.startsWith('{') && txt.endsWith('}')) {
    try {
      const obj = JSON.parse(txt);
      if (obj && typeof obj === 'object') {
        if (obj.error && typeof obj.error === 'object' && obj.error.message) txt = String(obj.error.message).trim();
        else if (typeof obj.error === 'string' && obj.error.trim()) txt = obj.error.trim();
        else if (obj.message) txt = String(obj.message).trim();
        else if (obj.detail) txt = String(obj.detail).trim();
      }
    } catch (_) {}
  }
  const ctxMatch = txt.match(/request\s*\((\d+)\s*tokens?\)\s*exceeds\s*(?:the\s*)?available\s*context\s*size\s*\((\d+)\s*tokens?\)/i);
  if (ctxMatch) {
    return `La petición (${ctxMatch[1]} tokens) supera la ventana de contexto del modelo (${ctxMatch[2]} tokens). Sube ctx-size en Ajustes → Modelos o usa un modelo con más contexto.`;
  }
  const low = txt.toLowerCase();
  if (low.includes('exceed_context_size') || low.includes('exceeds the available context')) {
    return 'La petición supera la ventana de contexto del modelo. Sube ctx-size en Ajustes → Modelos o usa un modelo con más contexto.';
  }
  if (low.includes('loading model')) return 'El modelo aún se está cargando en memoria. Espera unos segundos e inténtalo de nuevo.';
  if (low.includes('model limit reached')) return 'Límite de modelos en memoria alcanzado. Libera el modelo actual e inténtalo de nuevo.';
  if (low.includes('connection refused') || low.includes('errno 111') || low.includes('winerror 10061')) return 'No se pudo conectar con el servidor.';
  if (low.includes('timed out') || low.includes('timeout')) return 'El servidor tardó demasiado en responder.';
  if (low.includes('out of memory') || low.includes('cuda_error_out_of_memory')) return 'No hay suficiente memoria VRAM disponible.';
  txt = txt.replace(/^(?:Error de conexión con|Connection error (?:to|with))\s+https?:\/\/\S+\s*:\s*/i, '').trim();
  txt = txt.replace(/\[Errno\s+\d+\]\s*/ig, '').trim();
  const firstLine = txt.split('\n').map(l => l.trim()).find(Boolean) || txt;
  return firstLine.length > 220 ? `${firstLine.slice(0, 217).trimEnd()}...` : firstLine;
}

const $ = (id) => document.getElementById(id);

function isMobileViewport() { return window.innerWidth <= 860; }
function setSidebarOpen(open) {
  const sb = $('sidebar');
  const openBtn = $('openSidebarBtn');
  const bd = $('sbBackdrop');
  sb.classList.toggle('collapsed', !open);
  openBtn.style.display = open ? 'none' : 'grid';
  if (bd) bd.classList.toggle('open', open && isMobileViewport());
}

function stopHeroTypewriter() {
  if (state.typeTimer) { clearTimeout(state.typeTimer); state.typeTimer = null; }
}
function startHeroTypewriter() {
  stopHeroTypewriter();
  const target = $('heroTyped');
  if (!target) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    target.textContent = HERO_PHRASES[0];
    return;
  }
  let pIdx = 0, cIdx = HERO_PHRASES[0].length, deleting = false;
  target.textContent = HERO_PHRASES[0];
  const step = () => {
    const el = $('heroTyped');
    if (!el) return;
    const phrase = HERO_PHRASES[pIdx];
    if (!deleting) {
      cIdx++;
      el.textContent = phrase.slice(0, cIdx);
      if (cIdx >= phrase.length) {
        deleting = true;
        state.typeTimer = setTimeout(step, 2600);
      } else {
        state.typeTimer = setTimeout(step, 48 + Math.random() * 28);
      }
    } else {
      cIdx--;
      el.textContent = phrase.slice(0, Math.max(0, cIdx));
      if (cIdx <= 0) {
        deleting = false;
        pIdx = (pIdx + 1) % HERO_PHRASES.length;
        state.typeTimer = setTimeout(step, 340);
      } else {
        state.typeTimer = setTimeout(step, 24);
      }
    }
  };
  state.typeTimer = setTimeout(() => { deleting = true; step(); }, 2800);
}

function escHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function parseIsoDateSafe(raw) {
  if (!raw) return null;
  const s = String(raw).trim();
  if (!s) return null;
  // Normalize SQLite timestamps ("YYYY-MM-DD HH:MM:SS") to UTC ISO
  const norm = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(s) ? `${s.replace(' ', 'T')}Z` : s;
  const d = new Date(norm);
  return Number.isNaN(d.getTime()) ? null : d;
}
function formatConvShortTime(raw) {
  const d = parseIsoDateSafe(raw);
  if (!d) return '';
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const startDay = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const diffDays = Math.round((startToday - startDay) / 86400000);
  const hhmm = d.toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' });
  if (diffDays === 0) return hhmm;
  if (diffDays === 1) return `Ayer ${hhmm}`;
  if (d.getFullYear() === now.getFullYear()) {
    return d.toLocaleDateString('es-ES', { day: 'numeric', month: 'short' });
  }
  return d.toLocaleDateString('es-ES', { day: 'numeric', month: 'short', year: 'numeric' });
}
function formatConvFullDate(raw) {
  const d = parseIsoDateSafe(raw);
  if (!d) return '';
  return d.toLocaleString('es-ES', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}
function getConvDateBucket(raw) {
  const d = parseIsoDateSafe(raw);
  if (!d) return 'Sin fecha';
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const startDay = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const diffDays = Math.round((startToday - startDay) / 86400000);
  if (diffDays <= 0) return 'Hoy';
  if (diffDays === 1) return 'Ayer';
  if (diffDays <= 7) return 'Últimos 7 días';
  if (diffDays <= 30) return 'Últimos 30 días';
  const lbl = d.toLocaleDateString('es-ES', { month: 'long', year: 'numeric' });
  return lbl.charAt(0).toUpperCase() + lbl.slice(1);
}
function safeUrl(u) { return /^https?:\/\//i.test(u) ? escHtml(u) : '#'; }
function fmtCtx(n) { if (!n || n <= 0) return ''; return n >= 1024 ? `${Math.round(n / 1024)}k ctx` : `${n} ctx`; }

function setAppBusy(delta) {
  state.busyCount = Math.max(0, (state.busyCount || 0) + delta);
  const bar = $('topActivityBar');
  if (bar) {
    const active = state.busyCount > 0;
    bar.classList.toggle('active', active);
    bar.setAttribute('aria-hidden', active ? 'false' : 'true');
  }
}

async function withActivity(promiseOrFn) {
  setAppBusy(1);
  try {
    return typeof promiseOrFn === 'function' ? await promiseOrFn() : await promiseOrFn;
  } finally {
    setAppBusy(-1);
  }
}

function renderHeroHtml() {
  return `
    <div class="hero" id="hero">
      <div class="hero-badge"><span class="hero-badge-dot"></span><span>IA 100% local · Privada y bajo tu control</span></div>
      <h1><span id="heroTyped">¿Por dónde empezamos?</span><span class="type-caret" aria-hidden="true"></span></h1>
      <p class="hero-sub">Pregunta lo que necesites, adjunta archivos o lanza una investigación a fondo con tus modelos locales.</p>
      <div class="hero-starters" id="heroQuickPrompts">
        <button type="button" class="starter-card" data-starter-prompt="Explícame de forma clara y paso a paso cómo funciona ">
          <span class="starter-ic"><svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M12 2a7 7 0 0 1 7 7c0 2.5-1.3 4.7-3.3 5.9L15 17H9l-.7-2.1A7 7 0 0 1 12 2z"/><path d="M9 21h6"/></svg></span>
          <span class="starter-txt"><div class="starter-title">Explicar paso a paso</div><div class="starter-desc">Desglosa un tema complejo en lenguaje claro</div></span>
        </button>
        <button type="button" class="starter-card" data-starter-prompt="Ayúdame a escribir y revisar código limpio para ">
          <span class="starter-ic"><svg class="ic ic-sm" viewBox="0 0 24 24"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg></span>
          <span class="starter-txt"><div class="starter-title">Programar o depurar</div><div class="starter-desc">Escribe código, corrige errores o refactoriza</div></span>
        </button>
        <button type="button" class="starter-card" data-starter-dr="1" data-starter-prompt="Investiga a fondo y redacta un informe con fuentes sobre ">
          <span class="starter-ic"><svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg></span>
          <span class="starter-txt"><div class="starter-title">Deep Research</div><div class="starter-desc">Busca en fuentes reales y genera informe citable</div></span>
        </button>
        <button type="button" class="starter-card" data-starter-prompt="Resume los puntos clave, decisiones y próximos pasos de: ">
          <span class="starter-ic"><svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg></span>
          <span class="starter-txt"><div class="starter-title">Resumir y estructurar</div><div class="starter-desc">Extrae ideas clave de textos, notas o documentos</div></span>
        </button>
      </div>
    </div>`;
}

function bindHeroQuickPrompts() {
  const wrap = $('heroQuickPrompts');
  if (!wrap) return;
  for (const btn of wrap.querySelectorAll('.starter-card')) {
    btn.onclick = () => {
      const prompt = btn.getAttribute('data-starter-prompt') || '';
      const wantsDr = btn.getAttribute('data-starter-dr') === '1';
      if (wantsDr && typeof setDrMode === 'function') setDrMode(true);
      const inp = $('promptInput');
      if (inp) {
        inp.value = prompt;
        inp.focus();
        inp.setSelectionRange(prompt.length, prompt.length);
        inp.dispatchEvent(new Event('input'));
      }
    };
  }
}

function updateScrollBottomBtn() {
  const btn = $('scrollBottomBtn');
  const feed = $('feed');
  if (!btn || !feed) return;
  const inEmpty = $('mainEl')?.classList.contains('empty-state');
  const dist = feed.scrollHeight - feed.scrollTop - feed.clientHeight;
  btn.classList.toggle('show', !inEmpty && dist > 140);
  btn.classList.toggle('live', Boolean(state.isGenerating));
}

function showToast(msg, type = 'ok') {
  const clean = type === 'err' ? cleanUiError(msg) : String(msg || '');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  const icon = type === 'err' ? ICONS.x : (type === 'warn' ? ICONS.warn : ICONS.check);
  el.innerHTML = `${icon}<span>${escHtml(clean)}</span>`;
  $('toastStack').appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateX(14px) scale(0.96)';
    el.style.transition = 'opacity .22s ease, transform .22s ease';
    setTimeout(() => el.remove(), 230);
  }, 3000);
}

const USER_HUB_VIEWS = new Set(['account', 'memory', 'models', 'nodes', 'notifications', 'privacy', 'health']);
const SYSTEM_SUB_VIEWS = new Set(['nodes', 'notifications', 'privacy', 'health']);

function switchView(view) {
  state.activeView = view;
  const inUserHub = USER_HUB_VIEWS.has(view);
  const inSystemSub = SYSTEM_SUB_VIEWS.has(view);
  for (const b of document.querySelectorAll('.nav-btn')) {
    const dv = b.dataset.view;
    let isAct = dv === view;
    if (b.id === 'navAccount') isAct = inUserHub;
    if (b.id === 'hubTabSystem') isAct = inSystemSub;
    b.classList.toggle('active', isAct);
  }
  const hubBar = $('userHubBar');
  if (hubBar) hubBar.style.display = inUserHub ? 'flex' : 'none';
  const sysSub = $('userHubSystemSubbar');
  if (sysSub) sysSub.style.display = inSystemSub ? 'flex' : 'none';

  $('centralDashboardView')?.classList.toggle('active', view === 'central');
  $('conversationsView')?.classList.toggle('active', view === 'conversations');
  $('accountView')?.classList.toggle('active', view === 'account');
  $('chatView').classList.toggle('active', view === 'chat');
  $('modelsView').classList.toggle('active', view === 'models');
  $('scheduledView').classList.toggle('active', view === 'scheduled');
  $('notificationsView')?.classList.toggle('active', view === 'notifications');
  $('mcpsView').classList.toggle('active', view === 'mcps');
  $('projectView').classList.toggle('active', view === 'project');
  $('memoryView').classList.toggle('active', view === 'memory');
  $('privacyView').classList.toggle('active', view === 'privacy');
  $('nodesView').classList.toggle('active', view === 'nodes');
  $('healthView').classList.toggle('active', view === 'health');
  $('mainEl').classList.toggle('subview', view !== 'chat');
  if (isMobileViewport()) setSidebarOpen(false);
  updateTopModeIndicator();
  renderConvMetaBar();
  if (view === 'central') withActivity(loadCentralOverview);
  if (view === 'conversations') renderConversationsManager();
  if (view === 'project' && !state.activeProjectId && $('projCreateCard')?.style.display !== 'block') {
    renderProjectsOverview();
  }
  if (view === 'account') withActivity(loadUsers);
  if (view === 'models') withActivity(loadManagedModels);
  if (view === 'health') withActivity(loadSystemHealth);
  if (view === 'scheduled') {
    $('schedNotifDot')?.classList.remove('show');
    $('cSchedNotifDot')?.classList.remove('show');
    withActivity(loadSchedules);
  }
  if (view === 'notifications') withActivity(loadNotifications);
  if (view === 'mcps') withActivity(loadMcps);
  if (view === 'nodes') withActivity(loadNodes);
  if (view === 'memory') withActivity(loadMemory);
  if (view === 'privacy') withActivity(loadPrivacy);
}

function exitEmptyState() {
  stopHeroTypewriter();
  $('mainEl').classList.remove('empty-state');
  $('hero')?.remove();
  updateScrollBottomBtn();
}

function resetToEmptyState(opts = {}) {
  const keepTemp = Boolean(opts && opts.keepTemp);
  const keepProject = Boolean(opts && opts.keepProject);
  if (!keepTemp && state.tempChat) {
    state.tempChat = false;
  }
  if (!keepProject) {
    state.activeProjectId = '';
  }
  state.messages = [];
  state.currentConvId = null;
  state.currentConvMeta = null;
  updateTempChatUI();
  renderConvMetaBar();
  renderProjectsSidebar();
  renderConversationList();
  switchView('chat');
  $('mainEl').classList.add('empty-state');
  $('feed').innerHTML = renderHeroHtml();
  bindHeroQuickPrompts();
  renderModelsUI();
  startHeroTypewriter();
  updateScrollBottomBtn();
}

function updateTempChatUI() {
  const on = Boolean(state.tempChat);
  $('tempChatBtn')?.classList.toggle('active', on);
  if ($('tempStateTag')) {
    $('tempStateTag').textContent = on ? 'ON' : 'OFF';
    $('tempStateTag').classList.toggle('warn', on);
  }
  $('composer')?.classList.toggle('temp-mode', on);
  if (!state.drMode && $('promptInput')) {
    $('promptInput').placeholder = on
      ? 'Chat temporal (no se guardará en el historial)... Usa @ y /'
      : DEFAULT_CHAT_PLACEHOLDER;
  }
  updateTopModeIndicator();
}

function setTempChat(enabled) {
  const next = Boolean(enabled);
  if (next === state.tempChat) return;
  state.tempChat = next;
  if (next) {
    state.currentConvId = null;
    if (state.messages.length || state.activeView !== 'chat') {
      resetToEmptyState({ keepTemp: true });
    } else {
      updateTempChatUI();
    }
    showToast('Chat temporal activado: esta conversación no se guardará');
  } else {
    updateTempChatUI();
    showToast('Chat temporal desactivado');
  }
}

function splitThinkBlocks(raw) {
  const src = String(raw || '');
  const thinks = [];
  const pairedRe = /<(?:think|thought|thinking|reasoning)>([\s\S]*?)<\/(?:think|thought|thinking|reasoning)>\s*|<\|channel>thought\s*([\s\S]*?)<channel\|>\s*|<\|thought\|>([\s\S]*?)<\|\/thought\|>\s*/gi;
  let body = src.replace(pairedRe, (_, g1, g2, g3) => {
    const clean = String(g1 ?? g2 ?? g3 ?? '').trim();
    if (clean) thinks.push(clean);
    return '';
  });
  // Handle orphan closing tag (e.g. template injected `<think>` in prompt so output begins with reasoning)
  const orphanClose = body.match(/^([\s\S]*?)(?:<\/(?:think|thought|thinking|reasoning)>|<channel\|>|<\|\/thought\|>)\s*/i);
  if (orphanClose) {
    const pre = String(orphanClose[1] || '').trim();
    if (pre) thinks.push(pre);
    body = body.slice(orphanClose[0].length);
  }
  // Handle unclosed opening tag while streaming so reasoning NEVER leaks into chat text
  const openMatch = body.match(/<(?:think|thought|thinking|reasoning)>|<\|channel>thought\b|<\|thought\|>/i);
  if (openMatch && typeof openMatch.index === 'number') {
    const partial = body.slice(openMatch.index + openMatch[0].length).trim();
    if (partial) thinks.push(partial);
    body = body.slice(0, openMatch.index);
  }
  return { thinking: thinks.join('\n\n'), body: body.trimStart() };
}

function renderInline(text) {
  const codeSpans = [];
  const shielded = String(text || '').replace(/`([^`\n]+)`/g, (_, code) => {
    const token = `\u0000CODE${codeSpans.length}\u0000`;
    codeSpans.push(`<code>${escHtml(code)}</code>`);
    return token;
  });
  let out = escHtml(shielded);
  out = out.replace(/\[\[(\d+|D\d+|I\d+)\]\]\((https?:\/\/[^\s)]+)\)/g,
    (_, n, u) => `<a class="cite-pill" href="${safeUrl(u)}" target="_blank" rel="noopener noreferrer">[${n}]</a>`);
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    (_, lbl, u) => `<a href="${safeUrl(u)}" target="_blank" rel="noopener noreferrer">${lbl}</a>`);
  out = out.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/__([^_\n]+)__/g, '<strong>$1</strong>');
  out = out.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
  out = out.replace(/(^|[^\w*])\*([^*\n]+)\*(?!\w)/g, '$1<em>$2</em>');
  out = out.replace(/\u0000CODE(\d+)\u0000/g, (_, idx) => codeSpans[Number(idx)] || '');
  return out;
}

function isMdBlockStart(lines, idx) {
  const ln = lines[idx] || '';
  const st = ln.trim();
  if (!st) return true;
  if (st.startsWith('```')) return true;
  if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(st)) return true;
  if (/^#{1,6}\s+/.test(st)) return true;
  if (st.startsWith('>')) return true;
  if (/^\s*[-*+]\s+/.test(ln)) return true;
  if (/^\s*\d+[.)]\s+/.test(ln)) return true;
  if (st.includes('|') && idx + 1 < lines.length && /^\|?(\s*:?-{3,}:?\s*\|)+/.test((lines[idx + 1] || '').trim())) return true;
  return false;
}

function renderListBlock(lines, startIdx) {
  const stack = [];
  let html = '';
  let i = startIdx;
  const openList = (tag, indent) => {
    html += tag === 'ol' ? '<ol>' : '<ul>';
    stack.push({ tag, indent, liOpen: false });
  };
  const closeTop = () => {
    const top = stack.pop();
    if (!top) return;
    if (top.liOpen) html += '</li>';
    html += top.tag === 'ol' ? '</ol>' : '</ul>';
  };
  while (i < lines.length) {
    const ln = lines[i];
    const um = ln.match(/^(\s*)[-*+]\s+(.*)$/);
    const om = !um && ln.match(/^(\s*)\d+[.)]\s+(.*)$/);
    if (!um && !om) break;
    const indent = (um ? um[1] : om[1]).replace(/\t/g, '  ').length;
    const tag = um ? 'ul' : 'ol';
    const content = um ? um[2] : om[2];
    if (!stack.length) {
      openList(tag, indent);
    } else if (indent > stack[stack.length - 1].indent) {
      openList(tag, indent);
    } else {
      while (stack.length > 1 && indent < stack[stack.length - 1].indent) {
        closeTop();
      }
      if (stack[stack.length - 1].tag !== tag && indent <= stack[stack.length - 1].indent) {
        closeTop();
        openList(tag, indent);
      } else if (stack[stack.length - 1].liOpen) {
        html += '</li>';
        stack[stack.length - 1].liOpen = false;
      }
    }
    html += `<li>${renderInline(content)}`;
    stack[stack.length - 1].liOpen = true;
    i++;
  }
  while (stack.length) closeTop();
  return { html, nextIdx: i };
}

function renderMarkdown(md) {
  const lines = String(md || '').replace(/\r\n/g, '\n').split('\n');
  let html = ''; let i = 0;
  while (i < lines.length) {
    const ln = lines[i], st = ln.trim();
    if (!st) { i++; continue; }
    if (st.startsWith('```')) {
      const lang = st.slice(3).trim().split(/\s+/)[0] || '';
      const buf = []; i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) { buf.push(lines[i]); i++; }
      if (i < lines.length && lines[i].trim().startsWith('```')) i++;
      const langLabel = lang ? escHtml(lang) : 'código';
      html += `<div class="code-block"><div class="code-head"><span class="code-lang">${langLabel}</span><button type="button" class="code-copy-btn">${ICONS.copy}<span>Copiar</span></button></div><pre><code>${escHtml(buf.join('\n'))}</code></pre></div>`;
      continue;
    }
    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(st)) {
      html += '<hr />'; i++; continue;
    }
    const hm = st.match(/^(#{1,6})\s+(.*)$/);
    if (hm) { const lvl = hm[1].length; html += `<h${lvl}>${renderInline(hm[2])}</h${lvl}>`; i++; continue; }
    if (st.startsWith('>')) {
      const qLines = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        qLines.push(lines[i].trim().replace(/^>\s?/, '')); i++;
      }
      html += `<blockquote>${qLines.map(renderInline).join('<br />')}</blockquote>`;
      continue;
    }
    if (st.includes('|') && i + 1 < lines.length && /^\|?(\s*:?-{3,}:?\s*\|)+/.test(lines[i + 1].trim())) {
      const splitRow = (r) => r.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
      const head = splitRow(st); i += 2;
      let t = '<div class="table-wrap"><table><thead><tr>' + head.map(c => `<th>${renderInline(c)}</th>`).join('') + '</tr></thead><tbody>';
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        const row = splitRow(lines[i]);
        t += '<tr>' + row.map(c => `<td>${renderInline(c)}</td>`).join('') + '</tr>';
        i++;
      }
      html += t + '</tbody></table></div>';
      continue;
    }
    if (/^\s*(?:[-*+]|\d+[.)])\s+/.test(ln)) {
      const res = renderListBlock(lines, i);
      html += res.html;
      i = res.nextIdx;
      continue;
    }
    const paraLines = [];
    while (i < lines.length && !isMdBlockStart(lines, i)) {
      paraLines.push(lines[i].trim());
      i++;
    }
    if (paraLines.length) {
      html += `<p>${paraLines.map(renderInline).join('<br />')}</p>`;
    } else {
      html += `<p>${renderInline(st)}</p>`;
      i++;
    }
  }
  return html;
}

function isFeedNearBottom() {
  const f = $('feed');
  if (!f) return true;
  return (f.scrollHeight - f.scrollTop - f.clientHeight) < 96;
}
function scrollFeedIfPinned(wasPinned) {
  if (!wasPinned) return;
  const f = $('feed');
  if (f) f.scrollTop = f.scrollHeight;
}

function _modelStorageKey() {
  const uid = (state.activeUser && state.activeUser.id)
    || (state.cfg && state.cfg.active_user && state.cfg.active_user.id)
    || 'default';
  return `llmctl_selected_model:${uid}`;
}
function persistSelectedModel(alias) {
  if (!alias) return;
  try { localStorage.setItem(_modelStorageKey(), alias); } catch (_) {}
}
function loadPersistedModel() {
  try { return localStorage.getItem(_modelStorageKey()) || ''; } catch (_) { return ''; }
}
function getSelectedModelObj() {
  return ((state.cfg && state.cfg.models) || []).find(m => m.alias === state.selectedModel) || null;
}
function selectModel(alias) {
  const target = ((state.cfg && state.cfg.models) || []).find(m => m.alias === alias);
  if (!target) return;
  state.selectedModel = alias;
  persistSelectedModel(alias);
  $('modelsMenu').classList.remove('open');
  renderModelsUI();
}
function capChipsHtml(m) {
  if (m.is_hybrid_node) {
    return `<span class="cap-mini code">@ ${escHtml(m.node_name || m.node_slug || 'nodo')}</span>` +
      `<span class="cap-mini meta">Inferencia híbrida</span>`;
  }
  const chips = [
    `<span class="cap-mini ${m.vision ? '' : 'off'}">${ICONS.eye}Vision</span>`,
    `<span class="cap-mini ${m.tools ? '' : 'off'}">${ICONS.wrench}Tools</span>`,
    `<span class="cap-mini ${m.thinking ? '' : 'off'}">${ICONS.spark}Thinking</span>`,
  ];
  if (m.code) chips.push(`<span class="cap-mini code">${ICONS.code}Code</span>`);
  if (m.audio) chips.push(`<span class="cap-mini">${ICONS.audio}Audio</span>`);
  if (m.embed) chips.push(`<span class="cap-mini">${ICONS.layers}Embed</span>`);
  if (m.is_moe) chips.push(`<span class="cap-mini meta">MoE</span>`);
  if (m.quant) chips.push(`<span class="cap-mini meta">${escHtml(m.quant)}</span>`);
  return chips.join('');
}

function modelSuitability(m) {
  const reachable = Boolean(state.cfg && state.cfg.server_reachable);
  if (!m || (!m.is_hybrid_node && !reachable) || m.router_status === 'error') {
    return { cls: 'err', reason: !reachable ? 'Servidor no disponible' : 'Modelo no disponible' };
  }
  if (m.is_hybrid_node) {
    return { cls: 'loaded', reason: `Ejecución híbrida en ${m.node_name || m.node_slug}` };
  }
  if (m.router_status === 'loading' || state.loadingModelAlias === m.alias) {
    return { cls: 'warn pulse', reason: 'Cargando en VRAM...' };
  }
  const reasons = [];
  if (state.drMode && !m.deep_research_eligible) {
    reasons.push(`Falta ${(m.missing || []).join(', ')} para Deep Research`);
  } else if (state.drMode && m.ctx_size > 0 && m.ctx_size < 16384) {
    reasons.push(`Contexto ${fmtCtx(m.ctx_size)} (<16k) limitado para Deep Research`);
  }
  const hasImages = state.attachments.some(a => a.kind === 'image');
  if (hasImages && !m.vision) {
    reasons.push('Sin Vision para imágenes adjuntas');
  }
  const hasActiveMcps = state.mcpServers.some(s => s.enabled && s.last_status === 'connected');
  if (hasActiveMcps && !m.tools) {
    reasons.push('Sin Tools para conectores MCP activos');
  }
  if (reasons.length) {
    return { cls: 'warn', reason: reasons.join(' · ') };
  }
  const isLoaded = m.router_status === 'loaded';
  const memLbl = (state.cfg && state.cfg.hardware && state.cfg.hardware.memory_label) || 'VRAM';
  return { cls: isLoaded ? 'loaded' : '', reason: isLoaded ? `Cargado en ${memLbl}` : `Listo (se cargará automáticamente en ${memLbl})` };
}

function updateVramLivePill() {
  const pill = $('vramLivePill');
  const dot = $('vramLiveDot');
  const txt = $('vramLiveText');
  if (!pill || !dot || !txt) return;
  const hw = (state.cfg && state.cfg.hardware) || {};
  const models = (state.cfg && state.cfg.models) || [];
  const loaded = models.filter(m => !m.is_hybrid_node && m.router_status === 'loaded');
  const memMode = hw.memory_mode || (hw.vram_total_gb > 0 ? (hw.unified_memory ? 'unified' : 'vram') : 'ram');
  const memLabel = hw.memory_label || (memMode === 'ram' ? 'RAM (CPU)' : (memMode === 'unified' ? 'Memoria unificada' : 'VRAM'));
  const hasVram = memMode === 'vram' && hw.vram_total_gb > 0 && hw.vram_used_gb != null;
  const hasRam = memMode !== 'vram' && hw.ram_total_gb > 0 && hw.ram_used_gb != null;
  if (!hasVram && !hasRam && !loaded.length) {
    pill.classList.remove('show');
    return;
  }
  pill.classList.add('show');
  pill.classList.toggle('busy', loaded.length > 0 || Boolean(state.loadingModelAlias));
  const usageStr = hasVram
    ? `${hw.vram_used_gb.toFixed(1)} / ${hw.vram_total_gb.toFixed(1)} GiB`
    : (hasRam ? `${hw.ram_used_gb.toFixed(1)} / ${hw.ram_total_gb.toFixed(1)} GiB RAM` : `${loaded.length} en ${memLabel}`);
  if (state.loadingModelAlias) {
    dot.className = 'status-dot warn pulse';
    txt.textContent = (hasVram || hasRam) ? usageStr : 'Cargando...';
  } else if (loaded.length) {
    dot.className = 'status-dot loaded';
    txt.textContent = usageStr;
  } else {
    dot.className = 'status-dot';
    txt.textContent = usageStr;
  }
  const loadedNames = loaded.map(m => m.alias).join(', ');
  pill.title = loadedNames ? `En ${memLabel}: ${loadedNames}` : `Memoria ${memLabel}`;
}

async function refreshVramAndStatus() {
  if (!state.cfg) return;
  try {
    const res = await fetch('/api/vram');
    if (!res.ok) return;
    const d = await res.json();
    if (d.hardware) state.cfg.hardware = d.hardware;
    if (typeof d.server_reachable === 'boolean') state.cfg.server_reachable = d.server_reachable;
    if (Array.isArray(d.loaded_models)) state.cfg.loaded_models = d.loaded_models;
    if (d.model_vram_gb) state.cfg.model_vram_gb = d.model_vram_gb;
    const stMap = d.models_status || {};
    const vramMap = d.model_vram_gb || {};
    for (const m of (state.cfg.models || [])) {
      if (m.is_hybrid_node) continue;
      const liveSt = stMap[m.alias] || stMap[(m.alias || '').toLowerCase()];
      if (liveSt) m.router_status = liveSt;
      else if (Array.isArray(d.loaded_models)) {
        m.router_status = d.loaded_models.includes(m.alias) ? 'loaded' : 'unloaded';
      }
      if (m.router_status === 'loaded' && vramMap[m.alias] != null) {
        m.vram_gb = vramMap[m.alias];
      } else if (m.router_status !== 'loaded') {
        delete m.vram_gb;
      }
    }
    renderModelsUI();
  } catch (_) {}
}

function stopVramPolling() {
  if (state.vramPollTimer) {
    clearInterval(state.vramPollTimer);
    state.vramPollTimer = null;
  }
}

async function refreshConfigOnly() {
  try {
    const res = await fetch('/api/config');
    if (!res.ok) return;
    state.cfg = await res.json();
  if (state.cfg.node_link) {
    state.nodeLink = state.cfg.node_link;
    renderNodeLinkStatus();
  }
    renderModelsUI();
  } catch (_) {}
}

async function loadModelVram(alias, btn) {
  state.loadingModelAlias = alias;
  if (btn) { btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Cargando...</span>`; }
  renderModelsUI();
  stopVramPolling();
  state.vramPollTimer = setInterval(refreshVramAndStatus, 1100);
  try {
    const r = await fetch('/api/models/load', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: alias }),
    });
    const d = await r.json();
    if (!r.ok || !d.ok) {
      showToast(d.error || d.detail || `Error cargando ${alias}`, 'err');
    } else {
      const memLbl = (d.hardware && d.hardware.memory_label) || 'memoria';
      const vramNote = (d.model_vram_gb && d.model_vram_gb > 0)
        ? ` (${Number(d.model_vram_gb).toFixed(1)} GiB ${memLbl})`
        : (d.hardware && d.hardware.vram_used_gb != null && d.hardware.memory_mode === 'vram' ? ` (${Number(d.hardware.vram_used_gb).toFixed(1)} GiB ${memLbl})` : '');
      state.selectedModel = alias;
      persistSelectedModel(alias);
      showToast(`${alias} cargado en ${memLbl}${vramNote} y seleccionado en el chat`);
      if (d.safety_notice) showToast(d.safety_notice, 'warn');
    }
  } catch (_) {
    showToast(`No se pudo cargar ${alias}`, 'err');
  } finally {
    stopVramPolling();
    state.loadingModelAlias = '';
    await refreshConfigOnly();
  }
}

async function unloadModelVram(alias, btn) {
  if (btn) { btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Liberando...</span>`; }
  try {
    const r = await fetch('/api/models/unload', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: alias }),
    });
    const d = await r.json();
    if (!r.ok || !d.ok) {
      showToast(d.error || d.detail || `Error liberando ${alias}`, 'err');
    } else {
      showToast(d.detail || `${alias} liberado de VRAM`);
    }
  } catch (_) {
    showToast(`No se pudo liberar ${alias}`, 'err');
  }
  await refreshConfigOnly();
}

async function unloadAllVram(btn) {
  if (btn) { btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Liberando...</span>`; }
  try {
    const r = await fetch('/api/models/unload', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ all: true }),
    });
    const d = await r.json();
    if (!r.ok || !d.ok) {
      showToast(d.error || d.detail || 'Error liberando VRAM', 'err');
    } else {
      showToast(d.detail || 'VRAM liberada');
    }
  } catch (_) {
    showToast('No se pudo liberar la VRAM', 'err');
  }
  await refreshConfigOnly();
}

function renderModelsUI() {
  const models = (state.cfg && state.cfg.models) || [];
  let current = getSelectedModelObj();
  if (!current && models.length) {
    const saved = loadPersistedModel();
    if (saved && models.some(m => m.alias === saved)) {
      state.selectedModel = saved;
    } else {
      state.selectedModel = models.some(m => m.alias === state.cfg.default_model) ? state.cfg.default_model : models[0].alias;
    }
  }
  current = getSelectedModelObj();
  const curSuit = modelSuitability(current);

  $('activeModelLabel').textContent = current ? current.alias : 'Sin modelos';
  $('activeModelDot').className = `status-dot ${curSuit.cls}`;
  $('modelPickerBtn').title = curSuit.reason
    ? `${current ? current.alias : ''} — ${curSuit.reason}`
    : (current ? `${current.alias}` : 'Seleccionar modelo');
  const localCnt = models.filter(m => !m.is_hybrid_node).length;
  if ($('modelsNavCount')) $('modelsNavCount').textContent = String(localCnt);

  updateVramLivePill();
  updateCtxUsagePill();

  // Populate Scheduled model selector (Auto + local server models + online/cached node models)
  const schedSel = $('schedModel');
  const prevS = schedSel.value;
  const localModels = models.filter(m => !m.is_hybrid_node);
  const seenSched = new Set();
  const schedOpts = ['<option value="auto">Auto (modelo ya cargado en VRAM)</option>'];
  for (const m of models) {
    if (seenSched.has(m.alias)) continue;
    seenSched.add(m.alias);
    const lbl = m.is_central_server
      ? `${m.alias} (servidor central)`
      : (m.is_hybrid_node ? `${m.alias} (nodo online)` : m.alias);
    schedOpts.push(`<option value="${escHtml(m.alias)}">${escHtml(lbl)}</option>`);
  }
  for (const n of (state.nodes || [])) {
    if (!n.enabled) continue;
    for (const nm of (n.models || [])) {
      const ref = `${nm}@${n.slug}`;
      if (seenSched.has(ref)) continue;
      seenSched.add(ref);
      const st = n.last_status === 'online' ? 'nodo online' : 'nodo offline';
      schedOpts.push(`<option value="${escHtml(ref)}">${escHtml(ref)} (${st})</option>`);
    }
  }
  schedSel.innerHTML = schedOpts.join('');
  if (prevS && (prevS === 'auto' || seenSched.has(prevS))) schedSel.value = prevS;
  else schedSel.value = 'auto';

  const fbSel = $('schedFallbackModel');
  if (fbSel) {
    const prevFb = fbSel.value;
    const fbOpts = ['<option value="">Auto (modelo cargado en servidor)</option>']
      .concat(localModels.map(m => `<option value="${escHtml(m.alias)}">${escHtml(m.alias)}</option>`));
    fbSel.innerHTML = fbOpts.join('');
    if (prevFb && localModels.some(m => m.alias === prevFb)) fbSel.value = prevFb;
  }
  syncSchedOfflineFields();

  const pop = $('modelsMenu');
  pop.innerHTML = '';

  // VRAM telemetry & global unload header
  const hw = (state.cfg && state.cfg.hardware) || {};
  const reachable = Boolean(state.cfg && state.cfg.server_reachable);
  const vramHead = document.createElement('div');
  vramHead.className = 'vram-head';
  const hasVram = hw.vram_total_gb > 0;
  const pct = (hw.vram_pct != null && Number.isFinite(hw.vram_pct)) ? Math.max(0, Math.min(100, hw.vram_pct)) : 0;
  const vramTxt = hasVram
    ? (hw.vram_used_gb != null ? `${hw.vram_used_gb.toFixed(1)} / ${hw.vram_total_gb.toFixed(1)} GiB (${Math.round(pct)}%)` : `${hw.vram_total_gb.toFixed(1)} GiB VRAM`)
    : 'Gestión de VRAM';
  const loadedCount = models.filter(m => !m.is_hybrid_node && m.router_status === 'loaded').length;
  const isAnyLoading = Boolean(state.loadingModelAlias) || models.some(m => m.router_status === 'loading');
  vramHead.innerHTML = `
    <div class="vram-top">
      <span class="vram-gpu" title="${escHtml(hw.gpu_name || 'GPU')}">${escHtml(hw.gpu_name || 'Memoria de modelos')}</span>
      <button type="button" class="vram-btn unload" id="unloadAllVramBtn" ${(!reachable || loadedCount === 0) ? 'disabled' : ''} title="Liberar todos los modelos de VRAM">Liberar todo</button>
    </div>
    ${hasVram && hw.vram_used_gb != null ? `<div class="vram-bar"><div class="vram-fill ${isAnyLoading ? 'loading' : (pct >= 85 ? 'high' : '')}" style="width:${Math.max(isAnyLoading ? 12 : 0, pct)}%"></div></div>` : ''}
    <div class="vram-sub">
      <span>${escHtml(vramTxt)}</span>
      <span>${isAnyLoading ? 'Cargando...' : `${loadedCount} en VRAM`}</span>
    </div>`;
  const unloadAllBtn = vramHead.querySelector('#unloadAllVramBtn');
  if (unloadAllBtn) {
    unloadAllBtn.onclick = (e) => { e.stopPropagation(); unloadAllVram(unloadAllBtn); };
  }
  pop.appendChild(vramHead);

  for (const m of models) {
    const suit = modelSuitability(m);
    const ctx = fmtCtx(m.ctx_size);
    const isLoaded = m.router_status === 'loaded';
    const isLoading = m.router_status === 'loading' || state.loadingModelAlias === m.alias;
    const row = document.createElement('div');
    row.className = `model-row ${m.alias === state.selectedModel ? 'active' : ''}`;
    row.setAttribute('role', 'button');
    row.setAttribute('tabindex', '0');
    row.title = suit.reason || m.alias;

    let statusBadge = '';
    if (m.is_central_server) {
      statusBadge = '<span class="tag-soft ok">Servidor central</span>';
    } else if (m.is_hybrid_node) {
      statusBadge = `<span class="tag-soft ok">Híbrido · ${escHtml(m.node_name || m.node_slug)}</span>`;
    } else if (suit.cls === 'err') {
      statusBadge = '<span class="tag-soft err">No disponible</span>';
    } else if (isLoading) {
      statusBadge = '<span class="tag-soft warn">Cargando...</span>';
    } else if (isLoaded) {
      const vramLbl = (m.vram_gb != null && Number(m.vram_gb) > 0)
        ? `En VRAM · ${Number(m.vram_gb).toFixed(1)} GiB`
        : 'En VRAM';
      statusBadge = `<span class="tag-soft ok">${escHtml(vramLbl)}</span>`;
    } else if (suit.cls === 'warn') {
      statusBadge = `<span class="tag-soft warn" title="${escHtml(suit.reason)}">Limitado</span>`;
    } else if (ctx) {
      statusBadge = `<span class="ctx-tag">${escHtml(ctx)}</span>`;
    }

    const vramActionHtml = (!m.is_hybrid_node && reachable)
      ? (isLoading
        ? `<button type="button" class="vram-btn load vram-act-btn" disabled>${ICONS.loader}<span>Cargando...</span></button>`
        : (isLoaded
          ? `<button type="button" class="vram-btn unload vram-act-btn" title="Liberar ${escHtml(m.alias)} de VRAM">Liberar</button>`
          : `<button type="button" class="vram-btn load vram-act-btn" title="Cargar ${escHtml(m.alias)} en VRAM">Cargar</button>`))
      : '';

    row.innerHTML = `
      <div class="model-row-top">
        <span class="model-name-wrap">
          <span class="status-dot ${suit.cls}"></span>
          <span class="model-alias">${escHtml(m.alias)}</span>
        </span>
        <span class="model-row-right">
          ${statusBadge}
          ${vramActionHtml}
        </span>
      </div>
      <div class="model-caps">${capChipsHtml(m)}</div>`;
    row.onclick = () => selectModel(m.alias);
    row.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectModel(m.alias); } };
    const actBtn = row.querySelector('.vram-act-btn');
    if (actBtn && !isLoading) {
      actBtn.onclick = (e) => {
        e.stopPropagation();
        if (isLoaded) unloadModelVram(m.alias, actBtn);
        else loadModelVram(m.alias, actBtn);
      };
    }
    pop.appendChild(row);
  }
  updateCapabilityBanner();
}

function updateCapabilityBanner() {
  const banner = $('capBanner');
  const models = (state.cfg && state.cfg.models) || [];
  const selected = getSelectedModelObj();
  const eligibleCount = models.filter(m => m.deep_research_eligible || m.is_hybrid_node).length;
  if (selected && selected.is_hybrid_node) {
    banner.className = 'dr-cap-bar ok';
    const targetDesc = selected.is_central_server
      ? 'inferencia en el servidor central.'
      : 'inferencia en tu nodo remoto, informes guardados en este servidor.';
    banner.innerHTML = `<span><strong>Modo híbrido activo (@ ${escHtml(selected.node_name || selected.node_slug)}):</strong> ${targetDesc}</span>`;
    $('sendBtn').disabled = false;
    return;
  }
  if (!selected || !selected.deep_research_eligible) {
    banner.className = 'dr-cap-bar warn';
    const miss = selected ? (selected.missing || []).join(', ') : 'vision, tools, thinking';
    banner.innerHTML = `<span><strong>Este modelo no cumple Deep Research (Vision + Tools + Thinking).</strong> ` +
      (eligibleCount === 0 ? 'Ningún modelo cumple las 3 capacidades.' : `Falta (${escHtml(miss)}) — elige un modelo compatible.`) + `</span>`;
    $('sendBtn').disabled = state.drMode;
    return;
  }
  const lowCtx = (selected.ctx_size && selected.ctx_size < 16384)
    ? `<span class="cap-pill miss">Ctx ${fmtCtx(selected.ctx_size)} (&lt;16k)</span>`
    : (selected.ctx_size ? `<span class="cap-pill ok">${fmtCtx(selected.ctx_size)}</span>` : '');
  banner.className = (selected.ctx_size && selected.ctx_size < 16384) ? 'dr-cap-bar warn' : 'dr-cap-bar';
  banner.innerHTML = `
    <span>Modelo listo para Deep Research: <strong>${escHtml(selected.alias)}</strong></span>
    <span class="dr-cap-pills">
      <span class="cap-pill ok">${ICONS.eye}Vision</span>
      <span class="cap-pill ok">${ICONS.wrench}Tools</span>
      <span class="cap-pill ok">${ICONS.spark}Thinking</span>
      ${lowCtx}
    </span>`;
  $('sendBtn').disabled = false;
}

function updateRigorUI() {
  const prof = state.rigorProfiles[state.rigorLevel];
  for (const btn of $('rigorSegmented').querySelectorAll('.rigor-step')) {
    btn.classList.toggle('active', Number(btn.dataset.level) === state.rigorLevel);
  }
  if (prof) $('rigorDesc').textContent = prof.description;
  const depthLbl = state.depth ? state.depth.charAt(0).toUpperCase() + state.depth.slice(1) : 'Standard';
  if ($('drOptsSummary')) $('drOptsSummary').textContent = `Rigor ${state.rigorLevel}/5 · ${depthLbl}`;
  updateTopModeIndicator();
}

function getActiveProjectObj() {
  return state.projects.find(p => p.id === state.activeProjectId) || null;
}

function updateTopModeIndicator() {
  const el = $('modeIndicator');
  if (state.activeView === 'central') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg><span>Panel del servidor central</span>`;
    return;
  }
  if (state.activeView === 'conversations') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg><span>Conversaciones</span>`;
    return;
  }
  if (state.activeView === 'account') {
    el.className = 'mode-indicator dr-on';
    const uname = (state.activeUser && (state.activeUser.display_name || state.activeUser.username)) || 'Usuario';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg><span>${escHtml(uname)}</span>`;
    return;
  }
  if (state.activeView === 'models') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `${ICONS.layers}<span>Modelos locales</span>`;
    return;
  }
  if (state.activeView === 'health') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg><span>Diagnóstico y logs</span>`;
    return;
  }
  if (state.activeView === 'scheduled') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg><span>Tareas programadas</span>`;
    return;
  }
  if (state.activeView === 'mcps') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8z"/></svg><span>Conectores MCP</span>`;
    return;
  }
  if (state.activeView === 'memory') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `${ICONS.spark}<span>Memoria del usuario</span>`;
    return;
  }
  if (state.activeView === 'privacy') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg><span>Privacidad y datos</span>`;
    return;
  }
  if (state.activeView === 'nodes') {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="7" rx="2"/><rect x="2" y="14" width="20" height="7" rx="2"/></svg><span>Nodos híbridos</span>`;
    return;
  }
  if (state.activeView === 'project') {
    const p = getActiveProjectObj();
    el.className = 'mode-indicator dr-on';
    el.innerHTML = p
      ? `<span class="proj-dot" style="background:${escHtml(p.color)}"></span><span>Proyecto · ${escHtml(p.name)}</span>`
      : `<span>Nuevo proyecto</span>`;
    return;
  }
  const activeProj = getActiveProjectObj();
  if (state.drMode) {
    const prof = state.rigorProfiles[state.rigorLevel];
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8"/></svg><span>Deep Research · Rigor ${state.rigorLevel}/5${prof ? ' (' + escHtml(prof.label) + ')' : ''}</span>`;
  } else if (state.tempChat) {
    el.className = 'mode-indicator temp-on';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><path stroke-dasharray="3 3" d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg><span>Chat temporal · No se guarda</span>`;
  } else if (activeProj) {
    el.className = 'mode-indicator dr-on';
    el.innerHTML = `<span class="proj-dot" style="background:${escHtml(activeProj.color)}"></span><span id="topProjLink" style="cursor:pointer;" title="Abrir configuración del proyecto">Proyecto · ${escHtml(activeProj.name)}</span><button type="button" id="exitProjBtn" title="Salir del proyecto" style="background:none;border:none;color:inherit;cursor:pointer;display:grid;place-items:center;padding:0;margin-left:2px;">${ICONS.x}</button>`;
    const link = el.querySelector('#topProjLink');
    const exitB = el.querySelector('#exitProjBtn');
    if (link) link.onclick = () => openProjectWorkspace(activeProj.id);
    if (exitB) exitB.onclick = (e) => { e.stopPropagation(); resetToEmptyState({ keepProject: false }); };
  } else {
    el.className = 'mode-indicator';
    el.innerHTML = `<svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg><span>Chat local</span>`;
  }
}

function setDrPanelOpen(open) {
  state.drPanelOpen = Boolean(open) && state.drMode;
  $('drControls').classList.toggle('active', state.drPanelOpen);
  if ($('drOptsToggleBtn')) {
    $('drOptsToggleBtn').style.display = state.drMode ? 'inline-flex' : 'none';
    $('drOptsToggleBtn').classList.toggle('active', state.drPanelOpen);
  }
}

function setDrMode(enabled) {
  state.drMode = enabled;
  setDrPanelOpen(enabled);
  $('drQuickBtn').classList.toggle('active', enabled);
  $('drStateTag').textContent = enabled ? 'ON' : 'OFF';
  $('drStateTag').classList.toggle('on', enabled);
  $('promptInput').placeholder = enabled
    ? 'Tema de investigación profunda y/o adjunta PDF, DOCX, MD, imágenes...'
    : (state.tempChat ? 'Chat temporal (no se guardará en el historial)... Usa @ y /' : DEFAULT_CHAT_PLACEHOLDER);
  renderModelsUI();
  updateRigorUI();
}

function renderChips() {
  const box = $('chips');
  box.innerHTML = '';
  for (const a of state.attachments) {
    const div = document.createElement('div');
    div.className = 'chip';
    const warnTitle = a.warnings && a.warnings.length ? ` title="${escHtml(a.warnings.join(' | '))}"` : '';
    const thumb = a.thumbnail_url ? `<img src="${a.thumbnail_url}" alt="" />` : ICONS.file;
    div.innerHTML = `${thumb}<span${warnTitle}>${escHtml(a.name)}</span>${a.warnings && a.warnings.length ? `<span class="warn-dot"${warnTitle}>!</span>` : ''}`;
    const btn = document.createElement('button');
    btn.innerHTML = ICONS.x;
    btn.onclick = async () => {
      await fetch(`/api/attachments/${a.id}`, { method: 'DELETE' });
      state.attachments = state.attachments.filter(x => x.id !== a.id);
      renderChips();
    };
    div.appendChild(btn);
    box.appendChild(div);
  }
  renderModelsUI();
}

async function uploadFiles(fileList) {
  for (const file of fileList) {
    const b64 = await new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => resolve(fr.result);
      fr.onerror = reject;
      fr.readAsDataURL(file);
    });
    const res = await fetch('/api/attachments/extract', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename: file.name, content_b64: b64 }),
    });
    const data = await res.json();
    if (!res.ok) { showToast(`Error en ${file.name}: ${data.error || res.statusText}`, 'err'); continue; }
    state.attachments.push(...(data.attachments || []));
    renderChips();
    showToast(`Adjuntado: ${file.name}`);
  }
}

async function uploadLocalFolder(fileList, explicitFolderName = '') {
  const SKIP_PARTS = new Set(['.git', 'node_modules', '__pycache__', '.venv', 'venv', 'dist', 'build', 'target']);
  const arr = Array.from(fileList || []);
  if (!arr.length) return;
  let folderName = explicitFolderName;
  const payloadFiles = [];
  for (const file of arr) {
    const rel = String(file.webkitRelativePath || file.relativePath || file.name).replace(/^\/+/, '');
    const parts = rel.split('/');
    if (!folderName && parts.length > 1) folderName = parts[0];
    if (parts.some(p => SKIP_PARTS.has(p) || (p.startsWith('.') && p !== '.'))) continue;
    if (file.size > 5 * 1024 * 1024) continue;
    if (payloadFiles.length >= 40) break;
    const b64 = await new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => resolve(fr.result);
      fr.onerror = reject;
      fr.readAsDataURL(file);
    });
    payloadFiles.push({ rel_path: parts.length > 1 ? parts.slice(1).join('/') : rel, content_b64: b64 });
  }
  if (!payloadFiles.length) return showToast('No se encontraron archivos legibles en la carpeta', 'err');
  showToast(`Leyendo carpeta local ${folderName || 'carpeta'} (${payloadFiles.length} archivos)...`);
  const res = await fetch('/api/attachments/folder', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ folder_name: folderName || 'carpeta-local', files: payloadFiles }),
  });
  const data = await res.json();
  if (!res.ok) return showToast(data.error || 'Error adjuntando carpeta local', 'err');
  state.attachments.push(...(data.attachments || []));
  renderChips();
  showToast(`Carpeta local adjuntada: ${folderName || 'carpeta-local'}`);
}

async function attachServerPath(rawPath) {
  const clean = String(rawPath || '').trim();
  if (!clean) return;
  const res = await fetch('/api/attachments/path', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: clean }),
  });
  const data = await res.json();
  if (!res.ok) return showToast(data.error || `Error leyendo ${clean}`, 'err');
  state.attachments.push(...(data.attachments || []));
  renderChips();
  showToast(`Adjuntado al contexto: ${clean}`);
}

async function collectDroppedEntryFiles(entry, prefix = '') {
  if (entry.isFile) {
    return new Promise((resolve) => {
      entry.file((file) => {
        try { Object.defineProperty(file, 'relativePath', { value: prefix ? `${prefix}/${file.name}` : file.name }); } catch (_) {}
        resolve([file]);
      }, () => resolve([]));
    });
  }
  if (entry.isDirectory) {
    const reader = entry.createReader();
    const out = [];
    const readBatch = () => new Promise((resolve) => {
      reader.readEntries(async (entries) => {
        if (!entries.length) return resolve();
        for (const child of entries) {
          const nested = await collectDroppedEntryFiles(child, prefix ? `${prefix}/${entry.name}` : entry.name);
          out.push(...nested);
          if (out.length >= 60) break;
        }
        await readBatch();
        resolve();
      }, () => resolve());
    });
    await readBatch();
    return out;
  }
  return [];
}

async function downloadExport(markdown, title, fmt) {
  const res = await fetch('/api/export', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ markdown, title, format: fmt }),
  });
  if (!res.ok) return showToast('Error exportando documento', 'err');
  const blob = await res.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${(title || 'deep-research').replace(/[^a-zA-Z0-9_-]+/g, '-').slice(0,50)}.${fmt}`;
  a.click();
  URL.revokeObjectURL(a.href);
  showToast(`Exportado .${fmt}`);
}

function appendReportCard(report) {
  switchView('chat');
  exitEmptyState();
  const card = document.createElement('div');
  card.className = 'report-card';
  const header = document.createElement('div');
  header.className = 'report-header';
  const meta = document.createElement('div');
  meta.style.cssText = 'font-size:12px;color:var(--muted);';
  meta.textContent = `${report.alias || state.selectedModel} · Rigor ${report.rigor_level || state.rigorLevel}/5`;
  const actions = document.createElement('div');
  actions.className = 'report-actions';

  const btnDocx = document.createElement('button');
  btnDocx.className = 'btn btn-primary';
  btnDocx.innerHTML = `${ICONS.download}<span>Exportar .docx</span>`;
  btnDocx.onclick = () => downloadExport(report.markdown || report.report_md, report.topic, 'docx');

  const btnMd = document.createElement('button');
  btnMd.className = 'btn';
  btnMd.innerHTML = `${ICONS.download}<span>Exportar .md</span>`;
  btnMd.onclick = () => downloadExport(report.markdown || report.report_md, report.topic, 'md');

  const btnCopy = document.createElement('button');
  btnCopy.className = 'btn';
  btnCopy.innerHTML = `${ICONS.copy}<span>Copiar</span>`;
  btnCopy.onclick = () => {
    navigator.clipboard?.writeText(report.markdown || report.report_md || '');
    showToast('Markdown copiado al portapapeles');
  };

  actions.append(btnDocx, btnMd, btnCopy);
  header.append(meta, actions);
  const body = document.createElement('div');
  body.className = 'md';
  body.innerHTML = renderMarkdown(report.markdown || report.report_md || '');
  card.append(header, body);
  $('feed').appendChild(card);
  $('feed').scrollTop = $('feed').scrollHeight;
}

async function startDeepResearchFlow(topic) {
  setDrPanelOpen(false);
  exitEmptyState();
  const model = state.selectedModel, depth = state.depth, rigor_level = state.rigorLevel;
  const provider = $('providerSelect').value, local_only = $('localOnlyChk').checked;
  const attachment_ids = state.attachments.map(a => a.id);

  const userDiv = document.createElement('div');
  userDiv.className = 'msg user';
  userDiv.textContent = (topic || '[Investigación sobre adjuntos]') +
    (state.attachments.length ? `\nAdjuntos: ${state.attachments.map(a => a.name).join(', ')}` : '');
  $('feed').appendChild(userDiv);

  const planCard = document.createElement('div');
  planCard.className = 'plan-card';
  planCard.innerHTML = `<div style="display:flex;align-items:center;gap:8px;font-size:13px;color:var(--text-soft);">${ICONS.loader}<span>Diseñando plan de investigación...</span></div>`;
  $('feed').appendChild(planCard);
  $('feed').scrollTop = $('feed').scrollHeight;

  const planRes = await fetch('/api/research/plan', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, topic, depth, rigor_level, local_only, attachment_ids }),
  });
  const planData = await planRes.json();
  if (!planRes.ok) {
    planCard.innerHTML = `<div class="dr-cap-bar err">${escHtml(cleanUiError(planData.message || planData.error))}</div>`;
    return;
  }
  const p = planData.plan;
  planCard.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
      <strong style="font-size:14px;">Plan de Deep Research (editable)</strong>
      <span class="tag-soft on">Rigor ${rigor_level}/5 · ${escHtml(depth)}</span>
    </div>
    <label>Título<input id="plTitle" value="${escHtml(p.title)}" /></label>
    <label>Secciones (una por línea)<textarea id="plSections" rows="4">${escHtml((p.sections || []).join('\n'))}</textarea></label>
    <label>Consultas iniciales (una por línea)<textarea id="plQueries" rows="3">${escHtml((p.queries || []).join('\n'))}</textarea></label>
    <div style="margin-top:14px;display:flex;gap:8px;">
      <button class="btn btn-primary" id="startResearchBtn">${ICONS.play}<span>Iniciar investigación</span></button>
      <button class="btn" id="cancelResearchBtn">Cancelar</button>
    </div>`;

  planCard.querySelector('#cancelResearchBtn').onclick = () => planCard.remove();
  planCard.querySelector('#startResearchBtn').onclick = async () => {
    setDrPanelOpen(false);
    const editedPlan = {
      ...p,
      title: planCard.querySelector('#plTitle').value.trim() || p.title,
      sections: planCard.querySelector('#plSections').value.split('\n').map(s => s.trim()).filter(Boolean),
      queries: planCard.querySelector('#plQueries').value.split('\n').map(s => s.trim()).filter(Boolean),
      local_only,
    };
    planCard.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;"><span class="status-dot loaded pulse"></span><strong style="font-size:14px;">Investigando: ${escHtml(editedPlan.title)}</strong></div>
      <div class="progress-bar"><div class="progress-fill" id="pFill"></div></div>
      <div class="timeline" id="pTimeline"></div>
      <div class="md streaming-md" id="pLive"></div>`;

    const startRes = await fetch('/api/research/start', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ plan_id: planData.plan_id, model, plan: editedPlan, depth, rigor_level, provider, local_only, attachment_ids }),
    });
    const startData = await startRes.json();
    if (!startRes.ok) {
      planCard.innerHTML = `<div class="dr-cap-bar err">${escHtml(cleanUiError(startData.message || startData.error))}</div>`;
      return;
    }
    state.attachments = []; renderChips();
    const fill = planCard.querySelector('#pFill'), timeline = planCard.querySelector('#pTimeline'), live = planCard.querySelector('#pLive');
    let rawDraft = '';
    const es = new EventSource(`/api/research/${startData.job_id}/events`);
    state.researchEs = es;
    state.researchJobId = startData.job_id;
    setGenerating(true);
    es.addEventListener('progress', (ev) => {
      const d = JSON.parse(ev.data);
      fill.style.width = `${Math.max(6, Math.round((d.progress || 0) * 100))}%`;
      const row = document.createElement('div'); row.className = 'timeline-row';
      row.innerHTML = `<span class="status-dot loaded"></span><span>${escHtml(d.message)}</span>`;
      timeline.appendChild(row);
      $('feed').scrollTop = $('feed').scrollHeight;
    });
    es.addEventListener('token', (ev) => {
      const d = JSON.parse(ev.data);
      rawDraft += d.text || '';
      live.innerHTML = renderMarkdown(rawDraft);
      $('feed').scrollTop = $('feed').scrollHeight;
    });
    es.addEventListener('done', (ev) => {
      es.close();
      state.researchEs = null;
      state.researchJobId = null;
      setGenerating(false);
      const report = JSON.parse(ev.data);
      planCard.remove();
      appendReportCard(report);
      loadHistory();
      refreshVramAndStatus();
      showToast('Investigación completada');
    });
    es.addEventListener('cancelled', () => {
      es.close();
      state.researchEs = null;
      state.researchJobId = null;
      setGenerating(false);
      live.classList.remove('streaming-md');
      planCard.insertAdjacentHTML('beforeend', '<div class="dr-cap-bar warn" style="margin-top:8px;">Investigación cancelada por el usuario.</div>');
    });
    es.addEventListener('error', (ev) => {
      es.close();
      state.researchEs = null;
      state.researchJobId = null;
      setGenerating(false);
      live.classList.remove('streaming-md');
      const rawMsg = ev.data ? (JSON.parse(ev.data).message || 'Error') : 'Conexión cerrada';
      planCard.insertAdjacentHTML('beforeend', formatErrorBoxHtml(rawMsg));
    });
  };
}

function setGenerating(active) {
  const next = Boolean(active);
  if (next !== state.isGenerating) setAppBusy(next ? 1 : -1);
  state.isGenerating = next;
  const composer = $('composer');
  if (composer) composer.classList.toggle('is-busy', state.isGenerating);
  updateScrollBottomBtn();
  const btn = $('sendBtn');
  if (!btn) return;
  btn.classList.toggle('stop', state.isGenerating);
  btn.innerHTML = state.isGenerating ? ICONS.stop : ICONS.send;
  btn.title = state.isGenerating ? 'Cancelar consulta (Esc)' : 'Enviar';
  btn.setAttribute('aria-label', btn.title);
  if (state.isGenerating) btn.disabled = false;
}

function cancelActiveGeneration() {
  if (!state.isGenerating) return;
  if (state.chatAbortCtrl) {
    try { state.chatAbortCtrl.abort(); } catch (_) {}
    state.chatAbortCtrl = null;
  }
  if (state.researchEs) {
    try { state.researchEs.close(); } catch (_) {}
    state.researchEs = null;
    if (state.researchJobId) {
      const cancelId = state.researchJobId;
      state.researchJobId = null;
      fetch(`/api/research/${encodeURIComponent(cancelId)}/cancel`, { method: 'POST' }).catch(() => {});
    }
    showToast('Investigación cancelada');
  }
  setGenerating(false);
}

function renderUserMsgNode(msgText, msgIndex, attachSuffix = '', msgAttachments = null) {
  const wrap = document.createElement('div');
  wrap.className = 'msg-user-wrap';
  wrap.dataset.msgIdx = String(msgIndex);
  const uDiv = document.createElement('div');
  uDiv.className = 'msg user';
  const atts = Array.isArray(msgAttachments) ? msgAttachments : [];
  if (atts.length) {
    const bar = document.createElement('div');
    bar.className = 'msg-att-bar';
    for (const a of atts) {
      if (a.kind === 'image' && a.thumbnail_url) {
        const img = document.createElement('img');
        img.className = 'msg-att-thumb';
        img.src = a.thumbnail_url;
        img.alt = a.name || 'imagen';
        img.title = a.name || 'imagen';
        bar.appendChild(img);
      } else {
        const chip = document.createElement('span');
        chip.className = 'msg-att-chip';
        chip.innerHTML = `${ICONS.file}<span>${escHtml(a.name || 'archivo')}</span>`;
        bar.appendChild(chip);
      }
    }
    uDiv.appendChild(bar);
    const txtSpan = document.createElement('div');
    txtSpan.textContent = msgText;
    uDiv.appendChild(txtSpan);
  } else {
    uDiv.textContent = msgText + attachSuffix;
  }
  const actions = document.createElement('div');
  actions.className = 'msg-actions';
  const rewindBtn = document.createElement('button');
  rewindBtn.type = 'button';
  rewindBtn.className = 'msg-act-btn';
  rewindBtn.title = 'Volver atrás a este mensaje y editarlo';
  rewindBtn.innerHTML = `${ICONS.undo}<span>Volver aquí</span>`;
  rewindBtn.onclick = () => rewindToTurn(msgIndex);
  actions.appendChild(rewindBtn);
  wrap.append(uDiv, actions);
  return wrap;
}

function showUiModal({ title = 'Confirmar', message = '', mode = 'confirm', defaultValue = '', placeholder = '', confirmLabel = 'Aceptar', danger = false } = {}) {
  const overlay = $('uiModalOverlay');
  if (!overlay) {
    return Promise.resolve(mode === 'prompt' ? defaultValue : true);
  }
  const titleEl = $('uiModalTitle');
  const bodyEl = $('uiModalBody');
  const inputEl = $('uiModalInput');
  const cancelBtn = $('uiModalCancel');
  const confirmBtn = $('uiModalConfirm');
  titleEl.textContent = title;
  bodyEl.textContent = message;
  bodyEl.style.display = message ? 'block' : 'none';
  inputEl.style.display = mode === 'prompt' ? 'block' : 'none';
  inputEl.value = defaultValue || '';
  inputEl.placeholder = placeholder || '';
  confirmBtn.textContent = confirmLabel;
  confirmBtn.className = danger ? 'btn btn-danger' : 'btn btn-primary';
  overlay.classList.add('open');

  return new Promise((resolve) => {
    const cleanup = (val) => {
      overlay.classList.remove('open');
      cancelBtn.onclick = null;
      confirmBtn.onclick = null;
      overlay.onclick = null;
      document.removeEventListener('keydown', onKey);
      resolve(val);
    };
    const onKey = (ev) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        cleanup(mode === 'prompt' ? null : false);
      } else if (ev.key === 'Enter' && mode === 'prompt') {
        ev.preventDefault();
        cleanup(inputEl.value);
      }
    };
    cancelBtn.onclick = () => cleanup(mode === 'prompt' ? null : false);
    confirmBtn.onclick = () => cleanup(mode === 'prompt' ? inputEl.value : true);
    overlay.onclick = (ev) => {
      if (ev.target === overlay) cleanup(mode === 'prompt' ? null : false);
    };
    document.addEventListener('keydown', onKey);
    setTimeout(() => {
      if (mode === 'prompt') {
        inputEl.focus();
        inputEl.select();
      } else {
        confirmBtn.focus();
      }
    }, 20);
  });
}
function uiConfirm(message, opts = {}) {
  return showUiModal({ mode: 'confirm', title: opts.title || 'Confirmar acción', message, confirmLabel: opts.confirmLabel || 'Confirmar', danger: Boolean(opts.danger) });
}
function uiPrompt(message, defaultValue = '', opts = {}) {
  return showUiModal({ mode: 'prompt', title: opts.title || 'Editar', message, defaultValue, placeholder: opts.placeholder || '', confirmLabel: opts.confirmLabel || 'Guardar' });
}

function renderAssistantMsgNode(m, msgIndex, isLast) {
  const aDiv = document.createElement('div');
  aDiv.className = 'msg assistant';
  aDiv.dataset.msgIdx = String(msgIndex);
  const parsed = splitThinkBlocks(m.content || '');
  const effThinking = [m.thinking || '', parsed.thinking || ''].filter(Boolean).join('\n\n');
  const thHtml = effThinking
    ? `<details class="thinking"><summary><span class="th-chev">${ICONS.chevRight}</span><span class="th-label">Razonamiento</span></summary><pre class="th-body">${escHtml(effThinking)}</pre></details>`
    : '';
  const bodyHtml = parsed.body && parsed.body.trim()
    ? renderMarkdown(parsed.body)
    : '<div class="msg-stopped-tag">Se ha interrumpido la ejecución o el modelo no devolvió respuesta visible. Pulsa Regenerar para reintentar.</div>';
  aDiv.innerHTML = `<div class="msg-role-bar"><span class="status-dot loaded"></span><span>${escHtml(m.model || state.selectedModel)}</span></div>${thHtml}<div class="md">${bodyHtml}</div>`;
  const actions = document.createElement('div');
  actions.className = 'msg-actions';
  const copyBtn = document.createElement('button');
  copyBtn.type = 'button';
  copyBtn.className = 'msg-act-btn';
  copyBtn.innerHTML = `${ICONS.copy}<span>Copiar</span>`;
  copyBtn.onclick = () => {
    navigator.clipboard?.writeText(parsed.body || '');
    showToast('Respuesta copiada');
  };
  actions.appendChild(copyBtn);
  if (msgIndex > 0 && state.messages[msgIndex - 1]?.role === 'user') {
    const regenBtn = document.createElement('button');
    regenBtn.type = 'button';
    regenBtn.className = 'msg-act-btn';
    regenBtn.title = isLast ? 'Volver a generar esta respuesta con el modelo activo' : 'Regenerar desde aquí con el modelo activo';
    regenBtn.innerHTML = `${ICONS.refresh}<span>Regenerar</span>`;
    regenBtn.onclick = () => regenerateLastTurn(msgIndex - 1);
    actions.appendChild(regenBtn);
  }
  aDiv.appendChild(actions);
  return aDiv;
}

function updateCtxUsagePill() {
  const pill = $('ctxUsagePill');
  const expBtn = $('exportChatBtn');
  if (expBtn) expBtn.style.display = (state.activeView === 'chat' && state.messages.length > 0) ? 'grid' : 'none';
  if (!pill) return;
  const cur = getSelectedModelObj();
  const maxCtx = (cur && cur.ctx_size && cur.ctx_size > 0) ? cur.ctx_size : 8192;
  let chars = ($('promptInput')?.value || '').length + (state.chatSystemPrompt || '').length;
  for (const m of state.messages) chars += String(m.content || '').length + 24;
  for (const a of state.attachments) chars += Math.min(20000, Number(a.chars || 400));
  const estTok = Math.round(chars / 3.6);
  const fmtT = (n) => n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
  const fmtMax = maxCtx >= 1024 ? `${Math.round(maxCtx / 1024)}k` : String(maxCtx);
  pill.textContent = `${fmtT(estTok)} / ${fmtMax}`;
  pill.classList.toggle('warn', estTok > maxCtx * 0.72);
  pill.title = `Contexto estimado: ~${estTok} de ${maxCtx} tokens`;
}

function exportCurrentChatMd() {
  if (!state.messages.length) return showToast('No hay mensajes para exportar', 'err');
  const firstUser = state.messages.find(m => m.role === 'user');
  const title = (firstUser ? String(firstUser.content || '') : 'conversacion').replace(/\s+/g, ' ').trim().slice(0, 60) || 'conversacion';
  const lines = [`# ${title}`, ''];
  for (const m of state.messages) {
    const who = m.role === 'user' ? '## Usuario' : `## Asistente (${m.model || state.selectedModel || 'llmctl'})`;
    const bodyTxt = m.role === 'assistant' ? splitThinkBlocks(m.content || '').body : String(m.content || '');
    lines.push(who, '', bodyTxt, '');
  }
  const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${title.replace(/[^a-zA-Z0-9_-]+/g, '-').slice(0, 48) || 'chat'}.md`;
  a.click();
  URL.revokeObjectURL(a.href);
  showToast('Conversación exportada (.md)');
}

function renderConvMetaBar() {
  const bar = $('convMetaBar');
  if (!bar) return;
  if (!state.messages.length || state.activeView !== 'chat') {
    bar.style.display = 'none';
    return;
  }
  bar.style.display = 'flex';
  const meta = state.currentConvMeta || {};
  const firstUser = state.messages.find(m => m.role === 'user');
  const fallbackTitle = (firstUser ? String(firstUser.content || '') : 'Conversación')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 72) || 'Conversación';
  const titleEl = $('convMetaTitle');
  if (titleEl) titleEl.textContent = meta.title || fallbackTitle;

  const projEl = $('convMetaProject');
  const activeProj = getActiveProjectObj();
  if (projEl) {
    if (activeProj) {
      projEl.style.display = 'inline-flex';
      projEl.textContent = activeProj.name;
      projEl.onclick = () => openProjectWorkspace(activeProj.id);
    } else {
      projEl.style.display = 'none';
      projEl.onclick = null;
    }
  }

  const dateEl = $('convMetaDate');
  if (dateEl) {
    if (state.tempChat) {
      dateEl.textContent = 'Chat temporal (no guardado)';
    } else {
      const upd = formatConvFullDate(meta.updated_at || meta.created_at);
      const cre = formatConvFullDate(meta.created_at);
      if (cre && upd && cre !== upd) {
        dateEl.textContent = `Creada ${cre} · Actualizada ${upd}`;
      } else if (upd) {
        dateEl.textContent = upd;
      } else {
        dateEl.textContent = 'Hoy';
      }
    }
  }
  const cntEl = $('convMetaCount');
  if (cntEl) cntEl.textContent = `${state.messages.length} msgs`;

  const moveSel = $('convMetaProjectSelect');
  if (moveSel) {
    const canMove = Boolean(!state.tempChat && state.currentConvId && ((state.projects || []).length > 0 || state.activeProjectId));
    moveSel.style.display = canMove ? 'inline-block' : 'none';
    if (canMove) {
      const curPid = state.activeProjectId || meta.project_id || '';
      moveSel.innerHTML = `<option value="">Sin proyecto</option>` + (state.projects || []).map(
        p => `<option value="${escHtml(p.id)}">${escHtml(p.name)}</option>`
      ).join('');
      moveSel.value = curPid;
      moveSel.onchange = async () => {
        const targetPid = moveSel.value || '';
        const cid = state.currentConvId;
        if (!cid) return;
        moveSel.disabled = true;
        try {
          const r = await fetch(`/api/conversations/${encodeURIComponent(cid)}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ project_id: targetPid }),
          });
          const d = await r.json();
          if (!r.ok) {
            showToast(d.error || 'No se pudo mover la conversación', 'err');
            moveSel.value = curPid;
            return;
          }
          state.activeProjectId = targetPid || null;
          if (state.currentConvMeta) state.currentConvMeta.project_id = targetPid;
          renderConvMetaBar();
          await Promise.all([loadProjects(), loadHistoryList()]);
          const destObj = (state.projects || []).find(p => p.id === targetPid);
          showToast(destObj ? `Movida a «${destObj.name}»` : 'Movida a conversaciones generales', 'ok');
        } catch (_) {
          moveSel.value = curPid;
          showToast('Error al mover la conversación', 'err');
        } finally {
          moveSel.disabled = false;
        }
      };
    }
  }

  const renBtn = $('convMetaRenameBtn');
  if (renBtn) {
    renBtn.style.display = (!state.tempChat && state.currentConvId) ? 'inline-grid' : 'none';
    renBtn.onclick = () => {
      if (state.currentConvId) {
        renameConversation(state.currentConvId, meta.title || fallbackTitle, state.activeProjectId || '');
      }
    };
  }
}

function renderFeedFromState() {
  const feed = $('feed');
  feed.innerHTML = '';
  if (!state.messages.length) {
    $('mainEl').classList.add('empty-state');
    feed.innerHTML = renderHeroHtml();
    bindHeroQuickPrompts();
    startHeroTypewriter();
    renderConvMetaBar();
    updateCtxUsagePill();
    updateScrollBottomBtn();
    return;
  }
  exitEmptyState();
  renderConvMetaBar();
  state.messages.forEach((m, idx) => {
    const isLast = idx === state.messages.length - 1;
    if (m.role === 'user') {
      feed.appendChild(renderUserMsgNode(m.content || '', idx, '', m.attachments || null));
    } else {
      feed.appendChild(renderAssistantMsgNode(m, idx, isLast));
    }
  });
  feed.scrollTop = feed.scrollHeight;
  updateCtxUsagePill();
}

async function rewindToTurn(msgIndex) {
  if (state.isGenerating) cancelActiveGeneration();
  if (msgIndex < 0 || msgIndex >= state.messages.length) return;
  const target = state.messages[msgIndex];
  const prevText = target && target.role === 'user' ? String(target.content || '') : '';
  state.messages = state.messages.slice(0, msgIndex);
  renderFeedFromState();
  const ta = $('promptInput');
  if (ta) {
    ta.value = prevText;
    ta.style.height = 'auto';
    ta.style.height = `${Math.min(180, ta.scrollHeight)}px`;
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
  }
  if (!state.tempChat && state.currentConvId) {
    if (state.messages.length) {
      await persistCurrentConversation(state.selectedModel);
    } else {
      const staleId = state.currentConvId;
      state.currentConvId = null;
      await fetch(`/api/conversations/${encodeURIComponent(staleId)}`, { method: 'DELETE' }).catch(() => {});
      loadConversations();
      if (state.activeProjectId) loadProjectFolderConversations(state.activeProjectId);
    }
  }
  showToast('Has vuelto atrás en la conversación');
}

async function regenerateLastTurn(userIdx) {
  if (state.isGenerating) cancelActiveGeneration();
  const target = state.messages[userIdx];
  if (!target || target.role !== 'user') return;
  const promptText = String(target.content || '');
  state.messages = state.messages.slice(0, userIdx);
  renderFeedFromState();
  await sendChat(promptText);
}

async function sendChat(text) {
  setDrPanelOpen(false);
  exitEmptyState();
  const model = state.selectedModel;
  const attachment_ids = state.attachments.map(a => a.id);
  const attPreviews = state.attachments.map(a => ({
    name: a.name || 'archivo',
    kind: a.kind || 'file',
    thumbnail_url: (a.kind === 'image' && a.thumbnail_url && a.thumbnail_url.length < 250000) ? a.thumbnail_url : '',
  }));
  const userIdx = state.messages.length;
  state.messages.push({ role: 'user', content: text, ...(attPreviews.length ? { attachments: attPreviews } : {}) });

  $('feed').appendChild(renderUserMsgNode(text, userIdx, '', attPreviews));

  const aDiv = document.createElement('div');
  aDiv.className = 'msg assistant';
  aDiv.innerHTML = `
    <div class="msg-role-bar">
      <span class="status-dot loaded pulse"></span>
      <span>${escHtml(model)}</span>
      <span class="stream-phase-pill" data-phase="connect"><span class="eq-bars" aria-hidden="true"><i></i><i></i><i></i></span><span class="phase-txt">Conectando...</span></span>
    </div>
    <div class="mcp-activity"></div>
    <details class="thinking" style="display:none"><summary><span class="th-chev">${ICONS.chevRight}</span><span class="th-label">Razonamiento</span></summary><pre class="th-body"></pre></details>
    <div class="typing-dots"><span></span><span></span><span></span></div>
    <div class="md"></div>`;
  $('feed').appendChild(aDiv);
  const roleDot = aDiv.querySelector('.status-dot');
  const phasePill = aDiv.querySelector('.stream-phase-pill');
  const setStreamPhase = (label, stateKind = 'live') => {
    if (!phasePill) return;
    phasePill.classList.remove('done', 'err');
    if (stateKind === 'done') {
      phasePill.classList.add('done');
      phasePill.innerHTML = `${ICONS.check}<span class="phase-txt">${escHtml(label)}</span>`;
    } else if (stateKind === 'err') {
      phasePill.classList.add('err');
      phasePill.innerHTML = `${ICONS.x}<span class="phase-txt">${escHtml(label)}</span>`;
    } else {
      const txtEl = phasePill.querySelector('.phase-txt');
      if (txtEl && phasePill.querySelector('.eq-bars')) {
        txtEl.textContent = label;
      } else {
        phasePill.innerHTML = `<span class="eq-bars" aria-hidden="true"><i></i><i></i><i></i></span><span class="phase-txt">${escHtml(label)}</span>`;
      }
    }
  };
  const chatStartAt = performance.now();
  const mcpAct = aDiv.querySelector('.mcp-activity');
  const thBox = aDiv.querySelector('.thinking');
  const thLabel = aDiv.querySelector('.th-label');
  const thPre = aDiv.querySelector('.th-body');
  const dots = aDiv.querySelector('.typing-dots');
  const mdDiv = aDiv.querySelector('.md');
  $('feed').scrollTop = $('feed').scrollHeight;

  state.attachments = []; renderChips();

  const abortCtrl = new AbortController();
  state.chatAbortCtrl = abortCtrl;
  setGenerating(true);

  let full = '', thinking = '', wasAborted = false, sawFirstEvent = false;
  let sawDoneEvent = false, hadStreamError = false;
  let thinkStartAt = 0, thinkDoneAt = 0;
  const onBeforeUnload = () => {
    if (state.tempChat || !state.messages.length) return;
    const partialParsed = splitThinkBlocks(full);
    const partialThink = [thinking, partialParsed.thinking].filter(Boolean).join('\n\n');
    const interruptedBody = partialParsed.body
      ? `${partialParsed.body}\n\n---\n_Se ha interrumpido la ejecución._`
      : 'Se ha interrumpido la ejecución.';
    const firstUser = state.messages.find(m => m.role === 'user');
    const title = (firstUser ? firstUser.content : 'Conversación').replace(/\s+/g, ' ').trim().slice(0, 72) || 'Conversación';
    const payload = JSON.stringify({
      id: state.currentConvId,
      title,
      model,
      messages: [
        ...state.messages,
        { role: 'assistant', content: interruptedBody, thinking: partialThink, model },
      ],
      project_id: state.activeProjectId || '',
    });
    try {
      fetch('/api/conversations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: payload,
        keepalive: true,
      });
    } catch (_) {}
  };
  window.addEventListener('beforeunload', onBeforeUnload);
  try {
    const selModelObj = ((state.cfg && state.cfg.models) || []).find(m => m.alias === model);
    if (selModelObj && !selModelObj.is_hybrid_node && selModelObj.router_status !== 'loaded') {
      const loadPill = document.createElement('span');
      loadPill.id = 'chatAutoLoadPill';
      loadPill.className = 'mcp-pill';
      const memLbl = (state.cfg && state.cfg.hardware && state.cfg.hardware.memory_label) || 'memoria';
      loadPill.innerHTML = `${ICONS.loader}<span>Cargando ${escHtml(model)} en ${escHtml(memLbl)}...</span>`;
      mcpAct.appendChild(loadPill);
      setStreamPhase(`Cargando en ${memLbl}...`, 'live');
    }
    const assistantMode = state.pendingAssistantMode || '';
    state.pendingAssistantMode = '';
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      signal: abortCtrl.signal,
      body: JSON.stringify({
        model,
        messages: state.messages.map(m => ({ role: m.role, content: m.content })),
        attachment_ids,
        ephemeral: state.tempChat,
        project_id: state.activeProjectId || '',
        conversation_id: state.currentConvId || '',
        ...(assistantMode ? { assistant_mode: assistantMode } : {}),
        ...(state.reasoningEffort && state.reasoningEffort !== 'auto' ? { reasoning_effort: state.reasoningEffort } : {}),
        ...(state.chatTempCustom ? { temperature: state.chatTemp } : {}),
        ...(state.chatSystemPrompt.trim() ? { system_prompt: state.chatSystemPrompt.trim() } : {}),
      }),
    });
    if (!res.ok) {
      let errMsg = res.statusText || 'Error en la consulta';
      try { const ed = await res.json(); errMsg = ed.error || ed.message || errMsg; } catch (_) {}
      dots.style.display = 'none';
      mdDiv.innerHTML = formatErrorBoxHtml(errMsg);
      return;
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    let renderRaf = null;
    const renderStreamState = (isFinal = false) => {
      const pinned = isFeedNearBottom();
      const parsed = splitThinkBlocks(full);
      const combinedThink = [thinking, parsed.thinking].filter(Boolean).join('\n\n');
      if (combinedThink) {
        if (!thinkStartAt) thinkStartAt = performance.now();
        thBox.style.display = 'block';
        thPre.textContent = combinedThink;
        const stillThinking = !isFinal && !parsed.body;
        thBox.classList.toggle('is-thinking', stillThinking);
        if (stillThinking) {
          thLabel.textContent = 'Pensando... (pulsa para ver)';
        } else {
          if (!thinkDoneAt) thinkDoneAt = performance.now();
          const sec = Math.max(0.1, (thinkDoneAt - thinkStartAt) / 1000);
          thLabel.textContent = sec >= 0.4 ? `Razonamiento · ${sec.toFixed(1)} s` : 'Razonamiento';
        }
      }
      if (parsed.body) mdDiv.innerHTML = renderMarkdown(parsed.body);
      scrollFeedIfPinned(pinned);
    };
    const scheduleStreamRender = () => {
      if (renderRaf) return;
      renderRaf = requestAnimationFrame(() => {
        renderRaf = null;
        renderStreamState();
      });
    };
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split('\n\n'); buf = parts.pop() || '';
      for (const blk of parts) {
        const evLine = blk.split('\n').find(l => l.startsWith('event:'));
        const dtLine = blk.split('\n').find(l => l.startsWith('data:'));
        if (!evLine || !dtLine) continue;
        const evName = evLine.slice(6).trim(), data = JSON.parse(dtLine.slice(5).trim());
        if (evName === 'status') {
          const stTxt = String(data.text || '').trim();
          if (stTxt) {
            const existingLoadPill = mcpAct.querySelector('#chatAutoLoadPill');
            if (existingLoadPill) existingLoadPill.remove();
            const sp = document.createElement('span');
            sp.className = 'mcp-pill done';
            sp.innerHTML = `${ICONS.check}<span>${escHtml(stTxt)}</span>`;
            mcpAct.appendChild(sp);
            if (stTxt.toLowerCase().includes('seguridad de memoria')) {
              showToast(stTxt, 'warn');
            }
            refreshVramAndStatus();
          }
          continue;
        }
        if (!sawFirstEvent && (evName === 'token' || evName === 'thinking')) {
          const existingLoadPill = mcpAct.querySelector('#chatAutoLoadPill');
          if (existingLoadPill) existingLoadPill.remove();
          sawFirstEvent = true;
          refreshVramAndStatus();
        }
        if (evName === 'tool') {
          const pinned = isFeedNearBottom();
          dots.style.display = 'none';
          setStreamPhase(data.status === 'done' ? 'Procesando resultado...' : `Usando ${data.tool || 'herramienta'}...`, 'live');
          const pillId = `mcp_${data.server}_${data.tool}`.replace(/[^a-zA-Z0-9_]/g, '_');
          let pill = mcpAct.querySelector(`#${pillId}`);
          if (!pill) { pill = document.createElement('span'); pill.id = pillId; mcpAct.appendChild(pill); }
          pill.className = `mcp-pill ${data.status === 'done' ? 'done' : ''}`;
          pill.innerHTML = `${data.status === 'done' ? ICONS.check : ICONS.loader}<span>MCP ${escHtml(data.server)} · ${escHtml(data.tool)}</span>`;
          if (data.status === 'done' && data.tool === 'create_scheduled_task') {
            loadSchedules();
            pushAppNotification({
              title: 'Tarea programada creada',
              body: data.preview || 'Guardada y activa en Programado.',
              kind: 'ok',
              view: 'scheduled',
            });
          }
          scrollFeedIfPinned(pinned);
        } else if (evName === 'thinking') {
          dots.style.display = 'none';
          thBox.style.display = 'block';
          setStreamPhase('Razonando...', 'live');
          thinking += data.text || '';
          scheduleStreamRender();
        } else if (evName === 'token') {
          dots.style.display = 'none';
          mdDiv.classList.add('streaming-md');
          setStreamPhase('Escribiendo...', 'live');
          full += data.text || '';
          scheduleStreamRender();
        } else if (evName === 'done') {
          sawDoneEvent = true;
        } else if (evName === 'error') {
          hadStreamError = true;
          const pinned = isFeedNearBottom();
          dots.style.display = 'none';
          setStreamPhase('Error', 'err');
          mdDiv.innerHTML = formatErrorBoxHtml(data.message);
          scrollFeedIfPinned(pinned);
        }
      }
    }
    if (renderRaf) {
      cancelAnimationFrame(renderRaf);
      renderRaf = null;
    }
    renderStreamState(true);
  } catch (err) {
    if (err && err.name === 'AbortError') {
      wasAborted = true;
    } else {
      dots.style.display = 'none';
      mdDiv.innerHTML = formatErrorBoxHtml(err?.message || 'Error de conexión');
    }
  } finally {
    window.removeEventListener('beforeunload', onBeforeUnload);
    state.chatAbortCtrl = null;
    setGenerating(false);
    dots.style.display = 'none';
    mdDiv.classList.remove('streaming-md');
    roleDot.classList.remove('pulse');
    const elapsedSec = Math.max(0.1, (performance.now() - chatStartAt) / 1000);
    if (wasAborted) {
      setStreamPhase('Detenido', 'err');
    } else if (hadStreamError) {
      setStreamPhase('Error', 'err');
    } else {
      setStreamPhase(`Listo · ${elapsedSec.toFixed(1)} s`, 'done');
    }
  }

  const finalParsed = splitThinkBlocks(full);
  let finalBody = finalParsed.body;
  const finalThinking = [thinking, finalParsed.thinking].filter(Boolean).join('\n\n');

  if (wasAborted) {
    if (finalBody || finalThinking) {
      const stoppedContent = finalBody
        ? `${finalBody}\n\n---\n_Se ha interrumpido la ejecución._`
        : 'Se ha interrumpido la ejecución.';
      state.messages.push({ role: 'assistant', content: stoppedContent, thinking: finalThinking, model });
      renderFeedFromState();
      await persistCurrentConversation(model);
    } else {
      aDiv.remove();
      // Restore user's prompt so they can tweak or go back immediately
      const popped = state.messages.pop();
      renderFeedFromState();
      if (popped && popped.role === 'user') {
        const ta = $('promptInput');
        if (ta && !ta.value) {
          ta.value = popped.content || '';
          ta.style.height = 'auto';
          ta.style.height = `${Math.min(180, ta.scrollHeight)}px`;
          ta.focus();
        }
      }
    }
    showToast('Consulta cancelada');
  } else if (!hadStreamError) {
    if (!sawDoneEvent) {
      finalBody = finalBody
        ? `${finalBody}\n\n---\n_Se ha interrumpido la ejecución._`
        : 'Se ha interrumpido la ejecución.';
    } else if (!finalBody.trim()) {
      finalBody = 'El modelo no devolvió una respuesta visible. Pulsa **Regenerar** para reintentar.';
    }
    state.messages.push({ role: 'assistant', content: finalBody, thinking: finalThinking, model });
    renderFeedFromState();
    await persistCurrentConversation(model);
  }
  refreshVramAndStatus();
  if (state.pendingVersionReload) {
    state.pendingVersionReload = false;
    showToast('Actualizando a la nueva versión de llmctl...', 'ok');
    setTimeout(() => window.location.reload(), 600);
  }
}

async function persistCurrentConversation(model) {
  if (state.tempChat || !state.messages.length) return;
  const firstUser = state.messages.find(m => m.role === 'user');
  const title = (firstUser ? firstUser.content : 'Conversación').replace(/\s+/g, ' ').trim().slice(0, 72) || 'Conversación';
  try {
    const r = await fetch('/api/conversations', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id: state.currentConvId,
        title,
        model,
        messages: state.messages,
        project_id: state.activeProjectId || '',
      }),
    });
    if (r.ok) {
      const d = await r.json();
      if (d.conversation && d.conversation.id) {
        state.currentConvId = d.conversation.id;
        state.currentConvMeta = {
          title: d.conversation.title || title,
          created_at: d.conversation.created_at || '',
          updated_at: d.conversation.updated_at || '',
        };
        renderConvMetaBar();
      }
      loadConversations();
      if (state.activeProjectId) {
        state.openProjectFolders[state.activeProjectId] = true;
        loadProjects();
        loadProjectFolderConversations(state.activeProjectId);
      }
    }
  } catch (_) {}
}

async function renameConversation(convId, currentTitle, projectId = '') {
  const nextTitle = await uiPrompt('Nuevo nombre de la conversación:', currentTitle || '', { title: 'Renombrar conversación', placeholder: 'Título de la conversación' });
  if (nextTitle === null) return;
  const clean = nextTitle.trim();
  if (!clean || clean === (currentTitle || '').trim()) return;
  try {
    const res = await fetch(`/api/conversations/${convId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: clean }),
    });
    const d = await res.json();
    if (!res.ok) return showToast(d.error || 'No se pudo renombrar la conversación', 'err');
    if (state.currentConvId === convId && state.currentConvMeta) {
      state.currentConvMeta.title = clean;
      renderConvMetaBar();
    }
    showToast('Conversación renombrada');
    loadConversations();
    if (projectId) {
      await loadProjectFolderConversations(projectId);
    }
  } catch (_) {
    showToast('Error de red al renombrar', 'err');
  }
}

async function loadConversations() {
  try {
    const q = ($('convFilter')?.value || '').trim();
    const qs = new URLSearchParams({ limit: String(state.convLimit), offset: '0' });
    if (q) qs.set('q', q);
    else qs.set('project_id', '');
    const res = await fetch(`/api/conversations?${qs.toString()}`);
    const data = await res.json();
    state.conversations = data.conversations || [];
    state.convTotal = typeof data.total === 'number' ? data.total : state.conversations.length;
    state.convHasMore = Boolean(data.has_more);
    $('convCount').textContent = String(state.convTotal);
    renderConversationList();
  } catch (_) {}
}

function renderConversationList() {
  const list = $('convList');
  if (!list) return;
  list.innerHTML = '';
  const items = state.conversations || [];
  const hasSearch = Boolean(($('convFilter')?.value || '').trim());
  if (!items.length) {
    list.innerHTML = `<div style="font-size:12px;color:var(--muted);padding:6px 8px;">${hasSearch ? 'Sin coincidencias por nombre o contenido' : 'Sin conversaciones guardadas'}</div>`;
    return;
  }
  let lastBucket = '';
  for (const c of items) {
    const stamp = c.updated_at || c.created_at || '';
    if (!hasSearch) {
      const bucket = getConvDateBucket(stamp);
      if (bucket !== lastBucket) {
        lastBucket = bucket;
        const grp = document.createElement('div');
        grp.className = 'conv-date-group';
        grp.textContent = bucket;
        list.appendChild(grp);
      }
    }
    const item = document.createElement('div');
    item.className = `history-item ${c.id === state.currentConvId ? 'active' : ''}`;
    const body = document.createElement('div');
    body.className = 'history-body';
    const shortDate = formatConvShortTime(stamp);
    const fullDate = formatConvFullDate(stamp);
    const srcBadge = c.match_source === 'rag' ? ' · RAG' : (c.match_source === 'content' ? ' · texto' : '');
    const snippetHtml = c.match_snippet ? `<div class="history-snippet">${escHtml(c.match_snippet)}</div>` : '';
    body.title = fullDate ? `${c.title}\n${fullDate}` : c.title;
    body.innerHTML = `
      <div class="conv-row-head">
        <div class="history-title">${escHtml(c.title)}</div>
        ${shortDate ? `<span class="conv-time-tag" title="${escHtml(fullDate)}">${escHtml(shortDate)}</span>` : ''}
      </div>
      <div class="history-meta"><span class="conv-model-dot"></span><span class="conv-model-name" title="${escHtml(c.model || 'chat')}">${escHtml(c.model || 'chat')}</span><span style="flex-shrink:0;">·</span><span class="conv-msg-count">${c.message_count || 0} msgs${srcBadge}</span></div>
      ${snippetHtml}`;
    body.onclick = () => openConversation(c.id);
    const acts = document.createElement('div');
    acts.className = 'history-actions';
    const renBtn = document.createElement('button');
    renBtn.type = 'button';
    renBtn.className = 'history-act';
    renBtn.title = 'Renombrar conversación';
    renBtn.innerHTML = ICONS.edit;
    renBtn.onclick = (e) => {
      e.stopPropagation();
      renameConversation(c.id, c.title, c.project_id || '');
    };
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'history-del';
    delBtn.title = 'Eliminar conversación';
    delBtn.innerHTML = ICONS.trash;
    delBtn.onclick = async (e) => {
      e.stopPropagation();
      await fetch(`/api/conversations/${c.id}`, { method: 'DELETE' });
      if (state.currentConvId === c.id) resetToEmptyState();
      loadConversations();
      loadMemory();
      showToast('Conversación eliminada');
    };
    acts.append(renBtn, delBtn);
    item.append(body, acts);
    list.appendChild(item);
  }
  const remaining = Math.max(0, state.convTotal - items.length);
  if (state.convHasMore || (state.convLimit > 6 && items.length > 6)) {
    const row = document.createElement('div');
    row.className = 'sb-more-row';
    if (state.convHasMore && remaining > 0) {
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'sb-more-btn';
      more.textContent = `Ver más (${remaining} más)`;
      more.onclick = () => { state.convLimit += 15; loadConversations(); };
      row.appendChild(more);
    }
    if (state.convLimit > 6 && items.length > 6) {
      const less = document.createElement('button');
      less.type = 'button';
      less.className = 'sb-more-btn';
      less.textContent = 'Menos';
      less.onclick = () => { state.convLimit = 6; loadConversations(); };
      row.appendChild(less);
    }
    list.appendChild(row);
  }
}

async function openConversation(convId) {
  if (state.isGenerating) cancelActiveGeneration();
  const res = await fetch(`/api/conversations/${convId}`);
  if (!res.ok) return showToast('No se pudo cargar la conversación', 'err');
  const conv = await res.json();
  state.tempChat = false;
  state.currentConvId = conv.id;
  state.currentConvMeta = {
    title: conv.title || 'Conversación',
    created_at: conv.created_at || '',
    updated_at: conv.updated_at || '',
  };
  state.activeProjectId = conv.project_id || '';
  state.messages = (conv.messages || []).map(m => ({ ...m, model: m.model || conv.model || state.selectedModel }));
  if (conv.model) state.selectedModel = conv.model;
  updateTempChatUI();
  switchView('chat');
  renderModelsUI();
  renderProjectsSidebar();
  renderConversationList();
  renderFeedFromState();
}

async function handleSubmit() {
  if (state.isGenerating) {
    cancelActiveGeneration();
    return;
  }
  closeSlashMenu();
  closeAtMenu();
  const txt = $('promptInput').value.trim();
  if (!txt && state.attachments.length === 0) return;
  $('promptInput').value = ''; $('promptInput').style.height = 'auto';
  if (state.drMode) await startDeepResearchFlow(txt);
  else await sendChat(txt);
}

/* Scheduled Tasks View */
function renderClockSettings(clock) {
  if (!clock) return;
  state.schedClock = clock;
  const disp = $('schedClockDisplay');
  if (disp) {
    const offTxt = clock.offset_minutes ? ` (ajuste ${clock.offset_minutes > 0 ? '+' : ''}${clock.offset_minutes} min)` : '';
    const tzLabel = clock.effective_timezone || clock.timezone || 'local';
    disp.textContent = `${clock.effective_now || clock.now_iso || '--:--'} · ${tzLabel}${offTxt}`;
  }
  const sel = $('schedTzSelect');
  if (sel) {
    const zones = Array.isArray(clock.common_timezones) && clock.common_timezones.length
      ? [...clock.common_timezones]
      : ['', 'UTC', 'Europe/Madrid'];
    const cur = clock.timezone || '';
    if (!zones.includes(cur)) zones.unshift(cur);
    sel.innerHTML = zones.map(z =>
      `<option value="${escHtml(z)}">${!z ? 'Hora local del sistema' : escHtml(z)}</option>`
    ).join('');
    sel.value = cur;
  }
  const dtInput = $('schedClockTarget');
  if (dtInput && (clock.effective_now || clock.now_iso) && !dtInput.value) {
    dtInput.value = String(clock.effective_now || clock.now_iso).replace(' ', 'T').slice(0, 16);
  }
}

function taskScopeQuery(t) {
  if (!t) return '';
  if (t.scope === 'global') return '?scope=global';
  if (t.owner_user_id) return `?user_id=${encodeURIComponent(t.owner_user_id)}`;
  return '';
}

function taskStateKey(t) {
  if (!t) return '';
  return t.scope === 'global' ? `global:${t.id}` : `user:${t.owner_user_id || 'active'}:${t.id}`;
}

function populateScheduleUserSelect() {
  const sel = $('schedTargetUser');
  const field = $('schedTargetUserField');
  if (!sel || !field) return;
  const isCentral = state.deviceRole !== 'node';
  field.style.display = isCentral ? 'flex' : 'none';
  if (!isCentral) return;
  const prev = sel.dataset.touched === '1' ? sel.value : null;
  const activeId = (state.activeUser && state.activeUser.id) || 'default';
  const opts = ['<option value="">🌐 Sin usuario (ejecutar en todos los nodos)</option>'];
  for (const u of (state.users || [])) {
    const lbl = `${u.display_name || u.username} (@${u.username || u.id})`;
    opts.push(`<option value="${escHtml(u.id)}">👤 ${escHtml(lbl)}</option>`);
  }
  sel.innerHTML = opts.join('');
  if (prev !== null && [...sel.options].some(o => o.value === prev)) {
    sel.value = prev;
  } else {
    sel.value = activeId;
  }
  syncSchedOfflineFields();
}

async function loadSchedules() {
  const url = state.deviceRole !== 'node' ? '/api/schedules?include_all_users=1' : '/api/schedules';
  const res = await fetch(url);
  const data = await res.json();
  state.schedTasks = data.tasks || [];
  state.schedGlobalTasks = data.global_tasks || [];
  state.schedAllUserTasks = data.all_user_tasks || [];
  state.schedSuggestions = data.suggestions || [];
  if (Array.isArray(data.users) && data.users.length && (!state.users || !state.users.length)) {
    state.users = data.users;
  }
  if (data.clock) renderClockSettings(data.clock);
  if (data.storage_path && $('schedStorageHint')) {
    $('schedStorageHint').title = `Base de datos dedicada: ${data.storage_path}`;
  }
  const activeCount = state.schedTasks.filter(t => t.enabled).length + state.schedGlobalTasks.filter(t => t.enabled).length;
  $('schedCount').textContent = String(activeCount);
  $('schedCount').classList.toggle('ok', activeCount > 0);
  if ($('cNavSchedCount')) {
    $('cNavSchedCount').textContent = String(activeCount);
    $('cNavSchedCount').classList.toggle('ok', activeCount > 0);
  }
  const showGlobalFilter = state.deviceRole !== 'node';
  if ($('schedFilterGlobalBtn')) $('schedFilterGlobalBtn').style.display = showGlobalFilter ? '' : 'none';
  if ($('schedFilterUserBtn')) $('schedFilterUserBtn').style.display = showGlobalFilter ? '' : 'none';
  populateScheduleUserSelect();
  renderSchedules();
}

function parseSchedExprForEdit(expr) {
  const s = String(expr || '').trim();
  if (s.startsWith('once:')) {
    const rest = s.slice(5).trim();
    const parts = rest.split(/\s+/);
    return { preset: 'once', run_date: parts[0] || '', time: parts[1] || '09:00', weekday: 1, custom_cron: '' };
  }
  const fields = s.split(/\s+/);
  if (fields.length === 5) {
    const [m, h, dom, mon, dow] = fields;
    if (m === '0' && h === '*' && dom === '*' && mon === '*' && dow === '*') {
      return { preset: 'hourly', time: '09:00', weekday: 1, run_date: '', custom_cron: '' };
    }
    if (/^\d+$/.test(m) && /^\d+$/.test(h) && dom === '*' && mon === '*') {
      const hhmm = `${String(Number(h)).padStart(2, '0')}:${String(Number(m)).padStart(2, '0')}`;
      if (dow === '*') return { preset: 'daily', time: hhmm, weekday: 1, run_date: '', custom_cron: '' };
      if (/^[0-6]$/.test(dow)) return { preset: 'weekly', time: hhmm, weekday: Number(dow), run_date: '', custom_cron: '' };
    }
  }
  return { preset: 'custom', time: '09:00', weekday: 1, run_date: '', custom_cron: s };
}

function renderSchedules() {
  const sugBox = $('schedSuggestions');
  sugBox.innerHTML = '';
  for (const s of state.schedSuggestions) {
    const row = document.createElement('button');
    row.className = 'sug-row';
    row.innerHTML = `<div><h4>${escHtml(s.title)}</h4><p>${escHtml(s.subtitle)}</p></div><span style="color:var(--muted)">${ICONS.chevRight}</span>`;
    row.onclick = () => {
      $('schedTitle').value = s.title;
      $('schedPrompt').value = s.prompt;
      $('schedPreset').value = s.preset || 'daily';
      $('schedTime').value = s.time || '09:00';
      updateSchedPresetFields();
      $('schedPrompt').focus();
      showToast('Plantilla cargada — ajusta y pulsa Guardar');
    };
    sugBox.appendChild(row);
  }

  const list = $('schedList');
  list.innerHTML = '';
  const combinedTasks = state.deviceRole !== 'node'
    ? [...(state.schedGlobalTasks || []), ...(state.schedTasks || [])]
    : [...(state.schedTasks || [])];
  const filtered = combinedTasks.filter(t => {
    if (state.schedFilter === 'global') return t.scope === 'global';
    if (state.schedFilter === 'user') return t.scope !== 'global';
    if (state.schedFilter === 'active') return Boolean(t.enabled);
    if (state.schedFilter === 'paused') return !t.enabled;
    return true;
  });
  if (!filtered.length) {
    list.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">No hay tareas programadas en este filtro. Elige una sugerencia o crea una arriba.</div>';
    return;
  }
  const allModelOpts = ($('schedModel') ? $('schedModel').innerHTML : '<option value="auto">Auto</option>');
  const fbModelOpts = ($('schedFallbackModel') ? $('schedFallbackModel').innerHTML : '<option value="">Auto</option>');

  for (const t of filtered) {
    const card = document.createElement('div');
    card.className = 'item-card';
    const tKey = taskStateKey(t);
    const tQuery = taskScopeQuery(t);
    const isGlobalTask = t.scope === 'global';
    const isOpen = Boolean(state.openSchedRuns[tKey]);
    const parsedSch = parseSchedExprForEdit(t.schedule_expr);
    const scopeBadge = isGlobalTask
      ? '<span class="tag-soft global-scope">🌐 Todos los nodos (Global)</span>'
      : `<span class="tag-soft">👤 ${escHtml(t.owner_display_name || t.target_user || (state.activeUser && state.activeUser.display_name) || 'Usuario')}</span>`;
    const stBadge = t.last_status === 'ok' ? '<span class="tag-soft ok">OK</span>'
      : (t.last_status === 'error' ? '<span class="tag-soft err">Error</span>'
      : (t.last_status === 'waiting_node' ? '<span class="tag-soft warn">Esperando nodo</span>'
      : (t.last_status === 'skipped' ? '<span class="tag-soft">Omitida</span>'
      : (t.last_status === 'running' ? '<span class="tag-soft on">Ejecutando...</span>' : '<span class="tag-soft">Pendiente</span>'))));
    const polLbl = (isGlobalTask || (t.model && t.model.includes('@')))
      ? (t.offline_policy === 'defer' ? ' · si offline: esperar nodo'
        : (t.offline_policy === 'skip' ? ' · si offline: omitir'
          : ` · si offline: respaldo ${t.fallback_model || 'servidor'}`))
      : '';
    const modelDisp = (!t.model || t.model === 'auto') ? 'Auto (ya cargado en VRAM)' : t.model;
    card.innerHTML = `
      <div class="item-top">
        <div>
          <div style="font-size:14px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span>${escHtml(t.title)}</span>
            ${scopeBadge}
            <span class="tag-soft on">${escHtml(t.schedule_label)}</span>
            ${stBadge}
          </div>
          <div style="font-size:12.5px;color:var(--text-soft);margin-top:5px;">${escHtml(t.prompt)}</div>
          <div style="font-size:11.5px;color:var(--muted);margin-top:5px;">Modelo: ${escHtml(modelDisp)}${escHtml(polLbl)} ${t.last_run_at ? `· Última ejecución: ${escHtml(t.last_run_at)}` : ''}</div>
        </div>
        <div class="item-actions">
          <label class="switch" title="Activar / Pausar"><input type="checkbox" ${t.enabled ? 'checked' : ''} class="tog-chk" /><span class="slider"></span></label>
          <button type="button" class="btn btn-sm sched-edit-btn">${ICONS.edit}<span>Editar</span></button>
          <button class="btn btn-sm run-btn">${ICONS.play}<span>Ejecutar ahora</span></button>
          <button class="btn btn-sm runs-btn ${isOpen ? 'btn-primary' : ''}"><span>Historial</span></button>
          <button class="btn btn-sm btn-danger del-btn">${ICONS.trash}</button>
        </div>
      </div>
      <div class="mcp-edit-panel sched-edit-panel" style="display:none;margin-top:10px;">
        <div class="field" style="width:100%;">
          <label>Título</label>
          <input class="clean-input sed-title" value="${escHtml(t.title)}" />
        </div>
        <div class="field" style="width:100%;">
          <label>Instrucción / prompt</label>
          <textarea class="clean-textarea sed-prompt" rows="2">${escHtml(t.prompt)}</textarea>
        </div>
        <div class="form-grid" style="margin-top:0;width:100%;">
          <div class="field">
            <label>Frecuencia</label>
            <select class="clean-select sed-preset">
              <option value="daily">Diario</option>
              <option value="once">Una vez (fecha y hora)</option>
              <option value="hourly">Cada hora</option>
              <option value="weekly">Semanal</option>
              <option value="custom">Cron personalizado</option>
            </select>
          </div>
          <div class="field sed-date-f" style="display:none;"><label>Fecha</label><input class="clean-input sed-date" type="date" value="${escHtml(parsedSch.run_date || '')}" /></div>
          <div class="field sed-time-f"><label>Hora</label><input class="clean-input sed-time" type="time" value="${escHtml(parsedSch.time || '09:00')}" /></div>
          <div class="field sed-day-f" style="display:none;">
            <label>Día</label>
            <select class="clean-select sed-day">
              <option value="1">Lunes</option><option value="2">Martes</option><option value="3">Miércoles</option>
              <option value="4">Jueves</option><option value="5">Viernes</option><option value="6">Sábado</option><option value="0">Domingo</option>
            </select>
          </div>
          <div class="field sed-cron-f" style="display:none;"><label>Cron (5 campos)</label><input class="clean-input sed-cron" value="${escHtml(parsedSch.custom_cron || '')}" placeholder="0 9 * * 1-5" /></div>
          <div class="field"><label>Modelo</label><select class="clean-select sed-model">${allModelOpts}</select></div>
          <div class="field sed-pol-f" style="display:none;">
            <label>Si el nodo está apagado</label>
            <select class="clean-select sed-pol">
              <option value="fallback">Usar modelo del servidor (respaldo)</option>
              <option value="defer">Esperar a que se encienda el nodo</option>
              <option value="skip">Omitir esta ejecución</option>
            </select>
          </div>
          <div class="field sed-fb-f" style="display:none;"><label>Modelo respaldo</label><select class="clean-select sed-fb">${fbModelOpts}</select></div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;width:100%;margin-top:8px;">
          <button type="button" class="btn btn-sm sed-cancel">Cancelar</button>
          <button type="button" class="btn btn-sm btn-primary sed-save">Guardar cambios</button>
        </div>
      </div>
      <div class="sched-runs-drawer ${isOpen ? 'open' : ''}"></div>`;
    const drawer = card.querySelector('.sched-runs-drawer');
    const runsBtn = card.querySelector('.runs-btn');
    const edPanel = card.querySelector('.sched-edit-panel');
    const sedPreset = card.querySelector('.sed-preset');
    const sedDay = card.querySelector('.sed-day');
    const sedModel = card.querySelector('.sed-model');
    const sedPol = card.querySelector('.sed-pol');
    const sedFb = card.querySelector('.sed-fb');

    sedPreset.value = parsedSch.preset;
    sedDay.value = String(parsedSch.weekday);
    if (t.model && ![...sedModel.options].some(o => o.value === t.model)) {
      const opt = document.createElement('option');
      opt.value = t.model; opt.textContent = t.model;
      sedModel.appendChild(opt);
    }
    sedModel.value = t.model || 'auto';
    sedPol.value = t.offline_policy || 'fallback';
    if (t.fallback_model) sedFb.value = t.fallback_model;

    const syncEditFields = () => {
      const p = sedPreset.value;
      card.querySelector('.sed-date-f').style.display = p === 'once' ? 'flex' : 'none';
      card.querySelector('.sed-time-f').style.display = (p === 'daily' || p === 'weekly' || p === 'once') ? 'flex' : 'none';
      card.querySelector('.sed-day-f').style.display = p === 'weekly' ? 'flex' : 'none';
      card.querySelector('.sed-cron-f').style.display = p === 'custom' ? 'flex' : 'none';
      const isNodeM = isGlobalTask || (sedModel.value || '').includes('@');
      card.querySelector('.sed-pol-f').style.display = isNodeM ? 'flex' : 'none';
      card.querySelector('.sed-fb-f').style.display = (isNodeM && sedPol.value === 'fallback') ? 'flex' : 'none';
    };
    syncEditFields();
    sedPreset.onchange = syncEditFields;
    sedModel.onchange = syncEditFields;
    sedPol.onchange = syncEditFields;

    card.querySelector('.sched-edit-btn').onclick = () => {
      edPanel.style.display = edPanel.style.display === 'none' ? 'flex' : 'none';
    };
    card.querySelector('.sed-cancel').onclick = () => { edPanel.style.display = 'none'; };
    card.querySelector('.sed-save').onclick = async () => {
      const saveB = card.querySelector('.sed-save');
      saveB.disabled = true;
      saveB.innerHTML = `${ICONS.loader}<span>Guardando...</span>`;
      const payload = {
        title: card.querySelector('.sed-title').value.trim(),
        prompt: card.querySelector('.sed-prompt').value.trim(),
        preset: sedPreset.value,
        time: card.querySelector('.sed-time').value || '09:00',
        weekday: Number(sedDay.value || 1),
        run_date: card.querySelector('.sed-date').value || '',
        custom_cron: card.querySelector('.sed-cron').value.trim(),
        model: sedModel.value || 'auto',
        offline_policy: sedPol.value || 'fallback',
        fallback_model: sedFb.value || '',
        scope: t.scope || 'user',
        user_id: t.owner_user_id || '',
      };
      const r = await fetch(`/api/schedules/${t.id}${tQuery}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const d = await r.json().catch(() => ({}));
      saveB.disabled = false;
      saveB.textContent = 'Guardar cambios';
      if (!r.ok) return showToast(d.error || 'Error guardando cambios', 'err');
      showToast('Tarea programada actualizada', 'ok');
      await loadSchedules();
    };

    card.querySelector('.tog-chk').onchange = async (e) => {
      await fetch(`/api/schedules/${t.id}/toggle${tQuery}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: e.target.checked, scope: t.scope || 'user', user_id: t.owner_user_id || '' }),
      });
      showToast(e.target.checked ? 'Tarea activada' : 'Tarea pausada');
      loadSchedules();
    };
    card.querySelector('.run-btn').onclick = async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Ejecutando...</span>`;
      const r = await fetch(`/api/schedules/${t.id}/run${tQuery}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scope: t.scope || 'user', user_id: t.owner_user_id || '' }),
      });
      const d = await r.json();
      btn.disabled = false; btn.innerHTML = `${ICONS.play}<span>Ejecutar ahora</span>`;
      if (r.ok && d.run) {
        showToast(d.run.status === 'ok' ? 'Tarea ejecutada con éxito' : 'Tarea finalizada con error', d.run.status === 'ok' ? 'ok' : 'err');
        state.openSchedRuns[tKey] = true;
        delete state.schedRunsCache[tKey];
        await loadSchedules();
      }
    };
    runsBtn.onclick = async () => {
      const nextOpen = !state.openSchedRuns[tKey];
      state.openSchedRuns[tKey] = nextOpen;
      drawer.classList.toggle('open', nextOpen);
      runsBtn.classList.toggle('btn-primary', nextOpen);
      if (nextOpen) {
        await loadAndRenderTaskRuns(t, drawer);
      }
    };
    card.querySelector('.del-btn').onclick = async () => {
      await fetch(`/api/schedules/${t.id}${tQuery}`, { method: 'DELETE' });
      delete state.openSchedRuns[tKey];
      delete state.schedRunsCache[tKey];
      showToast('Tarea eliminada');
      loadSchedules();
    };
    list.appendChild(card);
    if (isOpen) {
      loadAndRenderTaskRuns(t, drawer);
    }
  }
}

async function loadAndRenderTaskRuns(task, drawer) {
  const tKey = taskStateKey(task);
  const tQuery = taskScopeQuery(task);
  drawer.innerHTML = `<div style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:6px;">${ICONS.loader}<span>Cargando historial...</span></div>`;
  try {
    const res = await fetch(`/api/schedules/${task.id}/runs${tQuery}`);
    const data = await res.json();
    const runs = data.runs || [];
    state.schedRunsCache[tKey] = runs;
    renderTaskRunsDrawer(task, drawer, runs);
  } catch (_) {
    drawer.innerHTML = '<div style="font-size:12px;color:var(--err);">Error cargando historial.</div>';
  }
}

function renderTaskRunsDrawer(task, drawer, runs) {
  const tKey = taskStateKey(task);
  const tQuery = taskScopeQuery(task);
  drawer.innerHTML = '';
  if (!runs.length) {
    drawer.innerHTML = `<div style="font-size:12px;color:var(--muted);padding:4px 2px;">Aún no hay ejecuciones registradas para "${escHtml(task.title)}".</div>`;
    return;
  }
  const head = document.createElement('div');
  head.className = 'sched-runs-head';
  head.innerHTML = `
    <span>${runs.length} ${runs.length === 1 ? 'ejecución guardada' : 'ejecuciones guardadas'} · pulsa una para desplegar</span>
    <button type="button" class="btn btn-sm btn-danger clear-runs-btn">${ICONS.trash}<span>Borrar historial</span></button>`;
  head.querySelector('.clear-runs-btn').onclick = async () => {
    await fetch(`/api/schedules/${task.id}/runs${tQuery}`, { method: 'DELETE' });
    state.schedRunsCache[tKey] = [];
    renderTaskRunsDrawer(task, drawer, []);
    showToast('Historial de la tarea borrado');
  };
  drawer.appendChild(head);

  for (const r of runs) {
    const det = document.createElement('details');
    det.className = 'run-item';
    const isErr = (r.status || 'ok') !== 'ok';
    const displayMd = isErr ? `**Error ejecutando tarea:** ${cleanUiError(r.output_md || '')}` : (r.output_md || '');
    const preview = isErr
      ? cleanUiError(r.output_md || '').slice(0, 110)
      : String(r.output_md || '').replace(/[#*`>_~]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 110);
    const badgeCls = isErr ? 'err' : 'ok';
    det.innerHTML = `
      <summary class="run-summary">
        <span class="run-sum-left">
          <span class="run-sum-chev">${ICONS.chevRight}</span>
          <span class="tag-soft ${badgeCls}">${escHtml((r.status || 'ok').toUpperCase())}</span>
          <span class="run-sum-meta">${escHtml(r.ran_at)} · ${r.elapsed_s}s</span>
          <span class="run-sum-prev">${escHtml(preview || '(sin salida)')}</span>
        </span>
        <button type="button" class="sb-mini-btn del-run-btn" title="Borrar esta ejecución">${ICONS.trash}</button>
      </summary>
      <div class="run-body">
        <div class="run-body-actions">
          <button type="button" class="btn btn-sm copy-run-btn">${ICONS.copy}<span>Copiar</span></button>
          <button type="button" class="btn btn-sm exp-md">${ICONS.download}<span>.md</span></button>
          <button type="button" class="btn btn-sm btn-primary exp-docx">${ICONS.download}<span>.docx</span></button>
        </div>
        <div class="md">${renderMarkdown(displayMd)}</div>
      </div>`;
    det.querySelector('.del-run-btn').onclick = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      await fetch(`/api/schedules/runs/${r.id}${tQuery}`, { method: 'DELETE' });
      const next = (state.schedRunsCache[tKey] || runs).filter(x => x.id !== r.id);
      state.schedRunsCache[tKey] = next;
      renderTaskRunsDrawer(task, drawer, next);
      showToast('Ejecución eliminada');
    };
    det.querySelector('.copy-run-btn').onclick = () => {
      navigator.clipboard?.writeText(r.output_md || '');
      showToast('Salida copiada al portapapeles');
    };
    det.querySelector('.exp-docx').onclick = () => downloadExport(r.output_md, task.title, 'docx');
    det.querySelector('.exp-md').onclick = () => downloadExport(r.output_md, task.title, 'md');
    drawer.appendChild(det);
  }
}

function syncSchedOfflineFields() {
  const mVal = ($('schedModel')?.value || '').trim();
  const targetUserVal = $('schedTargetUser') ? $('schedTargetUser').value : 'active';
  const isGlobalSelected = state.deviceRole !== 'node' && targetUserVal === '';
  const isNodeModel = isGlobalSelected || mVal.includes('@');
  const polField = $('schedOfflinePolicyField');
  const fbField = $('schedFallbackModelField');
  if (polField) polField.style.display = isNodeModel ? 'flex' : 'none';
  if (fbField) {
    const pol = ($('schedOfflinePolicy')?.value || 'fallback');
    fbField.style.display = (isNodeModel && pol === 'fallback') ? 'flex' : 'none';
  }
}

function updateSchedPresetFields() {
  const p = $('schedPreset').value;
  if ($('schedDateField')) {
    $('schedDateField').style.display = (p === 'once') ? 'flex' : 'none';
    if (p === 'once' && $('schedDate') && !$('schedDate').value) {
      const now = new Date();
      const pad = (n) => String(n).padStart(2, '0');
      $('schedDate').value = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    }
  }
  $('schedTimeField').style.display = (p === 'custom') ? 'none' : 'flex';
  $('schedDayField').style.display = (p === 'weekly') ? 'flex' : 'none';
  $('schedCronField').style.display = (p === 'custom') ? 'flex' : 'none';
}

/* Notifications (Own In-App Center, Telegram Bot, Discord Webhook — zero browser OS popups) */
function renderInAppNotifInbox() {
  const list = $('notifInboxList');
  const badge = $('notifUnreadBadge');
  const items = state.inAppNotifs || [];
  const unread = items.filter(i => !i.read).length;
  if (badge) {
    badge.textContent = unread > 9 ? '9+' : String(unread);
    badge.classList.toggle('show', unread > 0);
  }
  if (!list) return;
  if (!items.length) {
    list.innerHTML = '<div style="font-size:12px;color:var(--muted);padding:14px 8px;text-align:center;">Sin avisos recientes. Aquí aparecerán los resultados de tus tareas programadas y eventos importantes.</div>';
    return;
  }
  list.innerHTML = '';
  for (const item of items) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `notif-inbox-item${item.read ? '' : ' unread'}`;
    const agoSec = Math.max(0, Math.round((Date.now() - item.ts) / 1000));
    const agoTxt = agoSec < 60 ? 'Ahora' : (agoSec < 3600 ? `Hace ${Math.floor(agoSec / 60)} min` : `Hace ${Math.floor(agoSec / 3600)} h`);
    btn.innerHTML = `
      <div class="notif-inbox-top">
        <span>${escHtml(item.title)}</span>
        <span class="notif-inbox-time">${escHtml(agoTxt)}</span>
      </div>
      ${item.body ? `<div class="notif-inbox-desc">${escHtml(item.body)}</div>` : ''}`;
    btn.onclick = () => {
      item.read = true;
      renderInAppNotifInbox();
      $('notifInboxPop')?.classList.remove('open');
      if (item.view) switchView(item.view);
    };
    list.appendChild(btn);
  }
}

function pushAppNotification({ title, body = '', level = 'ok', view = '' }) {
  const cleanTitle = String(title || '').trim();
  if (!cleanTitle) return;
  const cleanBody = String(body || '').trim();
  const entry = {
    id: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    title: cleanTitle,
    body: cleanBody,
    level,
    view,
    ts: Date.now(),
    read: false,
  };
  state.inAppNotifs = [entry, ...(state.inAppNotifs || [])].slice(0, 30);
  renderInAppNotifInbox();

  if (state.notifCfg && state.notifCfg.browser_push_enabled === false) return;
  const el = document.createElement('div');
  el.className = `toast toast-rich ${level}`;
  const icon = level === 'err' ? ICONS.x : (level === 'warn' ? ICONS.warn : ICONS.check);
  el.innerHTML = `${icon}<div class="toast-rich-body"><div class="toast-rich-title">${escHtml(cleanTitle)}</div>${cleanBody ? `<div class="toast-rich-sub">${escHtml(cleanBody)}</div>` : ''}</div>`;
  el.onclick = () => {
    entry.read = true;
    renderInAppNotifInbox();
    if (view) switchView(view);
    el.remove();
  };
  $('toastStack')?.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateX(14px) scale(0.96)';
    el.style.transition = 'opacity .22s ease, transform .22s ease';
    setTimeout(() => el.remove(), 230);
  }, 4200);
}

function renderNotificationBadges() {
  const n = state.notifCfg || {};
  const inAppOk = n.browser_push_enabled !== false;
  const pushB = $('notifPushBadge');
  if (pushB) {
    pushB.className = `tag-soft ${inAppOk ? 'ok' : ''}`;
    pushB.textContent = inAppOk ? 'Avisos en la app: activos' : 'Avisos en la app: pausados';
  }
  const tgOk = Boolean(n.telegram_enabled && n.telegram_has_token && n.telegram_chat_id);
  const tgSt = state.telegramStatus || {};
  const tgB = $('notifTgBadge');
  if (tgB) {
    const botTag = tgSt.bot_username ? ` (@${tgSt.bot_username})` : '';
    tgB.className = `tag-soft ${tgOk ? (tgSt.last_error ? 'warn' : 'ok') : ''}`;
    tgB.textContent = tgOk
      ? (tgSt.running && tgSt.last_poll_ok ? `Telegram: escuchando${botTag}` : `Telegram: conectado${botTag}`)
      : 'Telegram: inactivo';
  }
  const tgPill = $('notifTgLivePill');
  if (tgPill) {
    if (tgSt.last_error) {
      tgPill.style.display = 'inline-flex';
      tgPill.className = 'tag-soft warn';
      tgPill.textContent = `Error: ${tgSt.last_error.slice(0, 60)}`;
    } else if (tgOk && tgSt.running && tgSt.last_poll_ok) {
      tgPill.style.display = 'inline-flex';
      tgPill.className = 'tag-soft ok';
      tgPill.textContent = tgSt.bot_username ? `Escuchando @${tgSt.bot_username}` : 'Escuchando en vivo';
    } else if (tgSt.bot_username) {
      tgPill.style.display = 'inline-flex';
      tgPill.className = 'tag-soft';
      tgPill.textContent = `@${tgSt.bot_username}`;
    } else {
      tgPill.style.display = 'none';
    }
  }
  const tgLink = $('notifTgBotLink');
  if (tgLink) {
    if (tgSt.bot_link) {
      tgLink.href = tgSt.bot_link;
      tgLink.textContent = tgSt.bot_username ? `Abrir @${tgSt.bot_username}` : 'Abrir bot en Telegram';
      tgLink.style.display = 'inline-flex';
    } else {
      tgLink.style.display = 'none';
    }
  }
  const dcOk = Boolean(n.discord_enabled && n.discord_has_webhook);
  const dcB = $('notifDcBadge');
  if (dcB) {
    dcB.className = `tag-soft ${dcOk ? 'ok' : ''}`;
    dcB.textContent = dcOk ? 'Discord: conectado' : 'Discord: inactivo';
  }
  const notifNav = $('notifNavStatus');
  if (notifNav) {
    const anyActive = Boolean(tgOk || dcOk || inAppOk);
    notifNav.textContent = (tgOk && tgSt.running && tgSt.last_poll_ok) ? 'ON' : (anyActive ? 'OK' : 'OFF');
    notifNav.classList.toggle('ok', Boolean(anyActive && !tgSt.last_error));
  }
}

async function loadNotifications() {
  try {
    const r = await fetch('/api/notifications/config');
    const d = await r.json();
    state.notifCfg = d.notifications || {};
    state.telegramStatus = d.telegram_status || {};
    $('notifPushChk').checked = Boolean(state.notifCfg.browser_push_enabled);
    $('notifTgChk').checked = Boolean(state.notifCfg.telegram_enabled);
    if ($('notifTgAssistantChk')) {
      $('notifTgAssistantChk').checked = state.notifCfg.telegram_assistant_enabled !== false;
    }
    $('notifTgChatId').value = state.notifCfg.telegram_chat_id || '';
    $('notifTgToken').placeholder = state.notifCfg.telegram_has_token
      ? 'Token guardado (deja vacío para conservar)' : '123456:ABC-DEF...';
    $('notifDcChk').checked = Boolean(state.notifCfg.discord_enabled);
    $('notifDcWebhook').placeholder = state.notifCfg.discord_has_webhook
      ? 'Webhook guardado (deja vacío para conservar)' : 'https://discord.com/api/webhooks/...';
    renderNotificationBadges();
  } catch (_) {}
}

const _liveRefreshTimers = {};
function scheduleLiveRefresh(key, fn, delayMs = 140) {
  if (_liveRefreshTimers[key]) clearTimeout(_liveRefreshTimers[key]);
  _liveRefreshTimers[key] = setTimeout(() => {
    delete _liveRefreshTimers[key];
    try { fn(); } catch (_) {}
  }, delayMs);
}

function isEditingModelCard() {
  const box = $('modelsManageList');
  if (!box) return false;
  for (const p of box.querySelectorAll('.mod-edit-panel')) {
    if (p.style.display && p.style.display !== 'none') return true;
  }
  return false;
}

function syncActiveViewLive() {
  if (state.isGenerating) return;
  scheduleLiveRefresh('cfg_vram', () => {
    refreshConfigOnly();
    refreshVramAndStatus();
  }, 80);
  if (state.activeView === 'models' && !isEditingModelCard()) {
    scheduleLiveRefresh('models', () => loadManagedModels(), 100);
  } else if (state.activeView === 'scheduled') {
    scheduleLiveRefresh('scheduled', () => loadSchedules(), 100);
  } else if (state.activeView === 'notifications') {
    scheduleLiveRefresh('notifications', () => loadNotifications(), 100);
  } else if (state.activeView === 'mcps') {
    scheduleLiveRefresh('mcps', () => loadMcps(), 100);
  } else if (state.activeView === 'nodes') {
    scheduleLiveRefresh('nodes', () => loadNodes(), 100);
  } else if (state.activeView === 'memory') {
    scheduleLiveRefresh('memory', () => loadMemory(), 100);
  } else if (state.activeView === 'health') {
    scheduleLiveRefresh('health', () => loadSystemHealth(), 120);
  } else if (state.activeView === 'privacy') {
    scheduleLiveRefresh('privacy', () => loadPrivacy(), 120);
  }
  scheduleLiveRefresh('sidebar_convs', () => loadConversations(), 160);
  scheduleLiveRefresh('sidebar_projs', () => loadProjects(), 160);
}

function connectNotificationStream() {
  if (state.notifEs) return;
  if (state.notifReconnectTimer) {
    clearTimeout(state.notifReconnectTimer);
    state.notifReconnectTimer = null;
  }
  try {
    const es = new EventSource('/api/notifications/events');
    state.notifEs = es;
    es.addEventListener('ready', (ev) => {
      state.notifBackoffMs = 1200;
      const d = JSON.parse(ev.data || '{}');
      const prevBoot = state.serverBootId || '';
      const prevVer = state.serverVersion || '';
      if (d.boot_id) state.serverBootId = d.boot_id;
      if (d.version) state.serverVersion = d.version;
      if (prevBoot && d.boot_id && d.boot_id !== prevBoot) {
        if (prevVer && d.version && d.version !== prevVer) {
          if (!state.isGenerating) {
            showToast(`Actualizando a llmctl ${d.version}...`, 'ok');
            setTimeout(() => window.location.reload(), 450);
            return;
          }
          state.pendingVersionReload = true;
        } else {
          showToast('Conectado de nuevo con llmctl', 'ok');
          syncActiveViewLive();
        }
      } else if (state.wasSseDisconnected) {
        state.wasSseDisconnected = false;
        syncActiveViewLive();
      }
    });
    es.onerror = () => {
      if (state.notifEs === es) {
        try { es.close(); } catch (_) {}
        state.notifEs = null;
      }
      state.wasSseDisconnected = true;
      const waitMs = Math.min(4000, Number(state.notifBackoffMs || 1200));
      state.notifBackoffMs = Math.min(4000, Math.round(waitMs * 1.5));
      if (!state.notifReconnectTimer) {
        state.notifReconnectTimer = setTimeout(() => {
          state.notifReconnectTimer = null;
          connectNotificationStream();
        }, waitMs);
      }
    };
    es.addEventListener('scheduled_done', (ev) => {
      const d = JSON.parse(ev.data || '{}');
      const ok = d.status === 'ok';
      const taskName = d.title || 'Tarea programada';
      const preview = String(d.preview || '').trim().slice(0, 140);
      pushAppNotification({
        title: ok ? `Tarea completada: ${taskName}` : `Error en tarea: ${taskName}`,
        body: preview || (ok ? 'Pulsa para ver el resultado completo en Programado.' : 'Revisa el detalle del error en Programado.'),
        level: ok ? 'ok' : 'err',
        view: 'scheduled',
      });
      if (state.activeView !== 'scheduled') $('schedNotifDot')?.classList.add('show');
      else scheduleLiveRefresh('scheduled', () => loadSchedules(), 120);
    });
    es.addEventListener('models_updated', (ev) => {
      let evData = {};
      try { evData = JSON.parse(ev.data || '{}'); } catch (_) {}
      scheduleLiveRefresh('cfg_vram', async () => {
        await refreshConfigOnly();
        if (evData.loaded_model) {
          const exists = ((state.cfg && state.cfg.models) || []).some(m => m.alias === evData.loaded_model);
          if (exists) {
            state.selectedModel = evData.loaded_model;
            renderModelsUI();
          }
        }
        refreshVramAndStatus();
      }, 100);
      if (!isEditingModelCard()) {
        scheduleLiveRefresh('models', () => loadManagedModels(), 120);
      }
    });
    es.addEventListener('memory_updated', (ev) => {
      const d = JSON.parse(ev.data || '{}');
      scheduleLiveRefresh('memory', () => loadMemory(), 120);
      if (d.added > 0) {
        pushAppNotification({
          title: 'Memoria personal actualizada',
          body: `Se han guardado ${d.added} recuerdo(s) nuevo(s) de tu conversación.`,
          level: 'ok',
          view: 'memory',
        });
      }
    });
    es.addEventListener('schedule_updated', () => {
      scheduleLiveRefresh('scheduled', () => loadSchedules(), 120);
    });
    es.addEventListener('mcp_updated', () => {
      scheduleLiveRefresh('mcps', () => loadMcps(), 120);
    });
    es.addEventListener('commands_updated', () => {
      scheduleLiveRefresh('commands', () => {
        loadCustomCommands();
        loadCustomCommandsAndSkills();
      }, 100);
    });
    es.addEventListener('nodes_updated', () => {
      scheduleLiveRefresh('nodes', () => {
        loadNodes();
        refreshConfigOnly();
      }, 120);
    });
    es.addEventListener('users_updated', () => {
      scheduleLiveRefresh('users', async () => {
        await loadUsers();
        if (state.activeView === 'memory') loadMemory();
      }, 140);
    });
    es.addEventListener('conversations_updated', () => {
      scheduleLiveRefresh('sidebar_convs', () => loadConversations(), 150);
    });
    es.addEventListener('projects_updated', (ev) => {
      const d = JSON.parse(ev.data || '{}');
      scheduleLiveRefresh('sidebar_projs', () => {
        loadProjects();
        if (d.project_id && state.openProjectFolders && state.openProjectFolders[d.project_id]) {
          loadProjectFolderConversations(d.project_id);
        }
        if (state.activeView === 'project' && state.activeProjectId && (!d.project_id || d.project_id === state.activeProjectId)) {
          loadProjectFiles(state.activeProjectId);
        }
      }, 150);
    });
  } catch (_) {}
}

let _lastFocusSyncAt = 0;
function triggerFocusLiveSync() {
  const now = Date.now();
  if (now - _lastFocusSyncAt < 2500) return;
  _lastFocusSyncAt = now;
  if (!state.notifEs) connectNotificationStream();
  syncActiveViewLive();
}
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) triggerFocusLiveSync();
});
window.addEventListener('focus', triggerFocusLiveSync);

/* MCP Connectors View */
function parseKeyValLines(raw) {
  const out = {};
  for (const line of String(raw || '').split('\n')) {
    const st = line.trim();
    if (!st || !st.includes('=')) continue;
    const idx = st.indexOf('=');
    const k = st.slice(0, idx).trim(), v = st.slice(idx + 1).trim();
    if (k) out[k] = v;
  }
  return out;
}

async function loadMcps() {
  const res = await fetch('/api/mcps');
  const data = await res.json();
  state.mcpServers = data.servers || [];
  state.mcpCatalog = data.catalog || [];
  const connCount = state.mcpServers.filter(s => s.enabled && s.last_status === 'connected').length;
  $('mcpCount').textContent = String(state.mcpServers.length);
  $('mcpCount').classList.toggle('ok', connCount > 0);
  renderMcpCatalog();
  renderMcps();
  renderModelsUI();
}

function findExistingMcps(item) {
  const iSlug = (item.slug || '').toLowerCase();
  const iName = (item.name || '').toLowerCase();
  return state.mcpServers.filter(s => {
    const sSlug = (s.slug || '').toLowerCase();
    const sName = (s.name || '').toLowerCase();
    return (iSlug && (sSlug === iSlug || sSlug.startsWith(`${iSlug}-`))) ||
      sName === iName || sName.startsWith(`${iName} `);
  });
}

function renderMcpCatalog() {
  const grid = $('mcpCatalogGrid');
  if (!grid) return;
  grid.innerHTML = '';
  const q = ($('mcpCatalogSearch')?.value || '').trim().toLowerCase();
  const items = state.mcpCatalog.filter(c => {
    const catOk = state.mcpCatFilter === 'all'
      || (state.mcpCatFilter === 'zero' ? !c.requires_input : c.category === state.mcpCatFilter);
    if (!catOk) return false;
    if (!q) return true;
    return `${c.name || ''} ${c.description || ''} ${c.category || ''} ${c.id || ''}`.toLowerCase().includes(q);
  });
  if (!items.length) {
    grid.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">Ningún conector coincide con ese filtro.</div>';
    return;
  }
  for (const item of items) {
    const matches = findExistingMcps(item);
    const existing = matches[0] || null;
    const allowMultiple = Boolean(item.allow_multiple);
    const isConnected = Boolean(existing && existing.last_status === 'connected');
    const isHttp = (item.transport || 'stdio') === 'http';
    const card = document.createElement('div');
    card.className = 'mcp-cat-card';
    const rtLabel = isHttp ? 'HTTP' : (item.command || 'stdio');
    const rtBadge = item.runtime_available
      ? `<span class="tag-soft ok">${escHtml(rtLabel)}</span>`
      : `<span class="tag-soft warn" title="Instala ${escHtml(rtLabel)} en tu sistema">${escHtml(rtLabel)}</span>`;
    const zeroBadge = !item.requires_input ? '<span class="tag-soft on">1 clic</span>' : '';
    const fields = Array.isArray(item.fields) && item.fields.length ? item.fields : null;
    const showForm = allowMultiple || !existing;
    const isMultiField = Boolean(fields && fields.length > 1 && showForm);
    let footHtml = '';
    if (isConnected && !allowMultiple) {
      const slugLbl = existing.slug || item.slug || '';
      footHtml = `<span class="tag-soft ok">Conectado · ${existing.tool_count || 0} herramientas</span>` +
        (slugLbl ? `<span class="tool-badge">/${escHtml(slugLbl)}</span>` : '');
    } else if (existing && !allowMultiple) {
      footHtml = `<span class="tag-soft warn">Guardado (desconectado)</span>
        <button type="button" class="btn btn-sm btn-primary cat-reconnect-btn">Reconectar</button>`;
    } else if (fields) {
      const existingBanner = matches.length
        ? `<div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;"><span class="tag-soft ok">${matches.length} configurada(s)</span>${matches.slice(0, 3).map(m => `<span class="tool-badge">/${escHtml(m.slug)}</span>`).join('')}</div>`
        : '';
      const inputsHtml = fields.map((f, idx) =>
        `<input class="clean-input cat-field-in" data-idx="${idx}" type="${f.secret ? 'password' : 'text'}" placeholder="${escHtml(f.placeholder || f.label)}" title="${escHtml(f.label)}" />`
      ).join('');
      const btnLbl = matches.length ? '+ Añadir otra' : 'Conectar';
      footHtml = `${existingBanner}${inputsHtml}<button type="button" class="btn btn-sm btn-primary cat-connect-btn">${btnLbl}</button>`;
    } else {
      const inputHtml = item.requires_input
        ? `<input class="clean-input cat-in" type="${item.input_kind === 'env' ? 'password' : 'text'}" placeholder="${escHtml(item.input_placeholder || item.input_label)}" title="${escHtml(item.input_label)}" />`
        : '';
      footHtml = `${inputHtml}<button type="button" class="btn btn-sm btn-primary cat-connect-btn">${item.requires_input ? 'Conectar' : 'Conectar ahora'}</button>`;
    }
    card.innerHTML = `
      <div class="mcp-cat-head">
        <strong style="font-size:13.5px;">${escHtml(item.name)}</strong>
        <span style="display:flex;gap:4px;align-items:center;flex-wrap:wrap;">
          ${zeroBadge}
          <span class="tag-soft">${escHtml(item.category)}</span>
          ${rtBadge}
        </span>
      </div>
      <div class="mcp-cat-desc">${escHtml(item.description)}</div>
      <div class="mcp-cat-foot ${isMultiField ? 'multi' : ''}">${footHtml}</div>`;

    const reconBtn = card.querySelector('.cat-reconnect-btn');
    if (reconBtn && existing) {
      reconBtn.onclick = async () => {
        reconBtn.disabled = true; reconBtn.innerHTML = `${ICONS.loader}<span>Conectando...</span>`;
        const r = await fetch(`/api/mcps/${existing.id}/test`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        const d = await r.json();
        reconBtn.disabled = false; reconBtn.textContent = 'Reconectar';
        if (r.ok && d.server) {
          const ok = d.server.last_status === 'connected';
          showToast(ok ? `${item.name} conectado (${d.server.tool_count} herramientas)` : `Error en ${item.name}`, ok ? 'ok' : 'err');
          loadMcps();
        }
      };
    }

    const btn = card.querySelector('.cat-connect-btn');
    const inp = card.querySelector('.cat-in');
    const fieldInputs = Array.from(card.querySelectorAll('.cat-field-in'));
    if (btn) {
      btn.onclick = async () => {
        const args = [...(item.args || [])];
        const env = {};
        const headers = {};
        let url = '';
        let nameSuffix = '';
        let firstPathVal = '';
        if (fields && fieldInputs.length) {
          for (let idx = 0; idx < fields.length; idx++) {
            const f = fields[idx];
            const el = fieldInputs[idx];
            const v = el ? el.value.trim() : '';
            if (f.required && !v) {
              if (el) el.focus();
              showToast(`Introduce: ${f.label}`, 'err');
              return;
            }
            if (!v) continue;
            if (f.kind === 'name_suffix') nameSuffix = v;
            else if (f.kind === 'url') url = v;
            else if (f.kind === 'env' && f.key) env[f.key] = v;
            else if (f.kind === 'arg') {
              args.push(v);
              if (!firstPathVal) firstPathVal = v;
            } else if (f.kind === 'multi_arg') {
              const parts = v.split(/[\r\n,;]+/).map(x => x.trim()).filter(Boolean);
              if (!parts.length && f.required) {
                if (el) el.focus();
                showToast(`Introduce: ${f.label}`, 'err');
                return;
              }
              args.push(...parts);
              if (!firstPathVal && parts[0]) firstPathVal = parts[0];
            } else if (f.kind === 'bearer') {
              headers[f.key || 'Authorization'] = v.toLowerCase().startsWith('bearer ') ? v : `Bearer ${v}`;
            }
          }
        } else {
          const val = inp ? inp.value.trim() : '';
          if (item.requires_input && !val) {
            inp.focus();
            showToast(`Introduce: ${item.input_label}`, 'err');
            return;
          }
          if (item.requires_input) {
            if (item.input_kind === 'arg') args.push(val);
            else if (item.input_kind === 'env' && item.env_key) env[item.env_key] = val;
            else if (item.input_kind === 'url') url = val;
          }
        }
        let finalName = item.name;
        if (nameSuffix) {
          finalName = `${item.name} ${nameSuffix}`;
        } else if (allowMultiple && matches.length) {
          const baseLeaf = firstPathVal.replace(/[/\\]+$/, '').split(/[/\\]/).pop() || String(matches.length + 1);
          finalName = `${item.name} ${baseLeaf}`;
        }
        btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Conectando...</span>`;
        const r = await fetch('/api/mcps', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: finalName,
            transport: item.transport || 'stdio',
            command: isHttp ? '' : item.command,
            args: isHttp ? [] : args,
            url,
            env,
            headers,
            auto_connect: true,
          }),
        });
        const d = await r.json();
        btn.disabled = false; btn.textContent = matches.length ? '+ Añadir otra' : ((item.requires_input || fields) ? 'Conectar' : 'Conectar ahora');
        if (!r.ok) return showToast(d.error || 'Error conectando MCP', 'err');
        if (inp) inp.value = '';
        for (const el of fieldInputs) el.value = '';
        const ok = d.server && d.server.last_status === 'connected';
        showToast(ok ? `${finalName} conectado (${d.server.tool_count} herramientas)` : `${finalName} guardado (${d.server?.last_error || 'sin conexión'})`, ok ? 'ok' : 'err');
        loadMcps();
      };
    }
    grid.appendChild(card);
  }
}

function formatErrorBoxHtml(rawMsg) {
  const clean = cleanUiError(rawMsg);
  if (!clean) return '';
  return `<div class="err-box">${escHtml(clean)}</div>`;
}

function renderMcps() {
  const box = $('mcpList');
  box.innerHTML = '';
  const total = state.mcpServers.length;
  const q = String(state.mcpSearchQuery || '').trim().toLowerCase();
  const filtered = q
    ? state.mcpServers.filter((s) => {
        const toolsBlob = (s.tools || []).map(t => `${t.name || ''} ${t.description || ''}`).join(' ');
        const haystack = [
          s.name,
          s.slug,
          s.transport,
          s.url,
          s.command,
          ...(s.args || []),
          toolsBlob,
        ].join(' ').toLowerCase();
        return haystack.includes(q);
      })
    : state.mcpServers;
  const cntEl = $('mcpFilteredCount');
  if (cntEl) cntEl.textContent = q ? `${filtered.length}/${total}` : String(total);
  if (!total) {
    box.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">Todavía no hay servidores MCP configurados. Conecta uno del catálogo o añade uno personalizado arriba para invocarlo en el chat con <code>/nombre</code>.</div>';
    return;
  }
  if (!filtered.length) {
    box.innerHTML = `<div class="card" style="color:var(--muted);font-size:13px;">No se encontraron servidores configurados que coincidan con «${escHtml(state.mcpSearchQuery)}».</div>`;
    return;
  }
  for (const s of filtered) {
    const card = document.createElement('div');
    card.className = 'item-card';
    const isConnected = s.last_status === 'connected';
    const dotCls = isConnected ? 'loaded' : (s.last_status === 'error' ? 'err' : '');
    const stTxt = isConnected
      ? `<span class="tag-soft ok">Conectado · ${s.tool_count} herramientas</span>`
      : (s.last_status === 'error' ? `<span class="tag-soft err">Error</span>` : '<span class="tag-soft">Sin probar</span>');
    const slashTag = s.slug ? `<span class="tool-badge" title="Invocar en el chat con /${escHtml(s.slug)}">/${escHtml(s.slug)}</span>` : '';
    const endpoint = s.transport === 'http' ? s.url : `${s.command} ${(s.args || []).join(' ')}`;
    const allTools = s.tools || [];
    const TOOL_LIMIT = 6;
    const expanded = Boolean(state.expandedMcpTools[s.id]);
    const visibleTools = expanded ? allTools : allTools.slice(0, TOOL_LIMIT);
    const hiddenCount = Math.max(0, allTools.length - visibleTools.length);
    let toolsHtml = visibleTools.map(t => `<span class="tool-badge" title="${escHtml(t.description)}">${escHtml(t.name)}</span>`).join('');
    if (allTools.length > TOOL_LIMIT) {
      toolsHtml += `<button type="button" class="tool-more-btn mcp-tools-toggle">${expanded ? 'Ver menos' : `Leer más (+${hiddenCount})`}</button>`;
    }
    const testBtnHtml = isConnected ? '' : '<button class="btn btn-sm mcp-test">Conectar</button>';
    const addPathBtnHtml = s.transport === 'stdio' ? '<button class="btn btn-sm mcp-add-path" title="Añadir otra carpeta o ruta permitida">+ Ruta</button>' : '';
    card.innerHTML = `
      <div class="item-top">
        <div>
          <div style="font-size:14px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span class="status-dot ${dotCls}"></span>
            <span>${escHtml(s.name)}</span>
            ${slashTag}
            <span class="tag-soft">${escHtml(s.transport.toUpperCase())}</span>
            ${stTxt}
          </div>
          <div style="font-family:var(--font-mono);font-size:11.5px;color:var(--muted);margin-top:5px;">${escHtml(endpoint)}</div>
          ${s.last_error ? formatErrorBoxHtml(s.last_error) : ''}
          ${toolsHtml ? `<div class="tool-badges">${toolsHtml}</div>` : ''}
        </div>
        <div class="item-actions">
          <label class="switch" title="Activar en chat"><input type="checkbox" ${s.enabled ? 'checked' : ''} class="mcp-tog" /><span class="slider"></span></label>
          ${addPathBtnHtml}
          <button type="button" class="btn btn-sm mcp-edit" title="Editar configuración">${ICONS.edit}<span>Editar</span></button>
          ${testBtnHtml}
          <button class="btn btn-sm btn-danger mcp-del">${ICONS.trash}</button>
        </div>
      </div>
      <div class="mcp-edit-panel" style="display:none;">
        <div class="form-grid" style="margin-top:0;">
          <div class="field">
            <label>Nombre</label>
            <input class="clean-input mcp-ed-name" value="${escHtml(s.name)}" />
          </div>
          <div class="field">
            <label>Transporte</label>
            <select class="clean-select mcp-ed-tr">
              <option value="stdio" ${s.transport === 'stdio' ? 'selected' : ''}>Stdio (local)</option>
              <option value="http" ${s.transport === 'http' ? 'selected' : ''}>HTTP / Streamable</option>
            </select>
          </div>
          <div class="field mcp-ed-stdio" style="${s.transport === 'http' ? 'display:none' : ''}">
            <label>Comando</label>
            <input class="clean-input mcp-ed-cmd" value="${escHtml(s.command || '')}" />
          </div>
          <div class="field mcp-ed-stdio" style="${s.transport === 'http' ? 'display:none' : ''}">
            <label>Argumentos</label>
            <input class="clean-input mcp-ed-args" value="${escHtml((s.args || []).join(' '))}" />
          </div>
          <div class="field mcp-ed-http" style="${s.transport === 'http' ? '' : 'display:none'}">
            <label>URL del servidor</label>
            <input class="clean-input mcp-ed-url" value="${escHtml(s.url || '')}" />
          </div>
        </div>
        <div class="field">
          <label class="mcp-ed-extra-lbl">${s.transport === 'http' ? 'Cabeceras extra (CLAVE=valor, vacío para conservar)' : 'Variables de entorno extra (CLAVE=valor, vacío para conservar)'}</label>
          <textarea class="clean-textarea mcp-ed-extra" rows="2" placeholder="Vacío para conservar credenciales actuales..."></textarea>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-sm mcp-ed-cancel">Cancelar</button>
          <button type="button" class="btn btn-sm btn-primary mcp-ed-save">Guardar y reconectar</button>
        </div>
      </div>`;
    const editPanel = card.querySelector('.mcp-edit-panel');
    const editBtn = card.querySelector('.mcp-edit');
    const edTr = card.querySelector('.mcp-ed-tr');
    const syncEditFields = () => {
      const isH = edTr.value === 'http';
      card.querySelectorAll('.mcp-ed-stdio').forEach(el => { el.style.display = isH ? 'none' : ''; });
      card.querySelectorAll('.mcp-ed-http').forEach(el => { el.style.display = isH ? '' : 'none'; });
      card.querySelector('.mcp-ed-extra-lbl').textContent = isH
        ? 'Cabeceras extra (CLAVE=valor, vacío para conservar)'
        : 'Variables de entorno extra (CLAVE=valor, vacío para conservar)';
    };
    edTr.onchange = syncEditFields;
    editBtn.onclick = () => {
      const open = editPanel.style.display === 'none';
      editPanel.style.display = open ? 'flex' : 'none';
    };
    card.querySelector('.mcp-ed-cancel').onclick = () => { editPanel.style.display = 'none'; };
    card.querySelector('.mcp-ed-save').onclick = async (e) => {
      const saveB = e.currentTarget;
      const isH = edTr.value === 'http';
      const extraMap = parseKeyValLines(card.querySelector('.mcp-ed-extra').value);
      const payload = {
        name: card.querySelector('.mcp-ed-name').value.trim(),
        transport: edTr.value,
        command: isH ? '' : card.querySelector('.mcp-ed-cmd').value.trim(),
        args: isH ? [] : card.querySelector('.mcp-ed-args').value.trim(),
        url: isH ? card.querySelector('.mcp-ed-url').value.trim() : '',
        auto_connect: true,
      };
      if (Object.keys(extraMap).length) {
        if (isH) payload.headers = extraMap;
        else payload.env = extraMap;
      }
      saveB.disabled = true; saveB.innerHTML = `${ICONS.loader}<span>Guardando...</span>`;
      const r = await fetch(`/api/mcps/${s.id}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      const d = await r.json();
      saveB.disabled = false; saveB.textContent = 'Guardar y reconectar';
      if (!r.ok) return showToast(d.error || 'No se pudo actualizar el MCP', 'err');
      const ok = d.server && d.server.last_status === 'connected';
      showToast(ok ? `MCP ${d.server.name} actualizado (${d.server.tool_count} herramientas)` : `MCP actualizado (sin conexión)`, ok ? 'ok' : 'err');
      loadMcps();
    };
    const addPathBtn = card.querySelector('.mcp-add-path');
    if (addPathBtn) {
      addPathBtn.onclick = async () => {
        const raw = await uiPrompt(`Añadir nueva(s) ruta(s) a «${s.name}» (separadas por coma):`, '/home/usuario/carpeta', { title: 'Añadir ruta MCP', confirmLabel: 'Añadir' });
        if (!raw || !raw.trim()) return;
        const r = await fetch(`/api/mcps/${s.id}/paths`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ paths: raw.trim(), auto_connect: true }),
        });
        const d = await r.json();
        if (!r.ok) return showToast(d.error || 'No se pudo añadir la ruta', 'err');
        showToast(`Ruta añadida a ${s.name}`);
        loadMcps();
      };
    }
    card.querySelector('.mcp-tog').onchange = async (e) => {
      await fetch(`/api/mcps/${s.id}/toggle`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: e.target.checked }),
      });
      showToast(e.target.checked ? `MCP ${s.name} activado` : `MCP ${s.name} desactivado`);
      loadMcps();
    };
    const testBtn = card.querySelector('.mcp-test');
    if (testBtn) {
      testBtn.onclick = async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Conectando...</span>`;
        const r = await fetch(`/api/mcps/${s.id}/test`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        const d = await r.json();
        btn.disabled = false; btn.textContent = 'Conectar';
        if (r.ok && d.server) {
          showToast(
            d.server.last_status === 'connected' ? `MCP ${s.name}: ${d.server.tool_count} herramientas` : `Error en ${s.name}`,
            d.server.last_status === 'connected' ? 'ok' : 'err'
          );
          loadMcps();
        }
      };
    }
    const moreBtn = card.querySelector('.mcp-tools-toggle');
    if (moreBtn) {
      moreBtn.onclick = () => {
        state.expandedMcpTools[s.id] = !state.expandedMcpTools[s.id];
        renderMcps();
      };
    }
    card.querySelector('.mcp-del').onclick = async () => {
      await fetch(`/api/mcps/${s.id}`, { method: 'DELETE' });
      showToast(`MCP ${s.name} eliminado`);
      loadMcps();
    };
    box.appendChild(card);
  }
}

async function loadHistory() {
  try {
    const q = ($('historyFilter')?.value || '').trim();
    const qs = new URLSearchParams({ limit: String(state.reportLimit), offset: '0' });
    if (q) qs.set('q', q);
    const res = await fetch(`/api/research/history?${qs.toString()}`);
    const data = await res.json();
    state.allReports = data.reports || [];
    state.reportTotal = typeof data.total === 'number' ? data.total : state.allReports.length;
    state.reportHasMore = Boolean(data.has_more);
    $('reportCount').textContent = String(state.reportTotal);
    renderHistoryList();
  } catch (_) {}
}

function renderHistoryList() {
  const list = $('historyList');
  list.innerHTML = '';
  const items = state.allReports || [];
  if (!items.length) {
    list.innerHTML = '<div style="font-size:12px;color:var(--muted);padding:6px 8px;">Sin informes todavía</div>';
    return;
  }
  for (const r of items) {
    const item = document.createElement('div');
    item.className = 'history-item';
    const body = document.createElement('div');
    body.className = 'history-body';
    const rDate = formatConvShortTime(r.created_at);
    const rFull = formatConvFullDate(r.created_at);
    body.title = rFull ? `${r.topic}\n${rFull}` : r.topic;
    body.innerHTML = `<div class="conv-row-head"><div class="history-title">${escHtml(r.topic)}</div>${rDate ? `<span class="conv-time-tag" title="${escHtml(rFull)}">${escHtml(rDate)}</span>` : ''}</div><div class="history-meta">${escHtml(r.alias)} · Rigor ${r.rigor_level}/5</div>`;
    body.onclick = async () => {
      const fullRes = await fetch(`/api/research/history/${r.id}`);
      const full = await fullRes.json();
      $('feed').innerHTML = '';
      appendReportCard(full);
    };
    const delBtn = document.createElement('button');
    delBtn.className = 'history-del';
    delBtn.title = 'Eliminar informe';
    delBtn.innerHTML = ICONS.trash;
    delBtn.onclick = async (e) => {
      e.stopPropagation();
      await fetch(`/api/research/history/${r.id}`, { method: 'DELETE' });
      loadHistory();
      showToast('Informe eliminado');
    };
    item.append(body, delBtn);
    list.appendChild(item);
  }
  const remaining = Math.max(0, state.reportTotal - items.length);
  if (state.reportHasMore || (state.reportLimit > 6 && items.length > 6)) {
    const row = document.createElement('div');
    row.className = 'sb-more-row';
    if (state.reportHasMore && remaining > 0) {
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'sb-more-btn';
      more.textContent = `Ver más (${remaining} más)`;
      more.onclick = () => { state.reportLimit += 15; loadHistory(); };
      row.appendChild(more);
    }
    if (state.reportLimit > 6 && items.length > 6) {
      const less = document.createElement('button');
      less.type = 'button';
      less.className = 'sb-more-btn';
      less.textContent = 'Menos';
      less.onclick = () => { state.reportLimit = 6; loadHistory(); };
      row.appendChild(less);
    }
    list.appendChild(row);
  }
}

/* Isolated Projects (Folders + Instructions File Loader) */
async function loadProjects() {
  try {
    const res = await fetch('/api/projects');
    if (!res.ok) return;
    const data = await res.json();
    state.projects = data.projects || [];
    $('projCount').textContent = String(state.projects.length);
    renderProjectsSidebar();
  } catch (_) {}
}

async function loadProjectFolderConversations(projectId) {
  try {
    const res = await fetch(`/api/projects/${projectId}`);
    if (!res.ok) return;
    const data = await res.json();
    state.projectConvsCache[projectId] = data.conversations || [];
    renderProjectsSidebar();
  } catch (_) {}
}

async function loadInstructionsFromFile(file, targetTextarea) {
  if (!file || !targetTextarea) return;
  const lower = (file.name || '').toLowerCase();
  const plainExts = ['.txt', '.md', '.markdown', '.json', '.yaml', '.yml', '.csv', '.ini', '.toml', '.prompt'];
  try {
    let text = '';
    if (plainExts.some(ext => lower.endsWith(ext))) {
      text = await new Promise((resolve, reject) => {
        const fr = new FileReader();
        fr.onload = () => resolve(String(fr.result || ''));
        fr.onerror = reject;
        fr.readAsText(file);
      });
    } else {
      const b64 = await new Promise((resolve, reject) => {
        const fr = new FileReader();
        fr.onload = () => resolve(String(fr.result || ''));
        fr.onerror = reject;
        fr.readAsDataURL(file);
      });
      const r = await fetch('/api/attachments/extract', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename: file.name, content_b64: b64, include_text: true, store: false }),
      });
      const d = await r.json();
      if (!r.ok) return showToast(d.error || `Error leyendo ${file.name}`, 'err');
      text = ((d.attachments || []).map(a => a.text || '').filter(Boolean)).join('\n\n');
    }
    text = text.trim();
    if (!text) return showToast(`No se encontró texto legible en ${file.name}`, 'err');
    const existing = targetTextarea.value.trim();
    targetTextarea.value = existing ? `${existing}\n\n${text}` : text;
    showToast(`Instrucciones cargadas desde ${file.name}`);
  } catch (_) {
    showToast(`No se pudo leer ${file.name}`, 'err');
  }
}

function renderProjectsSidebar() {
  const list = $('projList');
  if (!list) return;
  list.innerHTML = '';
  if (!state.projects.length) {
    list.innerHTML = '<div style="font-size:12px;color:var(--muted);padding:4px 8px;">Pulsa + para crear una carpeta de proyecto</div>';
    return;
  }
  for (const p of state.projects) {
    const isOpen = Boolean(state.openProjectFolders[p.id]);
    const wrap = document.createElement('div');
    wrap.className = `proj-folder ${isOpen ? 'open' : ''}`;

    const row = document.createElement('div');
    row.className = `proj-folder-row ${p.id === state.activeProjectId ? 'active' : ''}`;
    const pColor = escHtml(p.color || '#6ea8fe');
    row.innerHTML = `
      <div class="proj-folder-left">
        <span class="proj-folder-chev">${ICONS.chevRight}</span>
        <span style="color:${pColor};display:grid;place-items:center;">${ICONS.folder}</span>
        <span class="proj-folder-name" title="${escHtml(p.name)}">${escHtml(p.name)}</span>
        <span class="proj-folder-cnt">${p.conversation_count || 0}</span>
      </div>
      <div class="proj-folder-actions">
        <button type="button" class="sb-mini-btn p-new-chat" title="Nuevo chat en este proyecto">${ICONS.plus}</button>
        <button type="button" class="sb-mini-btn p-edit" title="Editar proyecto e instrucciones">${ICONS.edit}</button>
        <button type="button" class="sb-mini-btn p-del" title="Eliminar proyecto">${ICONS.trash}</button>
      </div>`;

    row.onclick = () => {
      const next = !state.openProjectFolders[p.id];
      state.openProjectFolders[p.id] = next;
      if (next) {
        loadProjectFolderConversations(p.id);
      }
      renderProjectsSidebar();
    };
    row.querySelector('.p-new-chat').onclick = (e) => {
      e.stopPropagation();
      state.activeProjectId = p.id;
      state.openProjectFolders[p.id] = true;
      resetToEmptyState({ keepProject: true });
      $('promptInput').focus();
    };
    row.querySelector('.p-edit').onclick = (e) => {
      e.stopPropagation();
      state.openProjectFolders[p.id] = true;
      openProjectWorkspace(p.id);
    };
    row.querySelector('.p-del').onclick = async (e) => {
      e.stopPropagation();
      await fetch(`/api/projects/${p.id}`, { method: 'DELETE' });
      delete state.openProjectFolders[p.id];
      delete state.projectConvsCache[p.id];
      if (state.activeProjectId === p.id) resetToEmptyState({ keepProject: false });
      await loadProjects();
      loadMemory();
      showToast('Proyecto eliminado');
    };

    const childrenBox = document.createElement('div');
    childrenBox.className = 'proj-folder-children';
    childrenBox.style.borderLeftColor = p.color || '#6ea8fe';
    if (isOpen) {
      const cached = state.projectConvsCache[p.id];
      if (!cached) {
        childrenBox.innerHTML = '<div class="proj-child-empty">Cargando chats...</div>';
      } else if (!cached.length) {
        childrenBox.innerHTML = '<div class="proj-child-empty">Carpeta vacía — pulsa + para iniciar un chat</div>';
      } else {
        for (const c of cached) {
          const ci = document.createElement('div');
          ci.className = `proj-child-item ${c.id === state.currentConvId ? 'active' : ''}`;
          const pDate = formatConvShortTime(c.updated_at || c.created_at);
          const pFull = formatConvFullDate(c.updated_at || c.created_at);
          ci.innerHTML = `<span class="proj-child-title" title="${escHtml(pFull ? `${c.title} · ${pFull}` : c.title)}">${escHtml(c.title)}</span>${pDate ? `<span class="proj-child-date" title="${escHtml(pFull)}">${escHtml(pDate)}</span>` : ''}<span class="history-actions"><button type="button" class="history-act" title="Renombrar conversación">${ICONS.edit}</button><button type="button" class="history-del" title="Eliminar conversación">${ICONS.trash}</button></span>`;
          ci.onclick = () => openConversation(c.id);
          ci.querySelector('.history-act').onclick = (e) => {
            e.stopPropagation();
            renameConversation(c.id, c.title, p.id);
          };
          ci.querySelector('.history-del').onclick = async (e) => {
            e.stopPropagation();
            await fetch(`/api/conversations/${c.id}`, { method: 'DELETE' });
            if (state.currentConvId === c.id) resetToEmptyState({ keepProject: true });
            await loadProjects();
            await loadProjectFolderConversations(p.id);
            showToast('Conversación eliminada');
          };
          childrenBox.appendChild(ci);
        }
      }
    }

    wrap.append(row, childrenBox);
    list.appendChild(wrap);
  }
}

function showNewProjectForm() {
  state.activeProjectId = '';
  renderProjectsSidebar();
  switchView('project');
  $('projViewTitle').textContent = 'Nuevo proyecto';
  $('projViewSub').textContent = 'Crea una carpeta aislada con instrucciones propias y contexto compartido solo entre sus conversaciones.';
  $('projViewActions').innerHTML = '';
  $('projCreateCard').style.display = 'block';
  $('projDetailArea').style.display = 'none';
  if ($('projOverviewArea')) $('projOverviewArea').style.display = 'none';
  $('projNewName').focus();
}

async function openProjectWorkspace(projectId) {
  const res = await fetch(`/api/projects/${projectId}`);
  if (!res.ok) return showToast('No se pudo cargar el proyecto', 'err');
  const data = await res.json();
  const proj = data.project;
  const convs = data.conversations || [];
  state.activeProjectId = proj.id;
  state.openProjectFolders[proj.id] = true;
  state.projectConvsCache[proj.id] = convs;
  state.projEditColor = proj.color || '#6ea8fe';
  renderProjectsSidebar();
  switchView('project');
  $('projCreateCard').style.display = 'none';
  if ($('projOverviewArea')) $('projOverviewArea').style.display = 'none';
  $('projDetailArea').style.display = 'block';
  $('projViewTitle').innerHTML = `<span style="display:inline-flex;align-items:center;gap:10px;"><span class="proj-dot" style="width:12px;height:12px;background:${escHtml(proj.color)}"></span><span>${escHtml(proj.name)}</span></span>`;
  $('projViewSub').textContent = proj.description || 'Carpeta aislada: las conversaciones aquí comparten contexto entre sí sin mezclarse con otros chats.';
  $('projEditName').value = proj.name || '';
  for (const s of $('projEditColorDots').querySelectorAll('.color-swatch')) {
    s.classList.toggle('active', s.dataset.color === state.projEditColor);
  }
  $('projEditDesc').value = proj.description || '';
  $('projEditInst').value = proj.instructions || '';
  $('projConvCount').textContent = String(convs.length);
  loadProjectFiles(proj.id);

  const actBox = $('projViewActions');
  actBox.innerHTML = '';
  const newChatBtn = document.createElement('button');
  newChatBtn.className = 'btn btn-primary';
  newChatBtn.innerHTML = `${ICONS.play}<span>Nuevo chat en este proyecto</span>`;
  newChatBtn.onclick = () => {
    state.activeProjectId = proj.id;
    resetToEmptyState({ keepProject: true });
    $('promptInput').focus();
  };
  const delProjBtn = document.createElement('button');
  delProjBtn.className = 'btn btn-danger';
  delProjBtn.innerHTML = `${ICONS.trash}<span>Eliminar</span>`;
  delProjBtn.onclick = async () => {
    await fetch(`/api/projects/${proj.id}`, { method: 'DELETE' });
    delete state.openProjectFolders[proj.id];
    delete state.projectConvsCache[proj.id];
    resetToEmptyState({ keepProject: false });
    await loadProjects();
    showToast('Proyecto eliminado');
  };
  actBox.append(newChatBtn, delProjBtn);

  const list = $('projConvList');
  list.innerHTML = '';
  if (!convs.length) {
    list.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">Aún no hay conversaciones en este proyecto. Pulsa «Nuevo chat en este proyecto» para empezar.</div>';
    return;
  }
  for (const c of convs) {
    const card = document.createElement('div');
    card.className = 'item-card';
    card.style.cursor = 'pointer';
    card.innerHTML = `
      <div class="item-top" style="align-items:center;">
        <div>
          <div style="font-size:14px;font-weight:500;">${escHtml(c.title)}</div>
          <div style="font-size:11.5px;color:var(--muted);margin-top:3px;">${escHtml(c.model || 'chat')} · ${c.message_count || 0} msgs · ${escHtml(formatConvFullDate(c.updated_at || c.created_at) || c.updated_at || '')}</div>
        </div>
        <button type="button" class="btn btn-sm btn-danger pconv-del">${ICONS.trash}</button>
      </div>`;
    card.onclick = () => openConversation(c.id);
    card.querySelector('.pconv-del').onclick = async (e) => {
      e.stopPropagation();
      await fetch(`/api/conversations/${c.id}`, { method: 'DELETE' });
      await loadProjects();
      openProjectWorkspace(proj.id);
      showToast('Conversación eliminada');
    };
    list.appendChild(card);
  }
}

/* Slash `/` Command Autocomplete (/learn + custom commands + skills + general MCP connectors) */
async function loadCustomCommands() {
  try {
    const [r, sr] = await Promise.all([fetch('/api/commands'), fetch('/api/skills')]);
    if (r.ok) {
      const d = await r.json();
      state.customCommands = Array.isArray(d.commands) ? d.commands : [];
    }
    if (sr.ok) {
      const sd = await sr.json();
      state.userSkills = Array.isArray(sd.skills) ? sd.skills : [];
    }
    if (state.slashOpen) updateSlashMenu();
  } catch (_) {}
}

function buildSlashCandidates(query) {
  const q = String(query || '').toLowerCase();
  const out = [
    {
      cmd: '/learn',
      desc: 'Guardar un recuerdo en tu memoria personal (/learn <dato> o /learn)',
    },
  ];
  for (const c of (state.customCommands || [])) {
    if (!c || !c.name) continue;
    out.push({
      cmd: `/${c.name}`,
      desc: c.description || `Comando personalizado /${c.name}`,
      custom: true,
    });
  }
  for (const sk of (state.userSkills || [])) {
    if (!sk || !sk.name) continue;
    out.push({
      cmd: `/${sk.name}`,
      desc: `Skill · ${sk.description || sk.name}`,
      skill: true,
    });
  }
  const activeMcps = state.mcpServers.filter(s => s.enabled && s.last_status === 'connected' && s.slug);
  for (const s of activeMcps) {
    const cnt = s.tool_count || (s.tools || []).length;
    out.push({
      cmd: `/${s.slug}`,
      desc: `${s.name} · ${cnt} ${cnt === 1 ? 'herramienta' : 'herramientas'} (el modelo decide)`,
    });
  }
  if (!q || q === '/') return out.slice(0, 18);
  return out.filter(item =>
    item.cmd.toLowerCase().includes(q) || item.desc.toLowerCase().includes(q.slice(1))
  ).slice(0, 18);
}

function closeSlashMenu() {
  state.slashOpen = false;
  state.slashItems = [];
  state.slashIdx = 0;
  $('slashMenu')?.classList.remove('open');
}

function applySlashChoice(cmd) {
  const ta = $('promptInput');
  ta.value = `${cmd} `;
  ta.style.height = 'auto';
  ta.style.height = `${Math.min(180, ta.scrollHeight)}px`;
  closeSlashMenu();
  ta.focus();
}

function renderSlashMenu() {
  const menu = $('slashMenu');
  if (!menu) return;
  menu.innerHTML = '';
  const head = document.createElement('div');
  head.className = 'slash-head';
  head.innerHTML = '<span>Comandos (/learn, personalizados, skills y MCP)</span><span>Tab / Enter</span>';
  menu.appendChild(head);
  if (!state.slashItems.length) {
    const empty = document.createElement('div');
    empty.style.cssText = 'font-size:12px;color:var(--muted);padding:8px 10px;';
    empty.textContent = 'No hay conectores MCP conectados. Conecta uno en «Conectores MCP».';
    menu.appendChild(empty);
    menu.classList.add('open');
    state.slashOpen = true;
    return;
  }
  state.slashItems.forEach((item, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `slash-item ${idx === state.slashIdx ? 'active' : ''}`;
    btn.innerHTML = `<span class="slash-cmd">${escHtml(item.cmd)}</span><span class="slash-desc">${escHtml(item.desc)}</span>`;
    btn.onmousedown = (e) => { e.preventDefault(); applySlashChoice(item.cmd); };
    menu.appendChild(btn);
  });
  menu.classList.add('open');
  state.slashOpen = true;
}

function updateSlashMenu() {
  const val = $('promptInput').value;
  if (!val.startsWith('/') || /\s/.test(val)) {
    closeSlashMenu();
    return;
  }
  state.slashItems = buildSlashCandidates(val);
  state.slashIdx = 0;
  renderSlashMenu();
}

/* @ File, Folder & Mixed-Path Autocomplete Menu */
function closeAtMenu() {
  state.atOpen = false;
  state.atItems = [];
  state.atIdx = 0;
  state.atStart = -1;
  state.atEnd = -1;
  $('atMenu')?.classList.remove('open');
}

function removeAtTokenFromInput(replacement = '') {
  const ta = $('promptInput');
  if (state.atStart < 0 || state.atEnd < state.atStart) return;
  const before = ta.value.slice(0, state.atStart);
  const after = ta.value.slice(state.atEnd);
  ta.value = `${before}${replacement}${after}`;
  const newPos = before.length + replacement.length;
  ta.setSelectionRange(newPos, newPos);
  ta.style.height = 'auto';
  ta.style.height = `${Math.min(180, ta.scrollHeight)}px`;
  ta.focus();
}

async function applyAtItem(item, { navigateOnly = false } = {}) {
  if (!item) return;
  if (item.action === 'local_files') {
    removeAtTokenFromInput('');
    closeAtMenu();
    $('fileInput').click();
    return;
  }
  if (item.action === 'local_folder') {
    removeAtTokenFromInput('');
    closeAtMenu();
    $('folderInput').click();
    return;
  }
  if (item.action === 'nav_dir' || (navigateOnly && item.kind === 'dir')) {
    const nextToken = `@${item.display_path}`;
    removeAtTokenFromInput(nextToken);
    updateAtMenu();
    return;
  }
  if (item.action === 'attach_path') {
    removeAtTokenFromInput('');
    closeAtMenu();
    await attachServerPath(item.path);
  }
}

function renderAtMenu() {
  const menu = $('atMenu');
  if (!menu) return;
  menu.innerHTML = '';
  const head = document.createElement('div');
  head.className = 'slash-head';
  head.innerHTML = '<span>Adjuntar archivo o carpeta (@)</span><span>Tab abrir · Enter adjuntar</span>';
  menu.appendChild(head);
  state.atItems.forEach((item, idx) => {
    const row = document.createElement('div');
    row.className = `slash-item ${idx === state.atIdx ? 'active' : ''}`;
    row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:8px;cursor:pointer;';
    const left = document.createElement('span');
    left.style.cssText = 'display:flex;align-items:center;gap:8px;min-width:0;flex:1;';
    left.innerHTML = `<span class="slash-cmd">${escHtml(item.label)}</span><span class="slash-desc">${escHtml(item.desc || '')}</span>`;
    row.appendChild(left);
    if (item.kind === 'dir' && item.path) {
      const attBtn = document.createElement('button');
      attBtn.type = 'button';
      attBtn.className = 'btn btn-sm';
      attBtn.textContent = 'Adjuntar';
      attBtn.onmousedown = (e) => {
        e.preventDefault();
        e.stopPropagation();
        applyAtItem({ action: 'attach_path', path: item.path });
      };
      row.appendChild(attBtn);
    }
    row.onmousedown = (e) => {
      e.preventDefault();
      applyAtItem(item, { navigateOnly: item.kind === 'dir' && item.action !== 'attach_path' });
    };
    menu.appendChild(row);
  });
  menu.classList.add('open');
  state.atOpen = true;
}

function updateAtMenu() {
  const ta = $('promptInput');
  const val = ta.value;
  const cursor = ta.selectionStart != null ? ta.selectionStart : val.length;
  const before = val.slice(0, cursor);
  const m = before.match(/(?:^|\s)@([^\s]*)$/);
  if (!m) {
    closeAtMenu();
    return;
  }
  const q = m[1] || '';
  state.atQuery = q;
  state.atStart = cursor - q.length - 1;
  state.atEnd = cursor;

  const baseItems = [];
  if (!q) {
    baseItems.push(
      { action: 'local_files', label: '@ Archivos de este dispositivo', desc: 'Sube PDF, DOCX, código o imágenes locales' },
      { action: 'local_folder', label: '@ Carpeta de este dispositivo (ruta mixta)', desc: 'Adjunta una carpeta de tu equipo al servidor' },
      { action: 'nav_dir', kind: 'dir', display_path: '~/', path: '~', label: '@~/', desc: 'Explorar carpeta personal del servidor' },
      { action: 'nav_dir', kind: 'dir', display_path: '/', path: '/', label: '@/', desc: 'Explorar rutas del servidor' },
    );
    for (const n of (state.nodes || [])) {
      if (n.ssh_target) {
        baseItems.push({
          action: 'nav_dir',
          display_path: `${n.slug}:~/`,
          label: `@${n.slug}:~/`,
          desc: `Ruta mixta SSH en ${n.name} (${n.ssh_target})`,
        });
      }
    }
    state.atItems = baseItems;
    state.atIdx = 0;
    renderAtMenu();
    return;
  }

  // SSH / Hybrid node mixed path: user@host:/path or node:/path
  if (/^(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9._-]+:(?:\/|~\/)/.test(q)) {
    state.atItems = [
      { action: 'attach_path', path: q, label: `@${q}`, desc: 'Adjuntar ruta remota vía SSH (ruta mixta)' },
    ];
    state.atIdx = 0;
    renderAtMenu();
    return;
  }

  // Filter local quick actions if typing plain words like @carpeta / @local
  if (!q.startsWith('/') && !q.startsWith('~') && !q.startsWith('.')) {
    const low = q.toLowerCase();
    const quick = [
      { action: 'local_files', label: '@ Archivos de este dispositivo', desc: 'Selector de archivos local' },
      { action: 'local_folder', label: '@ Carpeta de este dispositivo (ruta mixta)', desc: 'Selector de carpeta local' },
    ].filter(x => x.label.toLowerCase().includes(low) || x.desc.toLowerCase().includes(low));
    state.atItems = [
      ...quick,
      { action: 'nav_dir', kind: 'dir', display_path: `~/${q}`, path: `~/${q}`, label: `@~/${q}`, desc: 'Buscar en carpeta personal del servidor' },
    ];
    state.atIdx = 0;
    renderAtMenu();
  }

  clearTimeout(state.atDebounce);
  const browseQuery = (q.startsWith('/') || q.startsWith('~') || q.startsWith('.')) ? q : `~/${q}`;
  state.atDebounce = setTimeout(async () => {
    try {
      const r = await fetch(`/api/fs/browse?q=${encodeURIComponent(browseQuery)}&limit=20`);
      if (!r.ok) return;
      const d = await r.json();
      if (state.atQuery !== q) return;
      const entries = d.entries || [];
      const items = [];
      if (browseQuery.endsWith('/') || entries.length === 0) {
        items.push({
          action: 'attach_path',
          path: browseQuery,
          label: `Adjuntar ${browseQuery}`,
          desc: 'Incluir esta ruta en el contexto del chat',
        });
      }
      for (const e of entries) {
        items.push({
          action: e.kind === 'dir' ? 'nav_dir' : 'attach_path',
          kind: e.kind,
          path: e.path,
          display_path: e.display_path,
          label: `${e.kind === 'dir' ? '📁' : '📄'} ${e.display_path}`,
          desc: e.kind === 'dir' ? 'Tab para abrir · botón Adjuntar' : fmtBytes(e.size_bytes),
        });
      }
      if (items.length) {
        state.atItems = items;
        state.atIdx = 0;
        renderAtMenu();
      }
    } catch (_) {}
  }, 140);
}

/* User Memory View */
async function loadMemory() {
  try {
    const res = await fetch('/api/memory');
    const data = await res.json();
    state.memoryEnabled = Boolean(data.enabled);
    state.memoryFacts = data.facts || [];
    $('memoryCount').textContent = String(state.memoryFacts.length);
    $('memoryCount').classList.toggle('ok', state.memoryEnabled && state.memoryFacts.length > 0);
    if ($('memEnabledChk')) $('memEnabledChk').checked = state.memoryEnabled;
    renderMemoryView();
    loadCustomCommandsAndSkills();
  } catch (_) {}
}

async function loadCustomCommandsAndSkills() {
  try {
    const [cmdRes, skRes, ragRes] = await Promise.all([
      fetch('/api/commands'),
      fetch('/api/skills'),
      fetch('/api/rag/stats'),
    ]);
    if (cmdRes.ok) {
      const cd = await cmdRes.json();
      state.customCommands = cd.commands || [];
      renderCustomCommandsCard();
    }
    if (skRes.ok) {
      const sd = await skRes.json();
      state.userSkills = Array.isArray(sd.skills) ? sd.skills : [];
      renderSkillsCard(state.userSkills);
    }
    if (ragRes.ok) {
      const rd = await ragRes.json();
      const isHybrid = rd.mode === 'hybrid_rrf' || (rd.embeddings_total || 0) > 0;
      const lvl = isHybrid ? 'Nivel 2 · Híbrido (FTS5 + Embeddings)' : 'Nivel 1 · FTS5 BM25';
      const chunksN = rd.chunks_total ?? rd.chunks ?? 0;
      const sourcesN = Object.keys(rd.by_source || {}).length;
      const embN = rd.embeddings_total || 0;
      const embModel = rd.embed_model || rd.configured_embed_model || '';
      if ($('ragLevelBadge')) $('ragLevelBadge').textContent = isHybrid ? 'RAG Híbrido' : 'RAG FTS5';
      if ($('memRagStatsText')) {
        $('memRagStatsText').textContent = `${lvl} · ${chunksN} fragmentos (${sourcesN} tipos${embN ? `, ${embN} vectores` : ''})${embModel ? ` · Modelo: ${embModel}` : ''}`;
      }
      if ($('memRagEmbedInput') && document.activeElement !== $('memRagEmbedInput')) {
        $('memRagEmbedInput').value = rd.configured_embed_model || rd.embed_model || '';
      }
      if ($('memRagUseEmbChk')) {
        $('memRagUseEmbChk').checked = Boolean(rd.embeddings_enabled || isHybrid);
      }
    }
  } catch (_) {}
}

function renderCustomCommandsCard() {
  const list = $('customCommandsList');
  const badge = $('customCmdCountBadge');
  const cmds = state.customCommands || [];
  if (badge) badge.textContent = String(cmds.length);
  if (!list) return;
  list.innerHTML = '';
  if (!cmds.length) {
    list.innerHTML = '<div style="font-size:12px;color:var(--muted);">Aún no tienes comandos <code>/</code> personalizados. Crea uno abajo para usarlo desde el chat o Telegram.</div>';
    return;
  }
  for (const c of cmds) {
    const row = document.createElement('div');
    row.className = 'user-row';
    row.innerHTML = `
      <div style="min-width:0;flex:1;">
        <div style="font-weight:600;font-size:13px;"><code>/${escHtml(c.name)}</code>${c.description ? ` <span style="font-weight:400;color:var(--text-soft);">— ${escHtml(c.description)}</span>` : ''}</div>
        <div style="font-size:11.5px;color:var(--muted);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escHtml(c.prompt_template || '')}</div>
      </div>
      <button type="button" class="btn btn-sm btn-danger cmd-del-btn" title="Eliminar comando">${ICONS.trash}</button>`;
    row.querySelector('.cmd-del-btn').onclick = async () => {
      await fetch(`/api/commands/${encodeURIComponent(c.name)}`, { method: 'DELETE' });
      showToast(`Comando /${c.name} eliminado`);
      await loadCustomCommandsAndSkills();
    };
    list.appendChild(row);
  }
}

function renderSkillsCard(skills) {
  const box = $('skillsListBox');
  if (!box) return;
  box.innerHTML = '';
  if (!skills.length) {
    box.innerHTML = '<div style="font-size:12px;color:var(--muted);">No hay skills instaladas para este usuario. Instala una arriba desde GitHub, pulsa «Importar locales» o usa <code>llmctl skill add &lt;owner/repo&gt;</code>.</div>';
    return;
  }
  for (const sk of skills) {
    const row = document.createElement('div');
    row.className = 'user-row';
    row.innerHTML = `
      <div style="min-width:0;flex:1;">
        <div style="font-weight:600;font-size:13px;">${escHtml(sk.name)}</div>
        ${sk.description ? `<div style="font-size:11.5px;color:var(--muted);margin-top:2px;">${escHtml(sk.description)}</div>` : ''}
      </div>
      <button type="button" class="btn btn-sm btn-danger sk-del-btn" title="Eliminar skill">${ICONS.trash}</button>`;
    row.querySelector('.sk-del-btn').onclick = async () => {
      if (!await uiConfirm(`¿Eliminar la skill «${sk.name}» de este usuario?`, { title: 'Eliminar skill', confirmLabel: 'Eliminar', danger: true })) return;
      await fetch(`/api/skills/${encodeURIComponent(sk.name)}`, { method: 'DELETE' });
      showToast(`Skill «${sk.name}» eliminada`);
      await loadCustomCommandsAndSkills();
    };
    box.appendChild(row);
  }
}

if ($('skillInstallBtn')) {
  $('skillInstallBtn').onclick = async () => {
    const srcInput = $('skillSourceInput');
    const source = (srcInput?.value || '').trim();
    if (!source) return showToast('Indica un repositorio GitHub (ej: owner/repo)', 'err');
    const btn = $('skillInstallBtn');
    const prev = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Instalando...';
    try {
      const r = await fetch('/api/skills', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'add', source }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || !d.ok) {
        showToast(d.error || 'No se pudo instalar la skill', 'err');
        return;
      }
      if (srcInput) srcInput.value = '';
      const count = (d.installed || []).length;
      showToast(count ? `Instaladas ${count} skill(s): ${(d.installed || []).join(', ')}` : 'Skill instalada');
      await loadCustomCommandsAndSkills();
    } catch (e) {
      showToast('Error instalando skill: ' + e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = prev;
    }
  };
}

if ($('skillImportLocalBtn')) {
  $('skillImportLocalBtn').onclick = async () => {
    const btn = $('skillImportLocalBtn');
    const prev = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Importando...';
    try {
      const r = await fetch('/api/skills', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'import' }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || !d.ok) {
        showToast(d.error || 'No se pudieron importar skills locales', 'err');
        return;
      }
      const n = (d.installed || []).length;
      showToast(n ? `Importadas ${n} skill(s) locales` : 'No se encontraron nuevas skills locales');
      await loadCustomCommandsAndSkills();
    } catch (e) {
      showToast('Error importando skills: ' + e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = prev;
    }
  };
}

if ($('saveSlashCmdBtn')) {
  $('saveSlashCmdBtn').onclick = async () => {
    const name = ($('newSlashCmdName')?.value || '').trim().replace(/^\/+/, '');
    const description = ($('newSlashCmdDesc')?.value || '').trim();
    const prompt_template = ($('newSlashCmdTpl')?.value || '').trim();
    if (!name || !prompt_template) return showToast('Indica nombre y plantilla del comando /', 'err');
    const r = await fetch('/api/commands', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, description, prompt_template }),
    });
    const d = await r.json();
    if (!r.ok) return showToast(d.error || 'No se pudo guardar el comando', 'err');
    if ($('newSlashCmdName')) $('newSlashCmdName').value = '';
    if ($('newSlashCmdDesc')) $('newSlashCmdDesc').value = '';
    if ($('newSlashCmdTpl')) $('newSlashCmdTpl').value = '';
    showToast(`Comando /${d.command.name} guardado`, 'ok');
    await loadCustomCommandsAndSkills();
  };
}
if ($('memRagReindexBtn')) {
  $('memRagReindexBtn').onclick = async () => {
    const btn = $('memRagReindexBtn');
    const useEmb = Boolean($('memRagUseEmbChk')?.checked);
    const embedModel = ($('memRagEmbedInput')?.value || '').trim();
    btn.disabled = true;
    try {
      const r = await fetch('/api/rag/reindex', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ embeddings: useEmb, embed_model: embedModel }),
      });
      if (r.ok) {
        const d = await r.json();
        showToast(`Índice RAG reindexado (${d.total_chunks ?? 0} fragmentos)`, 'ok');
      } else {
        showToast('No se pudo reindexar el RAG', 'err');
      }
      await loadCustomCommandsAndSkills();
    } finally {
      btn.disabled = false;
    }
  };
}

function renderMemoryView() {
  const ownerBadge = $('memOwnerBadge');
  const scopeBadge = $('memShareScopeBadge');
  const au = state.activeUser || { id: 'default', username: 'principal', display_name: 'Usuario principal' };
  if (ownerBadge) {
    ownerBadge.textContent = `Propietario: ${au.display_name || au.username} (@${au.username || au.id}) · Privada`;
  }
  if (scopeBadge) {
    const link = state.nodeLink;
    const share = (au.node_sharing || state.nodeSharing || {});
    const scopes = Array.isArray(share.scopes) ? share.scopes : [];
    const userNodes = Array.isArray(au.nodes) ? au.nodes : (state.nodes || []);
    if (link && link.enabled) {
      scopeBadge.textContent = `Nodo @${link.slug || link.node_name} → central (${link.central_user || 'default'})`;
    } else if (share.mode && share.mode !== 'none' && scopes.includes('memory') && userNodes.length) {
      const names = userNodes.slice(0, 3).map(n => `@${n.slug || n.name}`).join(', ');
      scopeBadge.textContent = `Sincroniza memoria con: ${names}${userNodes.length > 3 ? ` +${userNodes.length - 3}` : ''}`;
    } else if (userNodes.length) {
      scopeBadge.textContent = `Solo en este servidor · ${userNodes.length} nodo(s) vinculados sin compartir memoria`;
    } else {
      scopeBadge.textContent = 'Solo en este usuario · Aislada de otros usuarios';
    }
  }
  const box = $('memFactList');
  if (!box) return;
  box.innerHTML = '';
  if (!state.memoryFacts.length) {
    box.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">Aún no hay recuerdos guardados. A medida que converses (fuera de chats temporales), llmctl irá aprendiendo tus preferencias automáticamente, o puedes añadir uno arriba.</div>';
    return;
  }
  for (const f of state.memoryFacts) {
    const row = document.createElement('div');
    row.className = 'fact-card';
    row.innerHTML = `
      <div style="display:flex;align-items:center;gap:10px;min-width:0;flex:1;">
        <span class="tag-soft on">${escHtml(f.category || 'contexto')}</span>
        <span class="fact-text">${escHtml(f.text)}</span>
      </div>
      <button type="button" class="btn btn-sm btn-danger mem-del">${ICONS.trash}</button>`;
    row.querySelector('.mem-del').onclick = async () => {
      await fetch(`/api/memory/facts/${f.id}`, { method: 'DELETE' });
      loadMemory();
      showToast('Recuerdo eliminado');
    };
    box.appendChild(row);
  }
}

/* Privacy & Data Sovereignty View */
function fmtBytes(n) {
  const v = Number(n || 0);
  if (v < 1024) return `${v} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KiB`;
  return `${(v / (1024 * 1024)).toFixed(2)} MiB`;
}

async function loadAuthSessions() {
  const list = $('authSessionsList');
  const revBtn = $('revokeOtherSessionsBtn');
  if (!list) return;
  try {
    const res = await fetch('/api/auth/sessions');
    if (!res.ok) {
      list.textContent = 'No se pudieron consultar las sesiones activas.';
      if (revBtn) revBtn.style.display = 'none';
      return;
    }
    const d = await res.json();
    const sessions = d.sessions || [];
    if (!sessions.length) {
      list.textContent = 'No hay sesiones persistentes activas (modo acceso local sin contraseña o sin sesiones guardadas).';
      if (revBtn) revBtn.style.display = 'none';
      return;
    }
    const othersCount = sessions.filter(s => !s.current).length;
    if (revBtn) {
      revBtn.style.display = othersCount > 0 ? 'inline-flex' : 'none';
      revBtn.onclick = async () => {
        if (!await uiConfirm(`¿Cerrar las otras ${othersCount} sesión(es) activas en otros navegadores o dispositivos?`, { title: 'Cerrar otras sesiones', confirmLabel: 'Cerrar sesiones', danger: true })) return;
        const rr = await fetch('/api/auth/sessions/revoke-others', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        if (rr.ok) {
          const rd = await rr.json();
          showToast(`Se cerraron ${rd.revoked || 0} sesión(es)`);
          await loadAuthSessions();
        }
      };
    }
    list.innerHTML = '';
    for (const s of sessions) {
      const row = document.createElement('div');
      row.className = 'priv-row';
      const created = formatConvFullDate(s.created_at) || String(s.created_at || '');
      const expires = formatConvFullDate(s.expires_at) || String(s.expires_at || '');
      row.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div style="font-size:13px;font-weight:500;display:flex;align-items:center;gap:8px;">
            <span>Sesión <code>${escHtml(s.id || 'web')}</code></span>
            ${s.current ? '<span class="tag-soft ok">Sesión actual</span>' : '<span class="tag-soft">Otro dispositivo</span>'}
          </div>
          <div class="priv-path">Iniciada: ${escHtml(created || '—')} · Expira: ${escHtml(expires || '—')}</div>
        </div>`;
      list.appendChild(row);
    }
  } catch (_) {
    list.textContent = 'Sin información de sesiones.';
  }
}

async function loadPrivacy() {
  try {
    const res = await fetch('/api/privacy/inventory');
    if (!res.ok) return;
    const inv = await res.json();
    renderPrivacyView(inv);
    loadAuthSessions();
  } catch (_) {}
}

function renderPrivacyView(inv) {
  if ($('privTotalSize')) {
    $('privTotalSize').textContent = `Espacio total en disco: ${fmtBytes(inv.total_bytes)}`;
  }
  const filesBox = $('privacyFilesList');
  if (filesBox) {
    filesBox.innerHTML = '';
    for (const f of (inv.files || [])) {
      const row = document.createElement('div');
      row.className = 'priv-row';
      row.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div style="font-size:13px;font-weight:500;">${escHtml(f.label)}</div>
          <div class="priv-path">${escHtml(f.path)}</div>
        </div>
        <span class="tag-soft ${f.exists ? 'ok' : ''}">${f.exists ? fmtBytes(f.size_bytes) : 'Vacío'}</span>`;
      filesBox.appendChild(row);
    }
  }

  const c = inv.counts || {};
  const scopes = [
    { id: 'conversations', label: 'Conversaciones de chat', detail: `${c.conversations_total || 0} conversaciones (+ recuerdos vinculados)` },
    { id: 'projects', label: 'Proyectos y sus conversaciones', detail: `${c.projects || 0} proyectos · ${c.conversations_projects || 0} chats` },
    { id: 'research', label: 'Informes de Deep Research', detail: `${c.research_reports || 0} informes guardados` },
    { id: 'memory', label: 'Memoria aprendida del usuario', detail: `${c.memory_facts || 0} recuerdos en user_memory.json` },
    { id: 'schedules', label: 'Tareas programadas e historial', detail: `${c.scheduled_tasks || 0} tareas · ${c.scheduled_runs || 0} ejecuciones` },
    { id: 'mcps', label: 'Conectores MCP guardados', detail: `${c.mcp_servers || 0} servidores en mcp_servers.json` },
  ];
  const purgeBox = $('privacyPurgeList');
  if (purgeBox) {
    purgeBox.innerHTML = '';
    for (const sc of scopes) {
      const row = document.createElement('div');
      row.className = 'priv-row';
      row.innerHTML = `
        <div>
          <div style="font-size:13px;font-weight:500;">${escHtml(sc.label)}</div>
          <div style="font-size:12px;color:var(--muted);margin-top:2px;">${escHtml(sc.detail)}</div>
        </div>
        <button type="button" class="btn btn-sm btn-danger priv-purge-btn">${ICONS.trash}<span>Borrar de BBDD</span></button>`;
      row.querySelector('.priv-purge-btn').onclick = async () => {
        if (!await uiConfirm(`¿Borrar definitivamente «${sc.label}» de las bases de datos y contextos? Esta acción no se puede deshacer.`, { title: 'Borrar datos', confirmLabel: 'Borrar', danger: true })) return;
        const r = await fetch('/api/privacy/purge', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ scopes: [sc.id] }),
        });
        if (!r.ok) return showToast('Error borrando datos', 'err');
        showToast(`«${sc.label}» borrado físicamente`);
        refreshAllDataViews();
      };
      purgeBox.appendChild(row);
    }
  }
}

function refreshAllDataViews() {
  loadProjects();
  loadConversations();
  loadHistory();
  loadSchedules();
  loadMcps();
  loadMemory();
  loadPrivacy();
}

async function checkAuthStatus() {
  try {
    const r = await fetch('/api/auth/status');
    if (!r.ok) return true;
    const d = await r.json();
    state.homelabRequireLogin = Boolean(d.require_login);
    if ($('logoutBtn')) $('logoutBtn').style.display = state.homelabRequireLogin ? 'grid' : 'none';
    if (d.require_login && !d.authenticated) {
      $('loginOverlay')?.classList.add('open');
      setTimeout(() => $('loginPassword')?.focus(), 60);
      return false;
    }
    $('loginOverlay')?.classList.remove('open');
    return true;
  } catch (_) {
    return true;
  }
}

async function init() {
  if (isMobileViewport()) setSidebarOpen(false);
  const authed = await checkAuthStatus();
  if (!authed) return;
  const res = await fetch('/api/config');
  if (res.status === 401) {
    $('loginOverlay')?.classList.add('open');
    return;
  }
  state.cfg = await res.json();
  if (state.cfg.node_link) {
    state.nodeLink = state.cfg.node_link;
    renderNodeLinkStatus();
  }
  for (const p of (state.cfg.rigor_profiles || [])) state.rigorProfiles[p.level] = p;
  state.rigorLevel = state.cfg.research_rigor || 3;
  state.depth = state.cfg.research_depth || 'standard';
  $('providerSelect').value = state.cfg.search_provider || 'duckduckgo';
  for (const b of $('depthSeg').querySelectorAll('button')) b.classList.toggle('active', b.dataset.depth === state.depth);
  const up = state.cfg.upstream_url || state.cfg.api_root || '';
  const hl = state.cfg.homelab || {};
  const hlBadge = hl.enabled
    ? `<div class="sb-server-line"><span class="tag-soft ok">Homelab</span><code>${escHtml(hl.address || hl.bind_host || '')}</code></div>`
    : '';
  $('sidebarFooter').innerHTML = `
    <div class="sb-server-line">
      <span class="status-dot ${state.cfg.server_reachable ? 'loaded' : 'err'}"></span>
      <span>llama-server</span>
      <code>${escHtml(up.replace(/^https?:\/\//, ''))}</code>
    </div>
    ${hlBadge}
    ${up ? `<a href="${safeUrl(up)}" target="_blank" rel="noopener noreferrer"><span>WebUI nativa de llama-server</span>${ICONS.ext}</a>` : ''}`;
  updateRigorUI();
  renderModelsUI();
  Promise.all([
    loadProjects(),
    loadConversations(),
    loadHistory(),
    loadSchedules(),
    loadNotifications(),
    loadCustomCommands(),
    loadMcps(),
    loadNodes(),
    loadMemory(),
    loadUsers(),
  ]).then(() => syncCentralNavCounts()).catch(() => {});
  connectNotificationStream();
  bindHeroQuickPrompts();
  startHeroTypewriter();
}

async function loadNodes() {
  try {
    const r = await fetch('/api/nodes');
    if (!r.ok) return;
    const d = await r.json();
    state.nodes = d.nodes || [];
    state.nodeHierarchy = d.node_hierarchy || [];
    state.centralNodesOverview = d.central_nodes_overview || [];
    state.nodeSyncState = d.sync_state || null;
    state.nodeSharing = d.node_sharing || null;
    state.nodeLink = d.node_link || null;
    state.bridgeStatus = d.bridge_status || null;
    state.centralStatus = d.central_status || null;
    state.localDataCounts = d.local_data_counts || null;
    const online = state.nodes.filter(n => n.enabled && n.last_status === 'online').length;
    if ($('nodesCount')) $('nodesCount').textContent = String(online || state.nodes.length);
    if ($('acctQuickNodesCount')) $('acctQuickNodesCount').textContent = `${state.nodes.length} nodos`;
    renderNodeLinkStatus();
    renderCentralConnectInfo();
    renderNodeParentSelect();
    renderNodeHierarchy();
    renderNodeSharingPolicy();
    renderNodes();
    loadSshSessions();
  } catch (_) {}
}

async function loadSshSessions() {
  const card = $('sshSessionsCard');
  const list = $('sshSessionsList');
  const badge = $('sshSessionsCountBadge');
  if (!card || !list) return;
  try {
    const r = await fetch('/api/ssh');
    if (r.status === 403 || r.status === 401) {
      card.style.display = 'none';
      return;
    }
    if (!r.ok) return;
    card.style.display = '';
    const d = await r.json();
    const conns = d.connections || [];
    if (badge) badge.textContent = String(conns.length);
    list.innerHTML = '';
    if (!conns.length) {
      list.innerHTML = '<div style="font-size:12px;color:var(--muted);">No hay túneles ni conexiones SSH salientes activas en este equipo.</div>';
      return;
    }
    for (const c of conns) {
      const row = document.createElement('div');
      row.className = 'user-row';
      const fwdTxt = (c.forwards || []).length ? ` · ${c.forwards.join(', ')}` : '';
      const kindLabel = c.kind === 'bridge' ? 'Puente -R' : (c.kind === 'tunnel' ? 'Túnel' : 'Cliente');
      row.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="tag-soft ${c.is_tunnel ? 'ok' : ''}">${escHtml(kindLabel)}</span>
            <strong style="font-size:12.5px;">${escHtml(c.target || '-')}</strong>
            <span style="font-size:11px;color:var(--muted);">PID ${escHtml(String(c.pid))} · ${escHtml(c.elapsed || '-')}</span>
          </div>
          ${fwdTxt ? `<div style="font-size:11px;color:var(--text-soft);font-family:var(--font-mono);margin-top:3px;">${escHtml(fwdTxt.slice(3))}</div>` : ''}
        </div>
        ${c.is_current_session
          ? '<span class="tag-soft">Sesión actual</span>'
          : '<button type="button" class="btn btn-sm btn-danger ssh-close-btn">Cerrar</button>'}`;
      const closeBtn = row.querySelector('.ssh-close-btn');
      if (closeBtn) {
        closeBtn.onclick = async () => {
          if (!(await uiConfirm(`¿Cerrar la conexión SSH PID ${c.pid} (${c.target})?`, { title: 'Cerrar túnel SSH', confirmLabel: 'Cerrar', danger: true }))) return;
          const delR = await fetch(`/api/ssh/${encodeURIComponent(c.pid)}`, { method: 'DELETE' });
          const delD = await delR.json();
          if (!delR.ok || !delD.ok) {
            return showToast(delD.error || 'No se pudo cerrar el túnel SSH', 'err');
          }
          showToast(`Conexión SSH PID ${c.pid} cerrada`, 'ok');
          await loadSshSessions();
        };
      }
      list.appendChild(row);
    }
  } catch (_) {}
}
if ($('refreshSshSessionsBtn')) {
  $('refreshSshSessionsBtn').onclick = () => { loadSshSessions(); showToast('Túneles SSH actualizados'); };
}

function renderNodeLinkStatus() {
  const link = state.nodeLink;
  const st = state.centralStatus || {};
  const counts = state.localDataCounts || {};
  const syncSt = state.nodeSyncState || {};
  const sbBadge = $('sidebarNodeBadge');
  const roleBadge = $('thisDeviceRoleBadge');
  const linkedBox = $('nodeLinkedStatusBox');
  const unlinkedBox = $('nodeUnlinkedBox');
  const summaryEl = $('nodeLinkedSummary');
  const syncLineEl = $('nodeSyncStatusLine');
  const dataEl = $('nodeLocalDataSummary');
  const openLink = $('openCentralServerLink');
  const autoBadge = $('nodeAutoSyncBadge');
  const autoText = $('nodeSyncOverviewText');

  if (link && link.enabled) {
    const isOnline = st.online === true;
    const lastSyncFmt = formatConvShortTime(link.last_sync_at || syncSt.last_sync_at);
    const syncOk = link.last_sync_status === 'synced';
    if (sbBadge) {
      const centralDisp = String(link.central_url || '').replace(/^https?:\/\//, '');
      sbBadge.style.display = 'block';
      sbBadge.style.borderColor = isOnline ? 'rgba(16,185,129,0.5)' : 'rgba(245,158,11,0.5)';
      sbBadge.style.background = isOnline ? 'rgba(16,185,129,0.12)' : 'rgba(245,158,11,0.12)';
      sbBadge.innerHTML = `<div style="font-weight:600;display:flex;align-items:center;gap:6px;"><span class="status-dot ${isOnline ? 'loaded' : 'warn'}"></span><span>NODO · @${escHtml(link.slug || link.node_name)}</span></div><div style="font-size:11px;color:var(--muted);margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${isOnline ? (lastSyncFmt ? `Sync ${lastSyncFmt}` : `Central: ${escHtml(centralDisp)}`) : `Sin conexión: ${escHtml(centralDisp || 'servidor central')}`}</div>`;
    }
    if (roleBadge) {
      roleBadge.className = `tag-soft ${isOnline ? 'ok' : 'warn'}`;
      roleBadge.textContent = isOnline
        ? `NODO @${link.slug || link.node_name} · Conectado`
        : `NODO @${link.slug || link.node_name} · Central sin conexión`;
    }
    if (autoBadge) {
      autoBadge.className = `tag-soft ${link.auto_sync ? (syncOk ? 'ok' : '') : 'warn'}`;
      autoBadge.textContent = link.auto_sync
        ? (lastSyncFmt ? `Auto-sync activa · ${lastSyncFmt}` : 'Auto-sync activa')
        : 'Auto-sync pausada';
    }
    if (autoText) {
      autoText.textContent = `Este nodo se anuncia y sincroniza automáticamente con ${link.central_url} (usuario: ${link.central_user || 'default'}).`;
    }
    if (linkedBox) linkedBox.style.display = 'block';
    if (unlinkedBox) unlinkedBox.style.display = 'none';
    if (openLink) openLink.href = safeUrl(link.central_url);
    if (summaryEl) {
      const regNote = st.registered_on_central === true
        ? ' · <span style="color:var(--ok,#10b981);">Registrado en el servidor central</span>'
        : (st.registered_on_central === false
          ? ' · <span style="color:var(--warn,#f59e0b);">Pendiente de registro en central</span>'
          : '');
      summaryEl.innerHTML = `Este equipo actúa como <strong>Nodo híbrido</strong> (<code>@${escHtml(link.slug || link.node_name)}</code>) conectado al servidor central <code>${escHtml(link.central_url)}</code> (usuario: <code>${escHtml(link.central_user || 'default')}</code>)${regNote}.`;
    }
    if (syncLineEl) {
      const hb = formatConvFullDate(link.last_heartbeat_at);
      const ls = formatConvFullDate(link.last_sync_at);
      const errTxt = link.last_sync_error ? ` · <span style="color:var(--warn);">${escHtml(link.last_sync_error)}</span>` : '';
      syncLineEl.innerHTML = `Sincronización automática: <strong>${link.auto_sync ? `ON (cada ${link.sync_interval_s || 30}s)` : 'OFF'}</strong>${ls ? ` · Última sync: ${escHtml(ls)}` : ''}${hb ? ` · Último latido: ${escHtml(hb)}` : ''}${errTxt}`;
    }
    const bridgeLineEl = $('nodeBridgeStatusLine');
    const reconnBtn = $('reconnectBridgeBtn');
    const bst = state.bridgeStatus || {};
    if (bridgeLineEl) {
      if (link.central_ssh) {
        bridgeLineEl.style.display = 'block';
        if (bst.active) {
          bridgeLineEl.innerHTML = `Túnel SSH persistente: <strong style="color:var(--ok,#10b981);">Activo</strong> (PID ${escHtml(String(bst.pid || '-'))} · <code>:${link.local_port || 8081} → central:${link.remote_port || 18081}</code> · auto-reconexión ${link.auto_bridge !== false ? 'ON' : 'OFF'})`;
        } else {
          const bErr = bst.error || link.last_bridge_error || '';
          bridgeLineEl.innerHTML = `Túnel SSH persistente: <strong style="color:var(--warn,#f59e0b);">Desconectado</strong> (<code>${escHtml(link.central_ssh)}</code> · auto-reconexión ${link.auto_bridge !== false ? 'ON' : 'OFF'})${bErr ? ` · <span style="color:var(--warn);">${escHtml(bErr)}</span>` : ''}`;
        }
      } else {
        bridgeLineEl.style.display = 'none';
      }
    }
    if (reconnBtn) {
      reconnBtn.style.display = link.central_ssh ? 'inline-flex' : 'none';
    }
    const errBox = $('nodeLinkErrorBox');
    if (errBox) {
      if (!isOnline && st.error) {
        const sug = String(st.suggested_url || '').trim();
        errBox.style.display = 'block';
        errBox.innerHTML = `<div><strong>Motivo de desconexión:</strong> ${escHtml(st.error)}</div>`
          + (sug
            ? `<div style="margin-top:6px;"><button type="button" class="btn btn-sm btn-primary" id="applySuggestedCentralUrlBtn">Cambiar a ${escHtml(sug)} y probar</button></div>`
            : '');
        const sugBtn = $('applySuggestedCentralUrlBtn');
        if (sugBtn && sug) {
          sugBtn.onclick = async () => {
            await saveNodeLinkFields(link.node_name, sug, link.central_ssh || '', link.central_user || 'default', link.auto_sync !== false);
          };
        }
      } else {
        errBox.style.display = 'none';
        errBox.innerHTML = '';
      }
    }
    if (dataEl) {
      const cConv = Number(counts.conversations_total || 0);
      const cProj = Number(counts.projects || 0);
      const cMem = Number(counts.memory_facts || 0);
      const cSch = Number(counts.scheduled_tasks || 0);
      const cMcp = Number(counts.mcp_servers || 0);
      const cCmd = Number(counts.slash_commands || 0);
      const totalLocal = cConv + cProj + cMem + cSch + cMcp + cCmd;
      dataEl.textContent = totalLocal > 0
        ? `Datos locales en este nodo listos para sincronizar/transferir: ${cConv} chats · ${cProj} proyectos · ${cMem} recuerdos · ${cSch} tareas · ${cCmd} comandos / · ${cMcp} MCPs.`
        : 'Este nodo no tiene datos locales pendientes de transferir.';
    }
  } else {
    const nodesArr = state.nodes || [];
    const onlineCnt = nodesArr.filter(n => n.enabled && n.last_status === 'online').length;
    const connCnt = nodesArr.filter(n => n.enabled && n.last_status === 'connected').length;
    if (sbBadge) sbBadge.style.display = 'none';
    if (roleBadge) {
      roleBadge.className = 'tag-soft ok';
      roleBadge.textContent = 'Servidor central';
    }
    if (autoBadge) {
      autoBadge.className = `tag-soft ${(onlineCnt + connCnt) > 0 ? 'ok' : ''}`;
      if (connCnt > 0) {
        autoBadge.textContent = `${onlineCnt} online · ${connCnt} conectado (sin túnel) · Sync activa`;
      } else {
        autoBadge.textContent = `${onlineCnt}/${nodesArr.length} nodos hijos online · Sync activa`;
      }
    }
    if (autoText) {
      autoText.textContent = 'Este equipo actúa como servidor central. Los nodos hijos vinculados se registran aquí automáticamente y sincronizan modelos y datos del usuario correspondiente en segundo plano.';
    }
    if (linkedBox) linkedBox.style.display = 'none';
    if (unlinkedBox) unlinkedBox.style.display = 'block';
    const editPanel = $('nodeEditLinkPanel');
    if (editPanel) editPanel.style.display = 'none';
  }
}

function copyText(text, okMsg) {
  const val = String(text || '');
  if (!val) return;
  const finish = () => showToast(okMsg || 'Copiado al portapapeles', 'ok');
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(val).then(finish).catch(() => {
      const ta = document.createElement('textarea');
      ta.value = val; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); } catch (_) {}
      ta.remove();
      finish();
    });
    return;
  }
  const ta = document.createElement('textarea');
  ta.value = val; ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.select();
  try { document.execCommand('copy'); } catch (_) {}
  ta.remove();
  finish();
}

function renderCentralConnectInfo() {
  const info = state.connectInfo;
  const detectBtn = $('detectConnectInfoBtn');
  const copyUrlBtn = $('copyCentralUrlBtn');
  const warnEl = $('centralLoopbackWarn');
  const urlsEl = $('centralDetectedUrls');
  const bridgeEl = $('centralBridgeCmdText');
  const regEl = $('centralRegisterCmdText');
  const defaultBridge = 'llmctl node bridge <usuario>@<servidor>';
  const defaultReg = 'llmctl node add <mi-nodo> http://127.0.0.1:18081';

  if (!info) {
    if (detectBtn) detectBtn.textContent = 'Detectar dirección real de este servidor';
    if (copyUrlBtn) copyUrlBtn.style.display = 'none';
    if (warnEl) { warnEl.style.display = 'none'; warnEl.innerHTML = ''; }
    if (urlsEl) { urlsEl.style.display = 'none'; urlsEl.innerHTML = ''; }
    if (bridgeEl) bridgeEl.textContent = defaultBridge;
    if (regEl) regEl.textContent = defaultReg;
    if ($('copyBridgeCmdBtn')) {
      $('copyBridgeCmdBtn').onclick = () => copyText(defaultBridge, 'Plantilla copiada');
    }
    if ($('copyRegisterCmdBtn')) {
      $('copyRegisterCmdBtn').onclick = () => copyText(defaultReg, 'Plantilla copiada');
    }
    return;
  }

  if (detectBtn) detectBtn.textContent = 'Ocultar dirección detectada';
  if (copyUrlBtn && info.recommended_url) {
    copyUrlBtn.style.display = 'inline-flex';
    copyUrlBtn.onclick = () => copyText(info.recommended_url, 'URL del servidor central copiada');
  }
  if (warnEl) {
    if (info.loopback_only) {
      warnEl.style.display = 'block';
      warnEl.innerHTML = `Este servidor escucha solo en <code>${escHtml(info.host)}:${escHtml(String(info.port))}</code>. Para que otros nodos puedan abrir su Web UI directamente, ejecuta en este servidor: <code>${escHtml(info.expose_command || 'llmctl config --host 0.0.0.0')}</code>`;
    } else {
      warnEl.style.display = 'none';
      warnEl.innerHTML = '';
    }
  }
  if (urlsEl) {
    const items = Array.isArray(info.urls) ? info.urls : [];
    if (items.length > 0) {
      urlsEl.style.display = 'block';
      urlsEl.innerHTML = '<strong>Detectado en tiempo real en este servidor (solo local):</strong> '
        + items.map(u => `<span class="tag-soft" style="margin:2px 4px 2px 0;">${escHtml(u.label)}: <code>${escHtml(u.url)}</code></span>`).join(' ');
    } else {
      urlsEl.style.display = 'block';
      urlsEl.innerHTML = '<span style="color:var(--muted);">No se detectó ninguna IP de red local ni de Tailscale en este equipo.</span>';
    }
  }
  if (bridgeEl && info.bridge_command) bridgeEl.textContent = info.bridge_command;
  if (regEl && info.register_command) regEl.textContent = info.register_command;
  if ($('copyBridgeCmdBtn') && info.bridge_command) {
    $('copyBridgeCmdBtn').onclick = () => copyText(info.bridge_command, 'Comando de puente copiado');
  }
  if ($('copyRegisterCmdBtn') && info.register_command) {
    $('copyRegisterCmdBtn').onclick = () => copyText(info.register_command, 'Comando de registro copiado');
  }
}

if ($('detectConnectInfoBtn')) {
  $('detectConnectInfoBtn').onclick = async () => {
    if (state.connectInfo) {
      state.connectInfo = null;
      renderCentralConnectInfo();
      return;
    }
    const btn = $('detectConnectInfoBtn');
    btn.disabled = true;
    btn.textContent = 'Detectando...';
    try {
      const r = await fetch('/api/nodes/connect-info');
      if (!r.ok) {
        showToast('No se pudo detectar la dirección de este servidor', 'err');
        return;
      }
      state.connectInfo = await r.json();
      renderCentralConnectInfo();
    } catch (_) {
      showToast('Error al detectar la dirección de este servidor', 'err');
    } finally {
      btn.disabled = false;
      if (!state.connectInfo) btn.textContent = 'Detectar dirección real de este servidor';
    }
  };
}

async function saveNodeLinkFields(node_name, central_url, central_ssh, central_user = 'default', auto_sync = true, btnEl = null, central_api_key = '', auto_bridge = true) {
  if (!node_name || !central_url) {
    showToast('Indica el alias de este nodo y la URL del servidor central', 'err');
    return false;
  }
  const prevTxt = btnEl ? btnEl.textContent : '';
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = 'Guardando...'; }
  try {
    const payload = { node_name, central_url, central_ssh, central_user: central_user || 'default', auto_sync: Boolean(auto_sync), auto_bridge: Boolean(auto_bridge) };
    if (central_api_key) payload.central_api_key = central_api_key;
    const r = await fetch('/api/node-link', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok) {
      showToast(d.error || 'No se pudo guardar el vínculo del nodo', 'err');
      return false;
    }
    const editPanel = $('nodeEditLinkPanel');
    if (editPanel) editPanel.style.display = 'none';
    await loadNodes();
    const autoReg = d.registration && d.registration.ok;
    showToast(
      d.central_status?.online
        ? `Vinculado como nodo @${d.node_link.slug}${autoReg ? ' y registrado automáticamente en el central' : ' (conectado al central)'}`
        : `Vínculo actualizado como nodo @${d.node_link.slug} (revisa el aviso de conexión)`,
      d.central_status?.online ? 'ok' : 'warn'
    );
    return true;
  } catch (_) {
    showToast('Error al vincular con el servidor central', 'err');
    return false;
  } finally {
    if (btnEl) { btnEl.disabled = false; btnEl.textContent = prevTxt; }
  }
}

if ($('syncNodesNowBtn')) {
  $('syncNodesNowBtn').onclick = async () => {
    const btn = $('syncNodesNowBtn');
    btn.disabled = true;
    const prev = btn.textContent;
    btn.textContent = 'Sincronizando...';
    try {
      const r = await fetch('/api/nodes/sync', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const d = await r.json();
      if (!r.ok || d.ok === false) {
        showToast(d.error || 'No se pudo completar la sincronización', 'err');
      } else if (d.mode === 'central') {
        showToast(`Comprobación y sincronización completada (${d.checked || 0} nodos hijos)`, 'ok');
      } else {
        showToast(`Sincronizado con el servidor central${d.pushed ? ' · enviados' : ''}${d.pulled ? ' · recibidos' : ''}`, 'ok');
      }
      await Promise.all([loadNodes(), refreshConfigOnly(), loadConversations(), loadProjects()]);
    } catch (_) {
      showToast('Error de red al sincronizar', 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = prev;
    }
  };
}
if ($('sidebarNodeBadge')) {
  $('sidebarNodeBadge').onclick = () => switchView('nodes');
}
if ($('reconnectBridgeBtn')) {
  $('reconnectBridgeBtn').onclick = async () => {
    const btn = $('reconnectBridgeBtn');
    const prev = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Reconectando túnel...';
    try {
      const r = await fetch('/api/node-link/bridge', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || !d.ok) {
        showToast((d.bridge && d.bridge.error) || d.error || 'No se pudo abrir el túnel SSH', 'err');
      } else {
        showToast(`Túnel SSH activo (puerto remoto ${d.bridge?.remote_port || ''})`, 'ok');
      }
      await loadNodes();
    } catch (_) {
      showToast('Error al reconectar túnel SSH', 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = prev;
    }
  };
}
if ($('saveNodeLinkBtn')) {
  $('saveNodeLinkBtn').onclick = async () => {
    const node_name = ($('nodeLinkNameInput')?.value || '').trim();
    const central_url = ($('nodeLinkCentralUrlInput')?.value || '').trim();
    const central_ssh = ($('nodeLinkCentralSshInput')?.value || '').trim();
    const central_user = ($('nodeLinkCentralUserInput')?.value || 'default').trim() || 'default';
    const central_api_key = ($('nodeLinkCentralKeyInput')?.value || '').trim();
    const auto_sync = $('nodeLinkAutoSyncChk') ? Boolean($('nodeLinkAutoSyncChk').checked) : true;
    const auto_bridge = $('nodeLinkAutoBridgeChk') ? Boolean($('nodeLinkAutoBridgeChk').checked) : true;
    await saveNodeLinkFields(node_name, central_url, central_ssh, central_user, auto_sync, $('saveNodeLinkBtn'), central_api_key, auto_bridge);
  };
}
if ($('editNodeLinkBtn')) {
  $('editNodeLinkBtn').onclick = () => {
    const panel = $('nodeEditLinkPanel');
    const link = state.nodeLink;
    if (!panel || !link) return;
    const willShow = panel.style.display === 'none';
    if (willShow) {
      if ($('nodeEditNameInput')) $('nodeEditNameInput').value = link.node_name || '';
      if ($('nodeEditCentralUrlInput')) $('nodeEditCentralUrlInput').value = link.central_url || '';
      if ($('nodeEditCentralUserInput')) $('nodeEditCentralUserInput').value = link.central_user || 'default';
      if ($('nodeEditCentralSshInput')) $('nodeEditCentralSshInput').value = link.central_ssh || '';
      if ($('nodeEditCentralKeyInput')) {
        $('nodeEditCentralKeyInput').value = '';
        $('nodeEditCentralKeyInput').placeholder = link.has_central_api_key ? 'Clave guardada (vacío conserva)' : 'Vacío si no exige autenticación';
      }
      if ($('nodeEditAutoSyncChk')) $('nodeEditAutoSyncChk').checked = link.auto_sync !== false;
      if ($('nodeEditAutoBridgeChk')) $('nodeEditAutoBridgeChk').checked = link.auto_bridge !== false;
    }
    panel.style.display = willShow ? 'block' : 'none';
  };
}
if ($('cancelEditNodeLinkBtn')) {
  $('cancelEditNodeLinkBtn').onclick = () => {
    const panel = $('nodeEditLinkPanel');
    if (panel) panel.style.display = 'none';
  };
}
if ($('saveEditNodeLinkBtn')) {
  $('saveEditNodeLinkBtn').onclick = async () => {
    const node_name = ($('nodeEditNameInput')?.value || '').trim();
    const central_url = ($('nodeEditCentralUrlInput')?.value || '').trim();
    const central_user = ($('nodeEditCentralUserInput')?.value || 'default').trim() || 'default';
    const central_ssh = ($('nodeEditCentralSshInput')?.value || '').trim();
    const central_api_key = ($('nodeEditCentralKeyInput')?.value || '').trim();
    const auto_sync = $('nodeEditAutoSyncChk') ? Boolean($('nodeEditAutoSyncChk').checked) : true;
    const auto_bridge = $('nodeEditAutoBridgeChk') ? Boolean($('nodeEditAutoBridgeChk').checked) : true;
    await saveNodeLinkFields(node_name, central_url, central_ssh, central_user, auto_sync, $('saveEditNodeLinkBtn'), central_api_key, auto_bridge);
  };
}
if ($('unlinkNodeBtn')) {
  $('unlinkNodeBtn').onclick = async () => {
    if (!(await uiConfirm('¿Desvincular este equipo del servidor central? Volverá a mostrarse como equipo independiente.', { title: 'Desvincular nodo', confirmLabel: 'Desvincular', danger: true }))) return;
    await fetch('/api/node-link', { method: 'DELETE' });
    await loadNodes();
    showToast('Equipo desvinculado del servidor central');
  };
}
if ($('transferNodeDataBtn')) {
  $('transferNodeDataBtn').onclick = () => {
    const panel = $('nodeTransferPanel');
    if (panel) panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
  };
}
if ($('cancelTransferNodeDataBtn')) {
  $('cancelTransferNodeDataBtn').onclick = () => {
    const panel = $('nodeTransferPanel');
    if (panel) panel.style.display = 'none';
  };
}
if ($('confirmTransferNodeDataBtn')) {
  $('confirmTransferNodeDataBtn').onclick = async () => {
    const purge_local = Boolean($('nodeTransferPurgeChk')?.checked);
    const central_password = ($('nodeTransferPassword')?.value || '').trim();
    const targetUser = (state.nodeLink?.central_user || 'default').trim() || 'default';
    const targetCentral = (state.nodeLink?.central_url || 'el servidor central').trim();
    const msg = purge_local
      ? `Se transferirán todas las BBDD y JSON locales al servidor central (${targetCentral}, usuario destino: «${targetUser}») y después se limpiará la copia local en este nodo. ¿Continuar?`
      : `Se empaquetarán y transferirán todas las BBDD y JSON locales de este nodo al servidor central (${targetCentral}, usuario destino: «${targetUser}»), conservando copia local. ¿Continuar?`;
    if (!(await uiConfirm(msg, { title: 'Transferir datos al servidor central', confirmLabel: 'Transferir' }))) return;
    const btn = $('confirmTransferNodeDataBtn');
    const out = $('nodeTransferResult');
    btn.disabled = true; btn.textContent = 'Transfiriendo...';
    if (out) { out.style.display = 'block'; out.textContent = 'Empaquetando y enviando datos al servidor central...'; }
    try {
      const r = await fetch('/api/node-link/transfer-data', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ central_password, purge_local, include_secrets: true }),
      });
      const d = await r.json();
      if (!r.ok) {
        if (out) out.textContent = `⚠️ ${d.error || 'Error en la transferencia'}`;
        showToast(d.error || 'Error transfiriendo datos al central', 'err');
      } else {
        const imp = d.imported || {};
        const summary = `✅ Transferido a ${d.central_url}: ${imp.conversations || 0} chats, ${imp.projects || 0} proyectos, ${imp.memory_facts || 0} recuerdos, ${imp.schedules || 0} tareas, ${imp.slash_commands || 0} comandos /, ${imp.mcp_servers || 0} MCPs${d.purged_local ? ' (copia local limpiada)' : ''}.`;
        if (out) out.textContent = summary;
        if ($('nodeTransferPassword')) $('nodeTransferPassword').value = '';
        await loadNodes();
        showToast('Datos transferidos al servidor central', 'ok');
      }
    } catch (_) {
      if (out) out.textContent = '⚠️ Error de conexión al transferir los datos.';
      showToast('Error de conexión durante la transferencia', 'err');
    } finally {
      btn.disabled = false; btn.textContent = 'Confirmar transferencia al central';
    }
  };
}

function renderNodeParentSelect() {
  const sel = $('nodeParentSelect');
  if (!sel) return;
  const cur = sel.value || '';
  sel.innerHTML = '<option value="">Servidor central (raíz)</option>';
  for (const n of state.nodes) {
    const opt = document.createElement('option');
    opt.value = n.id;
    opt.textContent = `${n.name} (@${n.slug})`;
    sel.appendChild(opt);
  }
  if (cur && state.nodes.some(n => n.id === cur)) sel.value = cur;
}

function renderNodeHierarchy() {
  const box = $('nodeHierarchyBox');
  if (!box) return;
  const tree = state.nodeHierarchy || [];
  if (!tree.length) {
    box.innerHTML = '';
    return;
  }
  const lines = [];
  const walk = (items, depth) => {
    for (const item of items) {
      const indent = '&nbsp;'.repeat(depth * 4);
      const branch = depth === 0 ? '├─' : '└─';
      const st = item.last_status === 'online'
        ? 'ok'
        : (item.last_status === 'connected' ? 'warn' : (item.last_status === 'offline' ? 'warn' : ''));
      const stLabel = item.last_status === 'online'
        ? 'Online'
        : (item.last_status === 'connected'
          ? 'Conectado (sin túnel)'
          : (item.last_status === 'offline' ? 'Offline' : 'Sin probar'));
      lines.push(
        `<div class="node-tree-line">${indent}<span>${branch}</span><strong>${escHtml(item.name)}</strong><span class="tool-badge">@${escHtml(item.slug)}</span><span class="tag-soft ${st}">${stLabel}</span></div>`
      );
      if (item.children && item.children.length) walk(item.children, depth + 1);
    }
  };
  walk(tree, 0);
  box.innerHTML = `<div class="node-tree-card"><div class="node-tree-line"><strong>Servidor central</strong><span class="tag-soft ok">Raíz</span></div>${lines.join('')}</div>`;
}

function renderNodeSharingPolicy() {
  const pol = state.nodeSharing || { mode: 'none', shared_scopes: ['memory', 'projects', 'skills'], shared_root: '', target_node_ids: [], spaces: [] };
  const modeSel = $('nodeSharingModeSelect');
  const rootInp = $('nodeSharingRootInput');
  const badge = $('nodeSharingModeBadge');
  const targetsField = $('nodeSharingTargetsField');
  const targetsBox = $('nodeSharingTargetsBox');
  const spaceNodesBox = $('sharedSpaceNodesBox');
  const spacesList = $('sharedSpacesList');

  const modeLabels = {
    none: 'Sin compartir',
    all: 'Compartido en todos tus nodos',
    selected: `Compartido (${(pol.target_node_ids || []).length} nodos)`,
  };
  if (badge) {
    badge.textContent = modeLabels[pol.mode] || 'Sin compartir';
    badge.className = `tag-soft ${pol.mode === 'none' ? '' : 'ok'}`;
  }
  if (modeSel) modeSel.value = pol.mode || 'none';
  if (rootInp) rootInp.value = pol.shared_root || '';
  if ($('nodeSharingScopesBox')) {
    const activeScopes = new Set(pol.shared_scopes || []);
    for (const chk of $('nodeSharingScopesBox').querySelectorAll('input[type="checkbox"]')) {
      chk.checked = activeScopes.has(chk.value);
    }
  }
  if (targetsField) targetsField.style.display = (pol.mode === 'selected') ? 'flex' : 'none';

  const renderNodeCheckboxes = (container, selectedIds) => {
    if (!container) return;
    if (!state.nodes.length) {
      container.innerHTML = '<span style="font-size:12px;color:var(--muted);">Registra al menos un nodo para seleccionarlo aquí.</span>';
      return;
    }
    const selSet = new Set(selectedIds || []);
    container.innerHTML = state.nodes.map(n => (
      `<label class="chk-label"><input type="checkbox" value="${escHtml(n.id)}" ${selSet.has(n.id) ? 'checked' : ''} /><span>${escHtml(n.name)} (@${escHtml(n.slug)})</span></label>`
    )).join('');
  };
  renderNodeCheckboxes(targetsBox, pol.target_node_ids || []);
  renderNodeCheckboxes(spaceNodesBox, []);

  if (spacesList) {
    const spaces = pol.spaces || [];
    if (!spaces.length) {
      spacesList.innerHTML = '<div style="font-size:12px;color:var(--muted);">No has creado espacios compartidos personalizados todavía.</div>';
    } else {
      const nodeMap = new Map(state.nodes.map(n => [n.id, `${n.name} (@${n.slug})`]));
      spacesList.innerHTML = '';
      for (const sp of spaces) {
        const div = document.createElement('div');
        div.className = 'user-row';
        const sharedWith = (sp.node_ids && sp.node_ids.length)
          ? sp.node_ids.map(id => nodeMap.get(id) || id).join(', ')
          : 'Todos tus nodos';
        div.innerHTML = `
          <div>
            <div style="font-weight:600;font-size:13px;">${escHtml(sp.name)}</div>
            <div style="font-size:11.5px;color:var(--muted);margin-top:2px;">Ubicación: <code>${escHtml(sp.location)}</code> · Nodos: ${escHtml(sharedWith)}${sp.description ? ` · ${escHtml(sp.description)}` : ''}</div>
          </div>
          <button type="button" class="btn btn-sm btn-danger sp-del-btn" title="Eliminar espacio">${ICONS.trash}</button>`;
        div.querySelector('.sp-del-btn').onclick = async () => {
          await fetch(`/api/users/shared-spaces/${encodeURIComponent(sp.id)}`, { method: 'DELETE' });
          showToast('Espacio compartido eliminado');
          await loadNodes();
        };
        spacesList.appendChild(div);
      }
    }
  }
}

function renderNodes() {
  const box = $('nodesList');
  if (!box) return;
  box.innerHTML = '';
  const overviewBox = $('centralNodesOverviewBox');
  const activeUid = (state.activeUser && state.activeUser.id) || 'default';
  const otherUserNodes = (state.centralNodesOverview || []).filter(n => n.owner_user_id && n.owner_user_id !== activeUid);
  if (overviewBox) {
    if (otherUserNodes.length) {
      overviewBox.style.display = 'block';
      overviewBox.innerHTML = `<div style="font-size:12px;font-weight:600;color:var(--text-soft);margin-bottom:8px;">Otros nodos hijos registrados en este servidor central (${otherUserNodes.length} de otros usuarios — solo estado, datos privados aislados)</div>`
        + otherUserNodes.map(on => {
          const stCls = on.last_status === 'online' ? 'ok' : (on.last_status === 'offline' ? 'warn' : '');
          const seen = formatConvShortTime(on.last_seen_at);
          return `<div class="node-tree-line" style="padding:4px 0;"><strong>${escHtml(on.name)}</strong><span class="tool-badge">@${escHtml(on.slug)}</span><span class="tag-soft">Usuario: ${escHtml(on.owner_display_name || on.owner_user_id)}</span><span class="tag-soft ${stCls}">${on.last_status === 'online' ? `Online · ${on.model_count || 0} modelos` : 'Offline'}</span>${seen ? `<span style="font-size:11px;color:var(--muted);">Visto ${escHtml(seen)}</span>` : ''}</div>`;
        }).join('');
    } else {
      overviewBox.style.display = 'none';
      overviewBox.innerHTML = '';
    }
  }
  const overviewCard = $('nodeSyncOverviewCard');
  if (overviewCard) {
    const isLinkedNode = Boolean(state.nodeLink && state.nodeLink.enabled);
    const hasAnyNodes = Boolean((state.nodes && state.nodes.length) || otherUserNodes.length);
    overviewCard.style.display = (isLinkedNode && !hasAnyNodes) ? 'none' : '';
  }
  if (!state.nodes.length) {
    box.innerHTML = '<div style="text-align:center;color:var(--muted);font-size:12.5px;padding:10px 8px;">Aún no hay nodos hijos conectados en este usuario. Vincula un equipo secundario con <code>llmctl node link</code> o añádelo abajo en «Conectar o registrar un nodo hijo».</div>';
    return;
  }
  const byId = new Map(state.nodes.map(x => [x.id, x]));
  for (const n of state.nodes) {
    const row = document.createElement('div');
    row.className = 'item-row';
    const isOnline = n.last_status === 'online';
    const isConnected = n.last_status === 'connected';
    const dotCls = isOnline ? 'loaded' : (isConnected ? 'warn' : (n.last_status === 'offline' ? 'err' : ''));
    const statusBadge = isOnline
      ? `<span class="tag-soft ok">Online · ${n.model_count || 0} modelos</span>`
      : (isConnected
        ? `<span class="tag-soft warn">Conectado (sin túnel de inferencia) · ${n.model_count || 0} modelos</span>`
        : (n.last_status === 'offline' ? '<span class="tag-soft warn">Offline</span>' : '<span class="tag-soft">Sin probar</span>'));
    const parentNode = n.parent_node_id ? byId.get(n.parent_node_id) : null;
    const parentBadge = parentNode
      ? `<span class="tag-soft" title="Sub-nodo conectado a través de otro nodo">Sub-nodo de @${escHtml(parentNode.slug)}</span>`
      : '<span class="tag-soft">Hijo del central</span>';
    const autoBadge = n.auto_registered ? '<span class="tag-soft ok">Auto-registrado</span>' : '';
    const seenLabel = formatConvShortTime(n.last_seen_at);
    const syncLabel = formatConvShortTime(n.last_sync_at);
    const metaParts = [
      escHtml(n.api_url),
      n.ssh_target ? `SSH: ${escHtml(n.ssh_target)}` : '',
      n.node_version ? `v${escHtml(n.node_version)}` : '',
      seenLabel ? `Visto: ${escHtml(seenLabel)}` : '',
      syncLabel ? `Sync: ${escHtml(syncLabel)}` : '',
    ].filter(Boolean).join(' · ');
    const modelsHtml = (n.models && n.models.length)
      ? `<div class="tool-list">${n.models.map(m => `<span class="tool-badge">${escHtml(m)}@${escHtml(n.slug)}</span>`).join('')}</div>`
      : '';
    const parentOptionsHtml = ['<option value="">Servidor central (raíz)</option>']
      .concat(
        state.nodes
          .filter(other => other.id !== n.id)
          .map(other => `<option value="${escHtml(other.id)}" ${other.id === (n.parent_node_id || '') ? 'selected' : ''}>${escHtml(other.name)} (@${escHtml(other.slug)})</option>`)
      ).join('');
    row.innerHTML = `
      <div class="item-row-head">
        <div class="item-row-title">
          <span class="status-dot ${dotCls}"></span>
          <strong>${escHtml(n.name)}</strong>
          <span class="tool-badge">@${escHtml(n.slug)}</span>
          ${parentBadge}
          ${autoBadge}
          ${statusBadge}
        </div>
        <div class="item-row-actions">
          <label class="switch" title="Activar/desactivar nodo">
            <input type="checkbox" ${n.enabled ? 'checked' : ''} class="node-toggle" />
            <span class="slider"></span>
          </label>
          <button type="button" class="btn btn-sm node-edit-btn">${ICONS.edit}<span>Editar</span></button>
          <button type="button" class="btn btn-sm node-test-btn">Probar</button>
          <button type="button" class="btn btn-sm btn-danger node-del-btn" title="Eliminar">${ICONS.trash}</button>
        </div>
      </div>
      <div class="item-row-sub">${metaParts}</div>
      ${n.last_error ? formatErrorBoxHtml(n.last_error) : ''}
      ${modelsHtml}
      <div class="mcp-edit-panel node-edit-panel" style="display:none;margin-top:10px;">
        <div class="form-grid" style="margin-top:0;">
          <div class="field"><label>Alias / nombre del nodo</label><input class="clean-input node-ed-name" value="${escHtml(n.name)}" /></div>
          <div class="field"><label>URL de su API (llama-server)</label><input class="clean-input node-ed-url" value="${escHtml(n.api_url)}" /></div>
          <div class="field"><label>Nodo padre (jerarquía)</label><select class="clean-select node-ed-parent">${parentOptionsHtml}</select></div>
          <div class="field"><label>API Key (opcional · vacío conserva actual)</label><input class="clean-input node-ed-key" type="password" placeholder="${n.has_api_key ? 'Clave guardada (vacío conserva)' : 'Sin clave (opcional)'}" /></div>
          <div class="field"><label>SSH (opcional)</label><input class="clean-input node-ed-ssh" value="${escHtml(n.ssh_target || '')}" placeholder="ej: <usuario>@<nodo>" /></div>
        </div>
        <label class="chk-label" style="margin-top:6px;"><input type="checkbox" class="node-ed-subnodes" ${n.can_host_subnodes !== false ? 'checked' : ''} /><span>Permitir alojar sub-nodos bajo este nodo</span></label>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px;">
          <button type="button" class="btn btn-sm node-ed-cancel">Cancelar</button>
          <button type="button" class="btn btn-sm btn-primary node-ed-save">Guardar cambios</button>
        </div>
      </div>`;

    const edPanel = row.querySelector('.node-edit-panel');
    row.querySelector('.node-edit-btn').onclick = () => {
      const open = edPanel.style.display === 'none';
      edPanel.style.display = open ? 'flex' : 'none';
    };
    row.querySelector('.node-ed-cancel').onclick = () => { edPanel.style.display = 'none'; };
    row.querySelector('.node-ed-save').onclick = async () => {
      const saveB = row.querySelector('.node-ed-save');
      saveB.disabled = true;
      saveB.innerHTML = `${ICONS.loader}<span>Guardando...</span>`;
      const payload = {
        name: row.querySelector('.node-ed-name').value.trim(),
        api_url: row.querySelector('.node-ed-url').value.trim(),
        parent_node_id: row.querySelector('.node-ed-parent')?.value || '',
        can_host_subnodes: Boolean(row.querySelector('.node-ed-subnodes')?.checked),
        ssh_target: row.querySelector('.node-ed-ssh').value.trim(),
        auto_test: true,
      };
      const newKey = row.querySelector('.node-ed-key').value.trim();
      if (newKey) payload.api_key = newKey;
      const r = await fetch(`/api/nodes/${encodeURIComponent(n.id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      saveB.disabled = false;
      saveB.textContent = 'Guardar cambios';
      if (!r.ok) return showToast(d.error || 'Error actualizando nodo', 'err');
      showToast(`Nodo «${d.node.name}» (@${d.node.slug}) actualizado`, 'ok');
      await loadNodes();
      await refreshConfigOnly();
    };

    row.querySelector('.node-toggle').onchange = async (e) => {
      await fetch(`/api/nodes/${n.id}/toggle`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: e.target.checked }),
      });
      await loadNodes();
      await refreshConfigOnly();
    };
    const testBtn = row.querySelector('.node-test-btn');
    testBtn.onclick = async () => {
      testBtn.disabled = true; testBtn.innerHTML = `${ICONS.loader}<span>Probando...</span>`;
      const r = await fetch(`/api/nodes/${n.id}/test`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const d = await r.json();
      testBtn.disabled = false; testBtn.textContent = 'Probar';
      if (r.ok && d.node) {
        const ok = d.node.last_status === 'online';
        showToast(ok ? `Nodo ${d.node.name} online (${d.node.model_count} modelos)` : `Nodo ${d.node.name} sin respuesta`, ok ? 'ok' : 'err');
        await loadNodes();
        await refreshConfigOnly();
      }
    };
    row.querySelector('.node-del-btn').onclick = async () => {
      if (!await uiConfirm(`¿Eliminar el nodo híbrido «${n.name}»?`, { title: 'Eliminar nodo', confirmLabel: 'Eliminar', danger: true })) return;
      await fetch(`/api/nodes/${n.id}`, { method: 'DELETE' });
      showToast('Nodo eliminado');
      await loadNodes();
      await refreshConfigOnly();
    };
    box.appendChild(row);
  }
}

// Event bindings — wire every sidebar nav button via data-view (including Modelos & Diagnóstico)
for (const navBtn of document.querySelectorAll('.nav-btn[data-view]')) {
  navBtn.onclick = () => {
    const view = navBtn.dataset.view;
    if (view === 'chat') resetToEmptyState({ keepProject: false });
    else if (view === 'project') {
      state.activeProjectId = '';
      if ($('projCreateCard')) $('projCreateCard').style.display = 'none';
      if ($('projDetailArea')) $('projDetailArea').style.display = 'none';
      switchView('project');
    } else if (view) switchView(view);
  };
}
if ($('mcpCatalogSearch')) {
  $('mcpCatalogSearch').addEventListener('input', () => renderMcpCatalog());
}
if ($('modelsMaxSelect')) {
  $('modelsMaxSelect').onchange = async (e) => {
    const val = Number(e.target.value || 1);
    const r = await fetch('/api/models/parallel-limit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ models_max: val }),
    });
    const d = await r.json();
    if (!r.ok) {
      showToast(d.error || 'No se pudo actualizar models_max', 'err');
      return loadManagedModels();
    }
    state.modelsMax = Number(d.models_max || val);
    if (d.parallel_recommendation) renderParallelAdvice(d.parallel_recommendation);
    showToast(`Modelos en paralelo actualizado a ${state.modelsMax}`, 'ok');
    renderManagedModels();
  };
}

$('refreshNodesBtn').onclick = async () => {
  await loadNodes();
  await refreshConfigOnly();
  showToast('Nodos comprobados');
};
$('saveNodeBtn').onclick = async () => {
  const name = $('nodeNameInput').value.trim();
  const api_url = $('nodeUrlInput').value.trim();
  const api_key = $('nodeKeyInput').value.trim();
  const ssh_target = ($('nodeSshInput')?.value || '').trim();
  const parent_node_id = ($('nodeParentSelect')?.value || '').trim();
  if (!name || !api_url) return showToast('Indica nombre y URL del nodo', 'err');
  const btn = $('saveNodeBtn');
  btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Probando...</span>`;
  const r = await fetch('/api/nodes', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, api_url, api_key, ssh_target, parent_node_id, auto_test: true }),
  });
  const d = await r.json();
  btn.disabled = false; btn.textContent = 'Añadir y probar';
  if (!r.ok) return showToast(d.error || 'Error guardando nodo', 'err');
  $('nodeNameInput').value = '';
  $('nodeUrlInput').value = '';
  $('nodeKeyInput').value = '';
  if ($('nodeSshInput')) $('nodeSshInput').value = '';
  if ($('nodeParentSelect')) $('nodeParentSelect').value = '';
  const ok = d.node && d.node.last_status === 'online';
  showToast(ok ? `Nodo ${d.node.name} conectado (${d.node.model_count} modelos)` : `Nodo ${d.node.name} guardado (offline ahora)`, ok ? 'ok' : 'err');
  await loadNodes();
  await refreshConfigOnly();
};

if ($('nodeSharingModeSelect')) {
  $('nodeSharingModeSelect').onchange = () => {
    const tf = $('nodeSharingTargetsField');
    if (tf) tf.style.display = $('nodeSharingModeSelect').value === 'selected' ? 'flex' : 'none';
  };
}
if ($('saveNodeSharingBtn')) {
  $('saveNodeSharingBtn').onclick = async () => {
    const mode = $('nodeSharingModeSelect')?.value || 'none';
    const shared_root = ($('nodeSharingRootInput')?.value || '').trim();
    const shared_scopes = [...($('nodeSharingScopesBox')?.querySelectorAll('input[type="checkbox"]:checked') || [])].map(i => i.value);
    const target_node_ids = [...($('nodeSharingTargetsBox')?.querySelectorAll('input[type="checkbox"]:checked') || [])].map(i => i.value);
    const btn = $('saveNodeSharingBtn');
    btn.disabled = true;
    const r = await fetch('/api/users/sharing', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, shared_scopes, shared_root, target_node_ids }),
    });
    const d = await r.json().catch(() => ({}));
    btn.disabled = false;
    if (!r.ok) return showToast(d.error || 'Error guardando política', 'err');
    state.nodeSharing = d.node_sharing || null;
    renderNodeSharingPolicy();
    showToast('Política de compartición entre nodos guardada', 'ok');
  };
}
if ($('createSharedSpaceBtn')) {
  $('createSharedSpaceBtn').onclick = async () => {
    const name = ($('sharedSpaceNameInput')?.value || '').trim();
    const location = ($('sharedSpaceLocationInput')?.value || '').trim();
    const description = ($('sharedSpaceDescInput')?.value || '').trim();
    const node_ids = [...($('sharedSpaceNodesBox')?.querySelectorAll('input[type="checkbox"]:checked') || [])].map(i => i.value);
    if (!name) return showToast('Indica un nombre para el espacio compartido', 'err');
    const r = await fetch('/api/users/shared-spaces', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, location, description, node_ids }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) return showToast(d.error || 'Error creando espacio compartido', 'err');
    if ($('sharedSpaceNameInput')) $('sharedSpaceNameInput').value = '';
    if ($('sharedSpaceLocationInput')) $('sharedSpaceLocationInput').value = '';
    if ($('sharedSpaceDescInput')) $('sharedSpaceDescInput').value = '';
    state.nodeSharing = d.node_sharing || state.nodeSharing;
    renderNodeSharingPolicy();
    showToast(`Espacio compartido «${name}» creado`, 'ok');
  };
}

async function loadUsers() {
  try {
    const r = await fetch('/api/users');
    if (!r.ok) return;
    const d = await r.json();
    state.users = d.users || [];
    state.activeUser = d.active_user || null;
    state.deviceRole = d.device_role || 'central';
    const uname = (state.activeUser && (state.activeUser.display_name || state.activeUser.username)) || 'Ajustes';
    if ($('sidebarUserLabel')) $('sidebarUserLabel').textContent = (state.deviceRole === 'node' || state.users.length > 1) ? `Ajustes · ${uname}` : 'Ajustes';
    if ($('hubActiveUserChip')) {
      $('hubActiveUserChip').textContent = state.deviceRole === 'node'
        ? `Nodo: ${uname}`
        : `Espacio activo: ${uname}`;
    }
    if ($('usersNavCount')) $('usersNavCount').textContent = String(state.users.length || 1);
    if ($('accountActiveBadge')) {
      $('accountActiveBadge').textContent = state.deviceRole === 'node'
        ? `Nodo secundario: ${uname}`
        : `Usuario activo: ${uname}`;
    }
    const nodeBanner = $('accountNodeRoleBanner');
    const nodeBannerTxt = $('accountNodeRoleText');
    const openCentralBtn = $('accountOpenCentralBtn');
    const isNodeDev = Boolean(state.deviceRole === 'node' && d.node_link);
    if (nodeBanner && nodeBannerTxt) {
      if (isNodeDev) {
        nodeBanner.style.display = 'block';
        nodeBannerTxt.innerHTML = `Este equipo está vinculado como <strong>nodo secundario</strong> (<code>@${escHtml(d.node_link.slug || d.node_link.node_name)}</code>) conectado al servidor central <code>${escHtml(d.node_link.central_url)}</code> (usuario central: <code>${escHtml(d.node_link.central_user || 'default')}</code>). Los usuarios principales se administran desde el servidor central.`;
        if (openCentralBtn && d.node_link.central_url) {
          openCentralBtn.href = safeUrl(d.node_link.central_url);
          openCentralBtn.style.display = 'inline-flex';
        }
      } else {
        nodeBanner.style.display = 'none';
        if (openCentralBtn) openCentralBtn.style.display = 'none';
      }
    }
    if ($('centralUsersCardTitle')) {
      $('centralUsersCardTitle').textContent = isNodeDev
        ? 'Datos locales sincronizados en este nodo'
        : 'Usuarios del servidor central (bóvedas privadas aisladas)';
    }
    if ($('centralUsersCardBadge')) {
      $('centralUsersCardBadge').textContent = isNodeDev
        ? 'Nodo secundario'
        : 'Aislamiento estricto por usuario';
    }
    if ($('centralIsolationExplainer')) {
      $('centralIsolationExplainer').style.display = isNodeDev ? 'none' : '';
    }
    if ($('createUserDisclosure')) {
      $('createUserDisclosure').style.display = isNodeDev ? 'none' : '';
    }
    if ($('acctQuickMemCount') && $('memoryCount')) $('acctQuickMemCount').textContent = `${$('memoryCount').textContent} recuerdos`;
    if ($('acctQuickModelsCount') && $('modelsNavCount')) $('acctQuickModelsCount').textContent = `${$('modelsNavCount').textContent} modelos`;
    if ($('acctQuickNodesCount')) $('acctQuickNodesCount').textContent = `${(state.nodes || []).length} nodos`;
    renderUsersView();
    applyDeviceRoleUI();
    populateScheduleUserSelect();
    renderCentralScopeRibbons();
    syncCentralNavCounts();
  } catch (_) {}
}

function renderUsersView() {
  const list = $('usersList');
  if (!list) return;
  list.innerHTML = '';
  const activeId = (state.activeUser && state.activeUser.id) || 'default';
  const sharingLabels = {
    none: 'Nodos privados (sin compartir)',
    all: 'Comparte con todos sus nodos',
    selected: 'Comparte con nodos seleccionados',
  };
  for (const u of state.users) {
    const isAct = u.id === activeId;
    const row = document.createElement('div');
    row.className = `user-row ${isAct ? 'is-active' : ''}`;
    const roleLabel = u.role === 'node' ? 'Nodo secundario' : (u.role === 'admin' ? 'Admin' : 'Miembro');
    const st = u.stats || {};
    const shareMode = (u.node_sharing && u.node_sharing.mode) || 'none';
    const initials = String(u.display_name || u.username || 'U').trim().slice(0, 2);
    const uNodes = Array.isArray(u.nodes) ? u.nodes : [];
    const nodesChipsHtml = uNodes.length
      ? `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:6px;">
          <span style="font-size:11px;color:var(--muted);">Nodos vinculados:</span>
          ${uNodes.map(n => {
            const stDot = n.status === 'online' ? 'loaded' : (n.status === 'connected' ? 'warn' : 'err');
            const stTxt = n.status === 'online' ? 'Online' : (n.status === 'connected' ? 'Conectado (sin túnel)' : 'Offline');
            return `<button type="button" class="user-stat-chip user-node-jump-btn" style="cursor:pointer;display:inline-flex;align-items:center;gap:5px;border:1px solid var(--border);background:var(--bg-surface);" title="${escHtml(n.api_url || '')}"><span class="status-dot ${stDot}"></span><span>@${escHtml(n.slug || n.name)}</span><span style="color:var(--muted);">${stTxt}</span></button>`;
          }).join('')}
        </div>`
      : '';
    const canRename = (state.deviceRole !== 'node') && (isAct || (state.activeUser && state.activeUser.role === 'admin'));
    row.innerHTML = `
      <div class="user-row-main" style="flex-direction:column;align-items:stretch;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:12px;min-width:0;flex:1;">
            <div class="user-avatar">${escHtml(initials)}</div>
            <div style="min-width:0;flex:1;">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong>${escHtml(u.display_name || u.username)}</strong>
                <span class="tool-badge">@${escHtml(u.username)}</span>
                <span class="tag-soft ${u.role === 'admin' || u.role === 'node' ? 'ok' : ''}">${roleLabel}</span>
                ${isAct ? '<span class="tag-soft ok">Activo ahora</span>' : ''}
              </div>
              <div class="user-stats-strip">
                <span class="user-stat-chip">${st.conversations ?? 0} chats</span>
                <span class="user-stat-chip">${st.projects ?? 0} proyectos</span>
                <span class="user-stat-chip">${st.memory_facts ?? 0} recuerdos</span>
                <span class="user-stat-chip">${st.nodes ?? 0} nodos${st.online_nodes ? ` (${st.online_nodes} online)` : (st.connected_nodes ? ` (${st.connected_nodes} conectados)` : '')}</span>
                <span class="user-stat-chip">${st.mcps ?? 0} MCPs</span>
              </div>
              ${nodesChipsHtml}
              <div style="font-size:11px;color:var(--muted);margin-top:5px;">
                Bóveda privada: <code>${escHtml(u.storage_scope || 'espacio aislado')}</code> · ${escHtml(sharingLabels[shareMode] || shareMode)}
              </div>
            </div>
          </div>
          <div style="display:flex;gap:6px;align-items:center;flex-shrink:0;">
            ${canRename ? '<button type="button" class="btn btn-sm user-rename-btn" title="Cambiar nombre del usuario">Renombrar</button>' : ''}
            ${!isAct ? '<button type="button" class="btn btn-sm btn-primary user-switch-btn">Cambiar a este usuario</button>' : ''}
            ${u.id !== 'default' ? `<button type="button" class="btn btn-sm btn-danger user-del-btn" title="Eliminar usuario">${ICONS.trash}</button>` : ''}
          </div>
        </div>
        ${canRename ? `
        <div class="user-rename-panel" style="display:none;margin-top:10px;padding-top:10px;border-top:1px solid var(--border);">
          <div class="form-grid" style="margin-top:0;grid-template-columns:1fr 1fr auto;align-items:end;">
            <div class="field">
              <label>Nombre visible</label>
              <input class="clean-input user-ren-display" value="${escHtml(u.display_name || u.username)}" placeholder="Nombre visible" />
            </div>
            <div class="field">
              <label>Alias (@usuario)</label>
              <input class="clean-input user-ren-username" value="${escHtml(u.username || u.id)}" placeholder="ej: ana" />
            </div>
            <div style="display:flex;gap:6px;">
              <button type="button" class="btn btn-sm btn-primary user-ren-save">Guardar</button>
              <button type="button" class="btn btn-sm user-ren-cancel">Cancelar</button>
            </div>
          </div>
        </div>` : ''}
      </div>`;
    row.querySelectorAll('.user-node-jump-btn').forEach(btn => {
      btn.onclick = () => switchView('nodes');
    });
    const renBtn = row.querySelector('.user-rename-btn');
    const renPanel = row.querySelector('.user-rename-panel');
    if (renBtn && renPanel) {
      renBtn.onclick = () => {
        const opening = renPanel.style.display === 'none';
        renPanel.style.display = opening ? 'block' : 'none';
        if (opening) renPanel.querySelector('.user-ren-display')?.focus();
      };
      row.querySelector('.user-ren-cancel').onclick = () => { renPanel.style.display = 'none'; };
      row.querySelector('.user-ren-save').onclick = async () => {
        const display_name = (renPanel.querySelector('.user-ren-display')?.value || '').trim();
        const username = (renPanel.querySelector('.user-ren-username')?.value || '').trim().replace(/^@+/, '');
        if (!display_name) return showToast('El nombre visible no puede estar vacío', 'err');
        const r = await fetch(`/api/users/${encodeURIComponent(u.id)}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ display_name, username }),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) return showToast(d.error || 'No se pudo renombrar el usuario', 'err');
        renPanel.style.display = 'none';
        showToast(`Usuario actualizado a «${d.user.display_name}» (@${d.user.username})`, 'ok');
        await loadUsers();
        renderMemoryView();
      };
    }
    const swBtn = row.querySelector('.user-switch-btn');
    if (swBtn) {
      swBtn.onclick = async () => {
        const r = await fetch('/api/users/switch', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ user_id: u.id }),
        });
        if (!r.ok) return showToast('No se pudo cambiar de usuario', 'err');
        showToast(`Espacio cambiado a ${u.display_name || u.username} (datos aislados)`, 'ok');
        cancelActiveGeneration();
        state.selectedModel = '';
        state.projectConvsCache = {};
        state.openProjectFolders = {};
        resetToEmptyState({ keepProject: false });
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
          refreshConfigOnly(),
        ]);
      };
    }
    const delBtn = row.querySelector('.user-del-btn');
    if (delBtn) {
      delBtn.onclick = async () => {
        if (!await uiConfirm(`¿Eliminar el usuario «${u.display_name || u.username}» y sus datos aislados?`, { title: 'Eliminar usuario', confirmLabel: 'Eliminar', danger: true })) return;
        const r = await fetch(`/api/users/${encodeURIComponent(u.id)}?purge_data=1`, { method: 'DELETE' });
        const ed = await r.json().catch(() => ({}));
        if (!r.ok) {
          return showToast(ed.error || 'No se pudo eliminar', 'err');
        }
        showToast('Usuario eliminado');
        if (ed.switched_to_default || (state.activeUser && state.activeUser.id === u.id)) {
          cancelActiveGeneration();
          state.selectedModel = '';
          state.projectConvsCache = {};
          state.openProjectFolders = {};
          resetToEmptyState({ keepProject: false });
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
            loadPrivacyAudit(),
          ]);
        } else {
          await loadUsers();
        }
      };
    }
    list.appendChild(row);
  }
}

for (const jc of document.querySelectorAll('.user-hub-quick-card[data-jump-view]')) {
  jc.onclick = () => {
    const v = jc.dataset.jumpView;
    if (v) switchView(v);
  };
}
if ($('createUserBtn')) {
  $('createUserBtn').onclick = async () => {
    const username = ($('newUserUsername')?.value || '').trim();
    const display_name = ($('newUserDisplayName')?.value || '').trim();
    const role = $('newUserRole')?.value || 'member';
    if (!username) return showToast('Indica un nombre de usuario', 'err');
    const r = await fetch('/api/users', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, display_name, role }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) return showToast(d.error || 'No se pudo crear el usuario', 'err');
    if ($('newUserUsername')) $('newUserUsername').value = '';
    if ($('newUserDisplayName')) $('newUserDisplayName').value = '';
    showToast(`Usuario «${d.user.display_name}» creado con espacio aislado`, 'ok');
    await loadUsers();
  };
}

$('exportDataBtn').onclick = async () => {
  const res = await fetch('/api/privacy/export');
  if (!res.ok) return showToast('Error exportando tus datos', 'err');
  const blob = await res.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'llmctl-mis-datos.zip';
  a.click();
  URL.revokeObjectURL(a.href);
  showToast('Copia de seguridad descargada (llmctl-mis-datos.zip)');
};
$('importDataBtn').onclick = () => $('importDataInput').click();
$('importDataInput').onchange = async (e) => {
  const file = e.target.files && e.target.files[0];
  e.target.value = '';
  if (!file) return;
  const b64 = await new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result || ''));
    fr.onerror = reject;
    fr.readAsDataURL(file);
  });
  const r = await fetch('/api/privacy/import', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content_b64: b64 }),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.error || 'Error importando copia', 'err');
  const imp = d.imported || {};
  showToast(`Importado: ${imp.projects || 0} proyectos, ${imp.conversations || 0} chats, ${imp.memory_facts || 0} recuerdos, ${imp.schedules || 0} tareas`);
  refreshAllDataViews();
};
$('purgeAllDataBtn').onclick = async () => {
  if (!await uiConfirm('¿Borrar ABSOLUTAMENTE TODOS tus datos locales (conversaciones, proyectos, memoria, informes, tareas programadas y MCPs) de forma física e irreversible?', { title: 'Borrado total irreversible', confirmLabel: 'Borrar todo', danger: true })) return;
  const r = await fetch('/api/privacy/purge', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scopes: ['all'] }),
  });
  if (!r.ok) return showToast('Error al purgar datos', 'err');
  resetToEmptyState({ keepProject: false });
  refreshAllDataViews();
  showToast('Todos tus datos locales han sido borrados físicamente');
};
$('openSchedFromMenu').onclick = () => { $('toolsMenu').classList.remove('open'); switchView('scheduled'); };
$('openMcpFromMenu').onclick = () => { $('toolsMenu').classList.remove('open'); switchView('mcps'); };

$('projSectionToggle').onclick = () => {
  state.projCollapsed = !state.projCollapsed;
  $('projSectionToggle').classList.toggle('collapsed', state.projCollapsed);
  $('projSectionToggle').setAttribute('aria-expanded', String(!state.projCollapsed));
  $('projSectionBody').classList.toggle('collapsed', state.projCollapsed);
};
$('newProjectBtn').onclick = () => {
  if (state.projCollapsed) $('projSectionToggle').click();
  showNewProjectForm();
};
for (const sw of $('projColorDots').querySelectorAll('.color-swatch')) {
  sw.onclick = () => {
    state.projNewColor = sw.dataset.color || '#6ea8fe';
    for (const s of $('projColorDots').querySelectorAll('.color-swatch')) s.classList.toggle('active', s === sw);
  };
}
for (const sw of $('projEditColorDots').querySelectorAll('.color-swatch')) {
  sw.onclick = () => {
    state.projEditColor = sw.dataset.color || '#6ea8fe';
    for (const s of $('projEditColorDots').querySelectorAll('.color-swatch')) s.classList.toggle('active', s === sw);
  };
}
$('projNewFileBtn').onclick = () => $('projNewFileInput').click();
$('projNewFileInput').onchange = (e) => {
  if (e.target.files && e.target.files[0]) loadInstructionsFromFile(e.target.files[0], $('projNewInst'));
  e.target.value = '';
};
$('projEditFileBtn').onclick = () => $('projEditFileInput').click();
$('projEditFileInput').onchange = (e) => {
  if (e.target.files && e.target.files[0]) loadInstructionsFromFile(e.target.files[0], $('projEditInst'));
  e.target.value = '';
};
$('cancelProjCreateBtn').onclick = () => resetToEmptyState({ keepProject: false });
$('saveProjCreateBtn').onclick = async () => {
  const name = $('projNewName').value.trim();
  if (!name) return showToast('Escribe un nombre para el proyecto', 'err');
  const r = await fetch('/api/projects', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name,
      description: $('projNewDesc').value.trim(),
      instructions: $('projNewInst').value.trim(),
      color: state.projNewColor,
    }),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.error || 'Error creando proyecto', 'err');
  $('projNewName').value = ''; $('projNewDesc').value = ''; $('projNewInst').value = '';
  await loadProjects();
  showToast(`Proyecto «${d.project.name}» creado`);
  openProjectWorkspace(d.project.id);
};
$('saveProjInstBtn').onclick = async () => {
  if (!state.activeProjectId) return;
  const name = $('projEditName').value.trim();
  if (!name) return showToast('El proyecto necesita un nombre', 'err');
  const r = await fetch(`/api/projects/${state.activeProjectId}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name,
      color: state.projEditColor,
      description: $('projEditDesc').value.trim(),
      instructions: $('projEditInst').value.trim(),
    }),
  });
  if (!r.ok) return showToast('Error guardando cambios del proyecto', 'err');
  await loadProjects();
  await openProjectWorkspace(state.activeProjectId);
  updateTopModeIndicator();
  showToast('Proyecto actualizado');
};

$('loginForm').onsubmit = async (e) => {
  e.preventDefault();
  const errEl = $('loginError');
  errEl.classList.remove('show');
  const pw = $('loginPassword').value;
  const btn = $('loginSubmitBtn');
  btn.disabled = true; btn.textContent = 'Entrando...';
  try {
    const r = await fetch('/api/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: pw }),
    });
    const d = await r.json();
    if (!r.ok || !d.ok) {
      errEl.textContent = d.error || 'Contraseña incorrecta.';
      errEl.classList.add('show');
      $('loginPassword').select();
      return;
    }
    $('loginPassword').value = '';
    $('loginOverlay').classList.remove('open');
    await init();
    showToast('Sesión iniciada');
  } catch (_) {
    errEl.textContent = 'Error de conexión con el servidor.';
    errEl.classList.add('show');
  } finally {
    btn.disabled = false; btn.textContent = 'Entrar';
  }
};
$('logoutBtn').onclick = async () => {
  await fetch('/api/auth/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  if (state.notifEs) { state.notifEs.close(); state.notifEs = null; }
  $('loginOverlay').classList.add('open');
  $('loginPassword').value = '';
  $('loginPassword').focus();
};

$('memEnabledChk').onchange = async (e) => {
  const r = await fetch('/api/memory/toggle', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: e.target.checked }),
  });
  if (r.ok) {
    showToast(e.target.checked ? 'Aprendizaje automático activado' : 'Aprendizaje automático pausado');
    loadMemory();
  }
};
$('addMemFactBtn').onclick = async () => {
  const text = $('memFactInput').value.trim();
  if (!text) return showToast('Escribe un recuerdo para guardar', 'err');
  const r = await fetch('/api/memory/facts', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, category: $('memFactCat').value }),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.error || 'No se pudo guardar', 'err');
  $('memFactInput').value = '';
  showToast('Recuerdo añadido');
  loadMemory();
};
$('clearMemBtn').onclick = async () => {
  await fetch('/api/memory', { method: 'DELETE' });
  showToast('Memoria vaciada');
  loadMemory();
};
for (const btn of $('mcpCatFilterSeg').querySelectorAll('button')) {
  btn.onclick = () => {
    state.mcpCatFilter = btn.dataset.cat || 'all';
    for (const b of $('mcpCatFilterSeg').querySelectorAll('button')) b.classList.toggle('active', b === btn);
    renderMcpCatalog();
  };
}

$('convSectionToggle').onclick = () => {
  state.convCollapsed = !state.convCollapsed;
  $('convSectionToggle').classList.toggle('collapsed', state.convCollapsed);
  $('convSectionToggle').setAttribute('aria-expanded', String(!state.convCollapsed));
  $('convSectionBody').classList.toggle('collapsed', state.convCollapsed);
};
$('reportSectionToggle').onclick = () => {
  state.reportCollapsed = !state.reportCollapsed;
  $('reportSectionToggle').classList.toggle('collapsed', state.reportCollapsed);
  $('reportSectionToggle').setAttribute('aria-expanded', String(!state.reportCollapsed));
  $('reportSectionBody').classList.toggle('collapsed', state.reportCollapsed);
};
$('convFilterToggle').onclick = () => {
  if (state.convCollapsed) $('convSectionToggle').click();
  const open = $('convFilterWrap').classList.toggle('open');
  $('convFilterToggle').classList.toggle('active', open);
  if (open) $('convFilter').focus(); else { $('convFilter').value = ''; state.convLimit = 6; loadConversations(); }
};
$('reportFilterToggle').onclick = () => {
  if (state.reportCollapsed) $('reportSectionToggle').click();
  const open = $('reportFilterWrap').classList.toggle('open');
  $('reportFilterToggle').classList.toggle('active', open);
  if (open) $('historyFilter').focus(); else { $('historyFilter').value = ''; state.reportLimit = 6; loadHistory(); }
};
$('convFilter').oninput = () => {
  clearTimeout(state.convDebounce);
  state.convDebounce = setTimeout(() => { state.convLimit = 15; loadConversations(); }, 220);
};

function openNativeFilePicker() {
  const picker = document.createElement('input');
  picker.type = 'file';
  picker.multiple = true;
  picker.style.display = 'none';
  document.body.appendChild(picker);
  picker.onchange = () => {
    if (picker.files && picker.files.length) uploadFiles(picker.files);
    picker.remove();
  };
  picker.click();
}

$('tempChatBtn').onclick = () => setTempChat(!state.tempChat);
$('tempChatMenuItem').onclick = () => { $('toolsMenu').classList.remove('open'); setTempChat(!state.tempChat); };
$('themeToggleBtn').onclick = toggleTheme;
$('vramLivePill').onclick = (e) => {
  e.stopPropagation();
  switchView('chat');
  $('toolsMenu').classList.remove('open');
  const open = $('modelsMenu').classList.toggle('open');
  if (open) refreshVramAndStatus();
};
$('plusBtn').onclick = (e) => { e.stopPropagation(); $('modelsMenu').classList.remove('open'); $('toolsMenu').classList.toggle('open'); };
$('modelPickerBtn').onclick = (e) => {
  e.stopPropagation();
  $('toolsMenu').classList.remove('open');
  const open = $('modelsMenu').classList.toggle('open');
  if (open) refreshVramAndStatus();
};
$('uploadTrigger').onclick = () => { $('toolsMenu').classList.remove('open'); openNativeFilePicker(); };
$('uploadFolderTrigger').onclick = () => { $('toolsMenu').classList.remove('open'); $('folderInput').click(); };
$('attachPathTrigger').onclick = () => {
  $('toolsMenu').classList.remove('open');
  const ta = $('promptInput');
  const sep = ta.value && !/\s$/.test(ta.value) ? ' ' : '';
  ta.value = `${ta.value}${sep}@~/`;
  ta.focus();
  ta.setSelectionRange(ta.value.length, ta.value.length);
  updateAtMenu();
};
$('attachQuickBtn').onclick = () => openNativeFilePicker();
if ($('mcpSearchInput')) {
  $('mcpSearchInput').addEventListener('input', (e) => {
    state.mcpSearchQuery = e.target.value || '';
    renderMcps();
  });
}
$('drToggleItem').onclick = () => { $('toolsMenu').classList.remove('open'); setDrMode(!state.drMode); };
$('drQuickBtn').onclick = () => setDrMode(!state.drMode);
$('drOptsToggleBtn').onclick = () => setDrPanelOpen(!state.drPanelOpen);
$('closeDrPanelBtn').onclick = () => setDrPanelOpen(false);
$('fileInput').onchange = (e) => { if (e.target.files.length) uploadFiles(e.target.files); e.target.value = ''; };
$('folderInput').onchange = (e) => { if (e.target.files.length) uploadLocalFolder(e.target.files); e.target.value = ''; };
$('sendBtn').onclick = handleSubmit;
$('feed')?.addEventListener('scroll', updateScrollBottomBtn, { passive: true });
if ($('scrollBottomBtn')) {
  $('scrollBottomBtn').onclick = () => {
    const feed = $('feed');
    if (feed) feed.scrollTo({ top: feed.scrollHeight, behavior: 'smooth' });
  };
}
$('refreshBtn').onclick = async () => {
  const btn = $('refreshBtn');
  btn?.classList.add('spinning');
  try {
    await withActivity(init);
    showToast('Estado actualizado');
  } finally {
    setTimeout(() => btn?.classList.remove('spinning'), 360);
  }
};
$('historyFilter').oninput = () => {
  clearTimeout(state.reportDebounce);
  state.reportDebounce = setTimeout(() => { state.reportLimit = 15; loadHistory(); }, 220);
};
$('schedPreset').onchange = updateSchedPresetFields;

$('collapseBtn').onclick = () => setSidebarOpen(false);
$('openSidebarBtn').onclick = () => setSidebarOpen(true);
$('sbBackdrop').onclick = () => setSidebarOpen(false);
window.addEventListener('resize', () => {
  if (!isMobileViewport()) $('sbBackdrop').classList.remove('open');
});

if ($('notifBellBtn')) {
  $('notifBellBtn').onclick = (e) => {
    e.stopPropagation();
    const pop = $('notifInboxPop');
    if (!pop) return;
    const willOpen = !pop.classList.contains('open');
    pop.classList.toggle('open', willOpen);
    if (willOpen) renderInAppNotifInbox();
  };
}
if ($('notifMarkReadBtn')) {
  $('notifMarkReadBtn').onclick = () => {
    for (const item of (state.inAppNotifs || [])) item.read = true;
    renderInAppNotifInbox();
  };
}
if ($('notifClearBtn')) {
  $('notifClearBtn').onclick = () => {
    state.inAppNotifs = [];
    renderInAppNotifInbox();
  };
}
document.addEventListener('click', (e) => {
  const pop = $('notifInboxPop');
  const bell = $('notifBellBtn');
  if (pop && pop.classList.contains('open') && !pop.contains(e.target) && !bell?.contains(e.target)) {
    pop.classList.remove('open');
  }
});
renderInAppNotifInbox();
$('saveNotifBtn').onclick = async () => {
  const payload = {
    browser_push_enabled: $('notifPushChk').checked,
    telegram_enabled: $('notifTgChk').checked,
    telegram_assistant_enabled: $('notifTgAssistantChk') ? $('notifTgAssistantChk').checked : true,
    telegram_bot_token: $('notifTgToken').value.trim(),
    telegram_chat_id: $('notifTgChatId').value.trim(),
    discord_enabled: $('notifDcChk').checked,
    discord_webhook_url: $('notifDcWebhook').value.trim(),
  };
  const r = await fetch('/api/notifications/config', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.error || 'Error guardando avisos', 'err');
  $('notifTgToken').value = ''; $('notifDcWebhook').value = '';
  state.notifCfg = d.notifications || {};
  if (d.telegram_status) state.telegramStatus = d.telegram_status;
  renderNotificationBadges();
  showToast('Configuración de avisos guardada');
};
if ($('detectTgBtn')) {
  $('detectTgBtn').onclick = async () => {
    const btn = $('detectTgBtn');
    btn.disabled = true;
    btn.textContent = 'Detectando...';
    try {
      const r = await fetch('/api/notifications/telegram/detect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          telegram_bot_token: $('notifTgToken').value.trim(),
          clear_webhook: true,
        }),
      });
      const d = await r.json();
      if (!r.ok || !d.ok) {
        return showToast(d.error || 'No se pudo verificar el bot de Telegram', 'err');
      }
      state.telegramStatus = {
        ...(state.telegramStatus || {}),
        bot_username: d.bot_username || '',
        bot_link: d.bot_link || '',
        stt_available: Boolean(d.stt_available),
      };
      if (d.detected_chat_id) {
        $('notifTgChatId').value = d.detected_chat_id;
        $('notifTgChk').checked = true;
        if ($('notifTgAssistantChk')) $('notifTgAssistantChk').checked = true;
        showToast(`Bot @${d.bot_username || 'telegram'} verificado · Chat ID detectado (${d.detected_chat_label || d.detected_chat_id}). Pulsa «Guardar avisos».`, 'ok');
      } else {
        showToast(`Bot @${d.bot_username || 'telegram'} verificado y menú / registrado. Envíale /start en Telegram y pulsa de nuevo Detectar Chat ID.`);
      }
      renderNotificationBadges();
    } catch (_) {
      showToast('Error al conectar con Telegram', 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Detectar Chat ID';
    }
  };
}
async function testNotifChannel(channel) {
  const payload = {
    channel,
    telegram_bot_token: $('notifTgToken').value.trim(),
    telegram_chat_id: $('notifTgChatId').value.trim(),
    discord_webhook_url: $('notifDcWebhook').value.trim(),
  };
  const r = await fetch('/api/notifications/test', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  });
  const d = await r.json();
  showToast(d.detail || (d.ok ? `Prueba de ${channel} enviada` : (d.error || 'Error enviando prueba')), d.ok ? 'ok' : 'err');
}
$('testPushBtn').onclick = () => {
  pushAppNotification({
    title: 'Aviso propio de llmctl activo',
    body: 'Las notificaciones en vivo funcionan dentro de la aplicación sin depender del navegador.',
    level: 'ok',
    view: 'notifications',
  });
};
$('testTgBtn').onclick = () => testNotifChannel('telegram');
$('testDcBtn').onclick = () => testNotifChannel('discord');

for (const btn of $('rigorSegmented').querySelectorAll('.rigor-step')) {
  btn.onclick = () => { state.rigorLevel = Number(btn.dataset.level); updateRigorUI(); };
}
for (const btn of $('depthSeg').querySelectorAll('button')) {
  btn.onclick = () => {
    state.depth = btn.dataset.depth;
    for (const b of $('depthSeg').querySelectorAll('button')) b.classList.toggle('active', b === btn);
    updateRigorUI();
  };
}
for (const btn of $('schedFilterSeg').querySelectorAll('button')) {
  btn.onclick = () => {
    state.schedFilter = btn.dataset.filter;
    for (const b of $('schedFilterSeg').querySelectorAll('button')) b.classList.toggle('active', b === btn);
    renderSchedules();
  };
}
for (const btn of $('mcpTransportSeg').querySelectorAll('button')) {
  btn.onclick = () => {
    state.mcpTransport = btn.dataset.transport;
    for (const b of $('mcpTransportSeg').querySelectorAll('button')) b.classList.toggle('active', b === btn);
    const isHttp = state.mcpTransport === 'http';
    $('mcpCmdField').style.display = isHttp ? 'none' : 'flex';
    $('mcpArgsField').style.display = isHttp ? 'none' : 'flex';
    $('mcpUrlField').style.display = isHttp ? 'flex' : 'none';
    $('mcpExtraLabel').textContent = isHttp
      ? 'Cabeceras HTTP opcionales (una por línea: Authorization=Bearer ...)'
      : 'Variables de entorno opcionales (una por línea: CLAVE=valor)';
  };
}

if ($('syncBrowserClockBtn')) {
  $('syncBrowserClockBtn').onclick = async () => {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const localIso = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
    let tz = 'local';
    try {
      tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'local';
    } catch (_) {}
    const r = await fetch('/api/schedules/clock', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ timezone: tz, target_iso: localIso }),
    });
    const d = await r.json();
    if (!r.ok) return showToast(d.error || 'No se pudo sincronizar el reloj', 'err');
    if ($('schedClockTarget')) $('schedClockTarget').value = localIso.replace(' ', 'T');
    renderClockSettings(d.clock);
    showToast(`Reloj sincronizado (${d.clock.effective_now} · ${d.clock.timezone})`);
  };
}
if ($('saveClockBtn')) {
  $('saveClockBtn').onclick = async () => {
    const tz = $('schedTzSelect')?.value || 'local';
    const rawTarget = ($('schedClockTarget')?.value || '').trim();
    const payload = { timezone: tz };
    if (rawTarget) payload.target_iso = rawTarget.replace('T', ' ').slice(0, 16);
    const r = await fetch('/api/schedules/clock', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok) return showToast(d.error || 'Error guardando fecha y hora', 'err');
    renderClockSettings(d.clock);
    showToast(`Fecha y hora guardadas (${d.clock.effective_now})`);
  };
}

if ($('schedModel')) $('schedModel').addEventListener('change', syncSchedOfflineFields);
if ($('schedOfflinePolicy')) $('schedOfflinePolicy').addEventListener('change', syncSchedOfflineFields);
if ($('schedTargetUser')) {
  $('schedTargetUser').addEventListener('change', () => {
    $('schedTargetUser').dataset.touched = '1';
    syncSchedOfflineFields();
  });
}
if ($('openNodesFromModelsBtn')) $('openNodesFromModelsBtn').onclick = () => switchView('nodes');

$('saveSchedBtn').onclick = async () => {
  const chosenModel = $('schedModel').value || 'auto';
  const targetUserEl = $('schedTargetUser');
  const targetUserVal = (state.deviceRole !== 'node' && targetUserEl) ? targetUserEl.value : undefined;
  const isGlobalTask = state.deviceRole !== 'node' && targetUserVal === '';
  const needsOfflinePolicy = isGlobalTask || chosenModel.includes('@');
  const payload = {
    title: $('schedTitle').value.trim(),
    prompt: $('schedPrompt').value.trim(),
    preset: $('schedPreset').value,
    run_date: $('schedDate') ? $('schedDate').value.trim() : '',
    time: $('schedTime').value,
    weekday: Number($('schedWeekday').value),
    custom_cron: $('schedCron').value.trim(),
    mode: 'chat',
    model: chosenModel,
    offline_policy: needsOfflinePolicy ? ($('schedOfflinePolicy')?.value || 'fallback') : 'fallback',
    fallback_model: needsOfflinePolicy ? ($('schedFallbackModel')?.value || '') : '',
  };
  if (targetUserVal !== undefined) {
    payload.target_user = targetUserVal;
  }
  const r = await fetch('/api/schedules', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.error || 'Error guardando tarea', 'err');
  $('schedTitle').value = ''; $('schedPrompt').value = '';
  showToast(isGlobalTask ? 'Tarea global guardada (se ejecutará en todos los nodos)' : 'Tarea programada guardada', 'ok');
  loadSchedules();
  if (state.deviceRole !== 'node') loadCentralOverview();
};

$('saveMcpBtn').onclick = async () => {
  const btn = $('saveMcpBtn');
  const isHttp = state.mcpTransport === 'http';
  const extra = parseKeyValLines($('mcpExtra').value);
  const payload = {
    name: $('mcpName').value.trim(),
    transport: state.mcpTransport,
    command: isHttp ? '' : $('mcpCommand').value.trim(),
    args: isHttp ? [] : $('mcpArgs').value.trim(),
    url: isHttp ? $('mcpUrl').value.trim() : '',
    env: isHttp ? {} : extra,
    headers: isHttp ? extra : {},
    auto_connect: true,
  };
  btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Conectando...</span>`;
  const r = await fetch('/api/mcps', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  });
  const d = await r.json();
  btn.disabled = false; btn.textContent = 'Añadir y conectar';
  if (!r.ok) return showToast(d.error || 'Error añadiendo MCP', 'err');
  $('mcpName').value = ''; $('mcpCommand').value = ''; $('mcpArgs').value = ''; $('mcpUrl').value = ''; $('mcpExtra').value = '';
  const ok = d.server && d.server.last_status === 'connected';
  showToast(ok ? `MCP ${d.server.name} conectado (${d.server.tool_count} herramientas)` : `Guardado (sin conexión: ${d.server?.last_error || ''})`, ok ? 'ok' : 'err');
  loadMcps();
};

$('promptInput').addEventListener('input', () => {
  const ta = $('promptInput'); ta.style.height = 'auto'; ta.style.height = `${Math.min(180, ta.scrollHeight)}px`;
  updateSlashMenu();
  updateAtMenu();
  updateCtxUsagePill();
});
$('promptInput').addEventListener('keydown', (e) => {
  if (state.atOpen && state.atItems.length) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      state.atIdx = (state.atIdx + 1) % state.atItems.length;
      renderAtMenu();
      return;
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      state.atIdx = (state.atIdx - 1 + state.atItems.length) % state.atItems.length;
      renderAtMenu();
      return;
    }
    if (e.key === 'Tab') {
      e.preventDefault();
      const it = state.atItems[state.atIdx];
      applyAtItem(it, { navigateOnly: it.kind === 'dir' });
      return;
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      const it = state.atItems[state.atIdx];
      if (it.kind === 'dir' && it.path && it.action !== 'attach_path' && state.atQuery) {
        applyAtItem({ action: 'attach_path', path: it.path });
      } else {
        applyAtItem(it);
      }
      return;
    }
    if (e.key === 'Escape') {
      e.preventDefault();
      closeAtMenu();
      return;
    }
  } else if (state.atOpen && e.key === 'Escape') {
    e.preventDefault();
    closeAtMenu();
    return;
  }
  if (state.slashOpen && state.slashItems.length) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      state.slashIdx = (state.slashIdx + 1) % state.slashItems.length;
      renderSlashMenu();
      return;
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      state.slashIdx = (state.slashIdx - 1 + state.slashItems.length) % state.slashItems.length;
      renderSlashMenu();
      return;
    }
    if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey)) {
      e.preventDefault();
      applySlashChoice(state.slashItems[state.slashIdx].cmd);
      return;
    }
    if (e.key === 'Escape') {
      e.preventDefault();
      closeSlashMenu();
      return;
    }
  } else if (state.slashOpen && e.key === 'Escape') {
    e.preventDefault();
    closeSlashMenu();
    return;
  }
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSubmit(); }
});
$('promptInput').addEventListener('paste', (e) => {
  const files = [...(e.clipboardData?.items || [])].filter(i => i.kind === 'file').map(i => i.getAsFile()).filter(Boolean);
  if (files.length) uploadFiles(files);
});
const comp = $('composer');
comp.addEventListener('dragover', (e) => { e.preventDefault(); comp.classList.add('dragover'); });
comp.addEventListener('dragleave', () => comp.classList.remove('dragover'));
comp.addEventListener('drop', async (e) => {
  e.preventDefault();
  comp.classList.remove('dragover');
  const items = Array.from(e.dataTransfer.items || []);
  const entries = items.map(it => it.webkitGetAsEntry ? it.webkitGetAsEntry() : null).filter(Boolean);
  const dirEntries = entries.filter(en => en.isDirectory);
  if (dirEntries.length) {
    for (const dir of dirEntries) {
      const files = await collectDroppedEntryFiles(dir);
      await uploadLocalFolder(files, dir.name);
    }
    const plainFiles = entries.filter(en => en.isFile);
    if (plainFiles.length) {
      const arr = [];
      for (const fe of plainFiles) arr.push(...(await collectDroppedEntryFiles(fe)));
      if (arr.length) await uploadFiles(arr);
    }
    return;
  }
  if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
});
document.addEventListener('click', (e) => {
  const copyBtn = e.target.closest ? e.target.closest('.code-copy-btn') : null;
  if (copyBtn) {
    const codeEl = copyBtn.closest('.code-block')?.querySelector('code');
    if (codeEl && navigator.clipboard) {
      navigator.clipboard.writeText(codeEl.textContent || '');
      copyBtn.classList.add('copied');
      copyBtn.innerHTML = `${ICONS.check}<span>Copiado</span>`;
      setTimeout(() => {
        copyBtn.classList.remove('copied');
        copyBtn.innerHTML = `${ICONS.copy}<span>Copiar</span>`;
      }, 1500);
    }
    return;
  }
  if (!$('toolsMenu').contains(e.target) && e.target !== $('plusBtn')) $('toolsMenu').classList.remove('open');
  if (!$('modelsMenu').contains(e.target) && !$('modelPickerBtn').contains(e.target) && !$('vramLivePill').contains(e.target)) $('modelsMenu').classList.remove('open');
  if ($('chatOptsMenu') && !$('chatOptsMenu').contains(e.target) && !$('chatOptsBtn').contains(e.target)) $('chatOptsMenu').classList.remove('open');
  if (!$('slashMenu').contains(e.target) && e.target !== $('promptInput')) closeSlashMenu();
  if (!$('atMenu').contains(e.target) && e.target !== $('promptInput')) closeAtMenu();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && state.isGenerating && !state.atOpen && !state.slashOpen) {
    cancelActiveGeneration();
  }
});

/* Block 2: Chat Quick Options, Export, Project RAG Documents, Models Manager & System Health */
$('exportChatBtn').onclick = exportCurrentChatMd;
$('chatOptsBtn').onclick = (e) => {
  e.stopPropagation();
  $('toolsMenu').classList.remove('open');
  $('modelsMenu').classList.remove('open');
  $('chatOptsMenu').classList.toggle('open');
};
const REASONING_EFFORT_LABELS = { auto: 'Auto', low: 'Bajo', medium: 'Medio', high: 'Alto' };
const REASONING_EFFORT_ORDER = ['auto', 'low', 'medium', 'high'];

function setReasoningEffort(level, silent = false) {
  const clean = REASONING_EFFORT_ORDER.includes(level) ? level : 'auto';
  state.reasoningEffort = clean;
  try { localStorage.setItem('llmctl_reasoning_effort', clean); } catch (_) {}
  syncChatOptsUI();
  if (!silent) showToast(`Nivel de razonamiento: ${REASONING_EFFORT_LABELS[clean]}`);
}

function syncChatOptsUI() {
  const eff = REASONING_EFFORT_ORDER.includes(state.reasoningEffort) ? state.reasoningEffort : 'auto';
  const effLbl = REASONING_EFFORT_LABELS[eff] || 'Auto';
  if ($('reasoningEffortVal')) $('reasoningEffortVal').textContent = effLbl;
  if ($('reasoningEffortSeg')) {
    for (const b of $('reasoningEffortSeg').querySelectorAll('button[data-effort]')) {
      b.classList.toggle('active', b.dataset.effort === eff);
    }
  }
  if ($('reasoningQuickLabel')) $('reasoningQuickLabel').textContent = `Razonamiento: ${effLbl}`;
  if ($('reasoningQuickBtn')) $('reasoningQuickBtn').classList.toggle('active', eff !== 'auto');
  $('chatTempCustomChk').checked = state.chatTempCustom;
  $('chatTempRange').value = String(state.chatTemp);
  $('chatTempRange').disabled = !state.chatTempCustom;
  $('chatTempVal').textContent = state.chatTempCustom ? state.chatTemp.toFixed(2) : 'Por defecto';
  $('chatSysPromptInput').value = state.chatSystemPrompt;
  $('chatOptsBtn').classList.toggle('active', eff !== 'auto' || state.chatTempCustom || Boolean(state.chatSystemPrompt.trim()));
  updateCtxUsagePill();
}
if ($('reasoningEffortSeg')) {
  for (const b of $('reasoningEffortSeg').querySelectorAll('button[data-effort]')) {
    b.onclick = () => setReasoningEffort(b.dataset.effort || 'auto');
  }
}
if ($('reasoningQuickBtn')) {
  $('reasoningQuickBtn').onclick = () => {
    const idx = REASONING_EFFORT_ORDER.indexOf(state.reasoningEffort || 'auto');
    const next = REASONING_EFFORT_ORDER[(idx + 1) % REASONING_EFFORT_ORDER.length];
    setReasoningEffort(next);
  };
}
$('chatTempCustomChk').onchange = (e) => { state.chatTempCustom = e.target.checked; syncChatOptsUI(); };
$('chatTempRange').oninput = (e) => { state.chatTemp = parseFloat(e.target.value); state.chatTempCustom = true; syncChatOptsUI(); };
$('chatSysPromptInput').oninput = (e) => { state.chatSystemPrompt = e.target.value || ''; syncChatOptsUI(); };
$('resetChatOptsBtn').onclick = () => { state.chatTempCustom = false; state.chatTemp = 0.7; state.chatSystemPrompt = ''; setReasoningEffort('auto', true); showToast('Ajustes de sesión restablecidos'); };
syncChatOptsUI();

async function loadProjectFiles(projectId) {
  const list = $('projDocsList');
  if (!list || !projectId) return;
  try {
    const r = await fetch(`/api/projects/${projectId}/files`);
    if (!r.ok) return;
    const d = await r.json();
    state.projectFiles = d.files || [];
    const rag = d.rag || {};
    const badge = $('projRagStatsBadge');
    if (badge) {
      const modeLbl = rag.mode === 'hybrid_rrf' ? 'Híbrido RRF' : 'FTS5 BM25';
      badge.textContent = `${rag.chunks_total || 0} fragmentos · ${modeLbl}`;
      badge.className = `tag-soft ${(rag.chunks_total || 0) > 0 ? 'ok' : ''}`;
    }
    list.innerHTML = '';
    if (!state.projectFiles.length) {
      list.innerHTML = '<div style="font-size:12.5px;color:var(--muted);">Sin documentos todavía. Sube archivos arriba para consultarlos en cualquier chat de este proyecto.</div>';
      return;
    }
    for (const f of state.projectFiles) {
      const row = document.createElement('div');
      row.className = 'priv-row';
      const kb = f.size_bytes ? `${Math.max(1, Math.round(f.size_bytes / 1024))} KB` : '';
      const chars = f.char_count ? `${f.char_count.toLocaleString()} caracteres` : '';
      row.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div style="font-size:13px;font-weight:500;display:flex;align-items:center;gap:6px;">${ICONS.file}<span>${escHtml(f.filename)}</span></div>
          <div style="font-size:11px;color:var(--muted);margin-top:2px;">${[kb, chars].filter(Boolean).join(' · ')}</div>
        </div>
        <button type="button" class="btn btn-sm btn-danger pf-del">${ICONS.trash}</button>`;
      row.querySelector('.pf-del').onclick = async () => {
        await fetch(`/api/projects/${projectId}/files/${f.id}`, { method: 'DELETE' });
        showToast(`Documento «${f.filename}» eliminado`);
        loadProjectFiles(projectId);
      };
      list.appendChild(row);
    }
  } catch (_) {}
}

$('projDocUploadBtn').onclick = () => $('projDocFileInput').click();
$('projDocFileInput').onchange = async (e) => {
  const files = Array.from(e.target.files || []);
  e.target.value = '';
  if (!files.length || !state.activeProjectId) return;
  for (const file of files) {
    try {
      const b64 = await new Promise((resolve, reject) => {
        const fr = new FileReader();
        fr.onload = () => resolve(fr.result);
        fr.onerror = reject;
        fr.readAsDataURL(file);
      });
      const r = await fetch(`/api/projects/${state.activeProjectId}/files`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename: file.name, content_b64: b64 }),
      });
      const d = await r.json();
      if (!r.ok) { showToast(d.error || `Error subiendo ${file.name}`, 'err'); continue; }
      showToast(`Indexado en RAG: ${file.name}`);
    } catch (_) {
      showToast(`No se pudo leer ${file.name}`, 'err');
    }
  }
  loadProjectFiles(state.activeProjectId);
};
$('projRagReindexBtn').onclick = async () => {
  const btn = $('projRagReindexBtn');
  btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>...</span>`;
  try {
    const r = await fetch('/api/rag/reindex', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const d = await r.json();
    if (!r.ok) showToast(d.error || 'Error reindexando RAG', 'err');
    else showToast(`Índice RAG actualizado (${d.stats?.chunks_total || d.summary?.total_chunks || 0} fragmentos)`);
  } catch (_) { showToast('Error reindexando RAG', 'err'); }
  btn.disabled = false; btn.textContent = 'Reindexar';
  if (state.activeProjectId) loadProjectFiles(state.activeProjectId);
};

async function loadManagedModels() {
  const box = $('modelsManageList');
  if (!box) return;
  if (!box.children.length) {
    box.innerHTML = `<div class="skeleton-card"><div class="skeleton-line w-40"></div><div class="skeleton-line w-75"></div><div class="skeleton-line w-55"></div></div><div class="skeleton-card"><div class="skeleton-line w-40"></div><div class="skeleton-line w-75"></div></div>`;
  }
  try {
    const r = await fetch('/api/models/presets');
    if (!r.ok) return;
    const d = await r.json();
    state.managedPresets = d.presets || [];
    if (Array.isArray(d.nodes)) state.nodes = d.nodes;
    state.modelsMax = Math.max(1, Number(d.models_max || state.cfg?.models_max || 1));
    if (d.hardware_limits) state.hardwareLimits = d.hardware_limits;
    if (d.parallel_recommendation) renderParallelAdvice(d.parallel_recommendation);
    if ($('modelsManageCount')) $('modelsManageCount').textContent = String(state.managedPresets.length);
    if ($('modelsNavCount')) $('modelsNavCount').textContent = String(state.managedPresets.length);
    renderManagedModels();
    renderHybridModelsInModelsView();
  } catch (_) {}
}

function renderParallelAdvice(rec) {
  const el = $('parallelAdvice');
  if (!el) return;
  if (!rec || !rec.advice) {
    el.style.display = 'none';
    return;
  }
  el.style.display = 'block';
  el.textContent = rec.advice;
  if (rec.exceeds_recommended) {
    el.style.borderColor = 'rgba(245, 158, 11, 0.55)';
    el.style.background = 'rgba(245, 158, 11, 0.12)';
    el.style.color = 'var(--text)';
  } else {
    el.style.borderColor = 'var(--border)';
    el.style.background = 'var(--bg-surface)';
    el.style.color = 'var(--text-soft)';
  }
}

function renderHybridModelsInModelsView() {
  const sec = $('modelsNodesSection');
  const box = $('modelsNodesList');
  if (!sec || !box) return;
  const nodes = Array.isArray(state.nodes) ? state.nodes : [];
  if (!nodes.length) {
    sec.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  sec.style.display = 'block';
  box.innerHTML = '';
  for (const n of nodes) {
    const isOnline = n.last_status === 'online';
    const card = document.createElement('div');
    card.className = 'item-card';
    const modelsList = Array.isArray(n.models) && n.models.length
      ? `<div class="tool-list" style="margin-top:8px;">${n.models.map(m => `<span class="tool-badge">${escHtml(m)}@${escHtml(n.slug)}</span>`).join('')}</div>`
      : '<div style="font-size:12px;color:var(--muted);margin-top:6px;">Sin modelos detectados todavía (comprueba que el nodo esté encendido y accesible).</div>';
    card.innerHTML = `
      <div class="item-top">
        <div>
          <div style="font-size:14px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span class="status-dot ${isOnline ? 'loaded' : 'err'}"></span>
            <span>${escHtml(n.name)}</span>
            <span class="tool-badge">@${escHtml(n.slug)}</span>
            <span class="tag-soft ${isOnline ? 'ok' : 'warn'}">${isOnline ? `Online · ${n.model_count || 0} modelos` : 'Offline'}</span>
          </div>
          <div style="font-family:var(--font-mono);font-size:11.5px;color:var(--muted);margin-top:4px;">${escHtml(n.api_url)}</div>
          ${modelsList}
        </div>
      </div>`;
    box.appendChild(card);
  }
}

function evaluateModelEdit(vals, lim, ggufMeta) {
  const fieldErrors = {};
  const errors = [];
  const warnings = [];
  const hw = lim || {};
  const hasGpu = Boolean(hw.has_gpu);
  const minCtx = Number(hw.min_ctx_size || 256);
  const maxThr = Number(hw.max_threads || hw.cpu_threads || 0);
  const allowedKv = Array.isArray(hw.allowed_kv_types) ? hw.allowed_kv_types : [];
  const kvMap = hw.kv_bytes_per_elem || {};

  let parsedCtx = null;
  if (vals.ctx !== '') {
    const n = Number(vals.ctx);
    if (!Number.isInteger(n)) {
      fieldErrors.ctx = true;
      errors.push('ctx-size debe ser un número entero.');
    } else if (n < minCtx) {
      fieldErrors.ctx = true;
      errors.push(`ctx-size mínimo permitido: ${minCtx}.`);
    } else if (ggufMeta && ggufMeta.context_length > 0 && n > ggufMeta.context_length) {
      fieldErrors.ctx = true;
      errors.push(`ctx-size (${n}) supera el contexto nativo entrenado de este modelo (${ggufMeta.context_length}).`);
    } else {
      parsedCtx = n;
    }
  }

  let parsedNgl = null;
  if (vals.ngl !== '') {
    const n = Number(vals.ngl);
    if (!Number.isInteger(n)) {
      fieldErrors.ngl = true;
      errors.push('n-gpu-layers debe ser un número entero.');
    } else if (!hasGpu && n !== 0) {
      fieldErrors.ngl = true;
      errors.push('Este dispositivo no tiene GPU dedicada: n-gpu-layers debe ser 0.');
    } else if (n < -1) {
      fieldErrors.ngl = true;
      errors.push('n-gpu-layers debe ser -1 (todas las capas) o >= 0.');
    } else if (ggufMeta && ggufMeta.block_count > 0 && n > ggufMeta.block_count && n !== 99) {
      fieldErrors.ngl = true;
      errors.push(
        `n-gpu-layers (${n}) supera las capas reales de este modelo (${ggufMeta.block_count}). ` +
        `Usa -1 para todas o un valor entre 0 y ${ggufMeta.block_count}.`
      );
    } else {
      parsedNgl = n;
    }
  }

  if (vals.temp !== '') {
    const n = Number(vals.temp);
    if (Number.isNaN(n) || n < 0 || n > 2) {
      fieldErrors.temp = true;
      errors.push('temp debe estar entre 0.0 y 2.0.');
    }
  }

  if (vals.thr !== '') {
    const n = Number(vals.thr);
    if (!Number.isInteger(n) || n < 1 || (maxThr > 0 && n > maxThr)) {
      fieldErrors.thr = true;
      errors.push(
        maxThr > 0
          ? `threads debe estar entre 1 y ${maxThr} (hilos reales de esta CPU).`
          : 'threads debe ser un entero >= 1.'
      );
    }
  }

  if (vals.kv !== '' && allowedKv.length && !allowedKv.includes(vals.kv.toLowerCase())) {
    fieldErrors.kv = true;
    errors.push(`Tipo KV no válido (${vals.kv}).`);
  }

  let summary = '';
  let status = errors.length ? 'error' : 'neutral';

  if (ggufMeta && !fieldErrors.ctx && !fieldErrors.ngl && !fieldErrors.kv) {
    const totalLayers = Math.max(1, Number(ggufMeta.block_count || 1));
    const nativeCtx = Math.max(0, Number(ggufMeta.context_length || 0));
    const effCtx = parsedCtx !== null ? parsedCtx : Math.min(8192, nativeCtx || 8192);
    const rawNgl = parsedNgl !== null ? parsedNgl : (hasGpu ? -1 : 0);
    const effNgl = !hasGpu ? 0 : (rawNgl < 0 ? totalLayers : Math.min(totalLayers, Math.max(0, rawNgl)));
    const cleanKv = (vals.kv || 'f16').toLowerCase();
    const bpe = Number(kvMap[cleanKv] ?? kvMap.f16 ?? 2.0);
    const weightsGb = Number(ggufMeta.weights_gb || 0);
    const overheadGb = Math.max(0.35, weightsGb * 0.05);
    const kvHeads = Math.max(1, Number(ggufMeta.head_count_kv || 1));
    const headDim = Math.max(1, Number(ggufMeta.head_dim || 1));
    const kvGb = (2 * totalLayers * kvHeads * headDim * Math.max(1, effCtx) * bpe) / (1024 ** 3);

    let vramNeededGb = 0;
    let ramNeededGb = 0;
    if (effNgl > 0) {
      const gpuWeightsGb = weightsGb * (effNgl / totalLayers);
      vramNeededGb = gpuWeightsGb + kvGb + overheadGb;
      ramNeededGb = Math.max(0, weightsGb - gpuWeightsGb);
    } else {
      ramNeededGb = weightsGb + kvGb + overheadGb;
    }
    const totalNeededGb = vramNeededGb + ramNeededGb;

    const vramTotal = Number(hw.vram_total_gb || 0);
    const vramSafe = Number(hw.vram_safe_gb || 0);
    const ramUsable = Number(hw.ram_usable_gb || 0);
    const unified = Boolean(hw.unified_memory);
    const maxNglForCtx = (hasGpu && weightsGb > 0)
      ? Math.min(totalLayers, Math.max(0, Math.floor((Math.max(0, vramTotal - kvGb - overheadGb) / weightsGb) * totalLayers)))
      : 0;

    if (unified) {
      const poolGb = Math.max(vramTotal, ramUsable);
      const safePoolGb = Math.max(vramSafe, ramUsable);
      if (poolGb > 0 && totalNeededGb > poolGb) {
        fieldErrors.ctx = true;
        if (effNgl > 0) fieldErrors.ngl = true;
        errors.push(
          `No cabe en la memoria unificada del dispositivo: necesita ${totalNeededGb.toFixed(2)} GB ` +
          `y dispone de ${poolGb.toFixed(2)} GB. Fallará por OOM.`
        );
      } else if (safePoolGb > 0 && totalNeededGb > safePoolGb) {
        warnings.push(`Muy ajustado en memoria unificada (${totalNeededGb.toFixed(2)} / ${poolGb.toFixed(2)} GB).`);
      }
      summary = `Memoria unificada · ${totalNeededGb.toFixed(2)} / ${poolGb.toFixed(2)} GB (${effNgl}/${totalLayers} capas · KV ${kvGb.toFixed(2)} GB)`;
    } else {
      if (hasGpu && effNgl > 0 && vramNeededGb > vramTotal) {
        fieldErrors.ngl = true;
        if (maxNglForCtx === 0) fieldErrors.ctx = true;
        errors.push(
          `Desborda la VRAM física de tu GPU: ${effNgl}/${totalLayers} capas + KV (${kvGb.toFixed(2)} GB) ` +
          `requieren ${vramNeededGb.toFixed(2)} GB y tu GPU tiene ${vramTotal.toFixed(2)} GB. ` +
          `No va a funcionar: baja n-gpu-layers a ≤ ${maxNglForCtx}, reduce ctx-size o usa KV q8_0/q4_0.`
        );
      }
      if (ramUsable > 0 && ramNeededGb > ramUsable) {
        fieldErrors.ctx = true;
        if (effNgl < totalLayers) fieldErrors.ngl = true;
        errors.push(
          `Desborda la RAM útil del dispositivo: las capas en RAM requieren ${ramNeededGb.toFixed(2)} GB ` +
          `y hay ${ramUsable.toFixed(2)} GB disponibles (OOM).`
        );
      }
      const totalAvail = vramTotal + ramUsable;
      if (totalAvail > 0 && totalNeededGb > totalAvail && !errors.length) {
        fieldErrors.ctx = true;
        fieldErrors.ngl = true;
        errors.push(
          `No cabe en el dispositivo: requiere ${totalNeededGb.toFixed(2)} GB y dispone de ${totalAvail.toFixed(2)} GB (VRAM + RAM).`
        );
      }
      if (!errors.length) {
        if (hasGpu && effNgl > 0 && vramNeededGb > vramSafe) {
          warnings.push(
            `Margen muy justo en VRAM (${vramNeededGb.toFixed(2)} / ${vramTotal.toFixed(2)} GB): ` +
            'puede fallar si otras aplicaciones usan GPU.'
          );
        }
        if (hasGpu && ramNeededGb > 0) {
          warnings.push(
            `Offload híbrido GPU + RAM (${effNgl}/${totalLayers} capas en GPU: ${vramNeededGb.toFixed(2)} GB VRAM + ` +
            `${ramNeededGb.toFixed(2)} GB RAM): funcionará, pero más lento que 100% GPU.`
          );
        }
      }
      if (hasGpu && effNgl > 0 && ramNeededGb === 0) {
        summary = `100% GPU · ${vramNeededGb.toFixed(2)} / ${vramTotal.toFixed(2)} GB VRAM (${effNgl}/${totalLayers} capas · KV ${kvGb.toFixed(2)} GB)`;
      } else if (hasGpu && effNgl > 0 && ramNeededGb > 0) {
        summary = `GPU + RAM · ${vramNeededGb.toFixed(2)} / ${vramTotal.toFixed(2)} GB VRAM + ${ramNeededGb.toFixed(2)} / ${ramUsable.toFixed(2)} GB RAM (${effNgl}/${totalLayers} capas · KV ${kvGb.toFixed(2)} GB · máx GPU ${maxNglForCtx})`;
      } else {
        summary = `Solo CPU/RAM · ${ramNeededGb.toFixed(2)} / ${ramUsable.toFixed(2)} GB RAM (0/${totalLayers} capas GPU · KV ${kvGb.toFixed(2)} GB)`;
      }
    }
    status = errors.length ? 'error' : (warnings.length ? 'warn' : 'ok');
  } else if (!ggufMeta) {
    summary = 'Cabecera GGUF aún no descargada localmente — cálculo exacto de VRAM disponible tras descargar o cargar el modelo.';
  }

  return { fieldErrors, errors, warnings, summary, status };
}

function renderManagedModels() {
  const box = $('modelsManageList');
  if (!box) return;
  box.innerHTML = '';
  if (!state.managedPresets.length) {
    box.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">No hay modelos configurados todavía. Busca uno en Hugging Face arriba para añadirlo.</div>';
    return;
  }
  const modelsMax = Math.max(1, Number(state.modelsMax || state.cfg?.models_max || 1));
  if ($('modelsMaxSelect')) $('modelsMaxSelect').value = String(modelsMax);
  const loadedCount = state.managedPresets.filter(x => x.router_status === 'loaded').length;
  const slotsFull = loadedCount >= modelsMax;
  const lim = state.hardwareLimits || {};
  const hasGpu = Boolean(lim.has_gpu);
  const minCtx = Number(lim.min_ctx_size || 256);
  const maxThr = Number(lim.max_threads || lim.cpu_threads || 0);
  const hwBase = hasGpu
    ? `${lim.gpu_name ? escHtml(lim.gpu_name) + ' · ' : ''}${lim.vram_total_gb} GB VRAM (${lim.vram_safe_gb} GB seguros) · ${lim.ram_usable_gb} GB RAM útil · CPU 1..${maxThr}`
    : `Modo CPU · ${lim.ram_total_gb || 0} GB RAM (${lim.ram_usable_gb || 0} GB útiles) · GPU layers: 0 · CPU 1..${maxThr}`;
  const kvList = Array.isArray(lim.allowed_kv_types) && lim.allowed_kv_types.length
    ? lim.allowed_kv_types
    : ['f32', 'f16', 'bf16', 'q8_0', 'q5_1', 'q5_0', 'q4_1', 'q4_0', 'iq4_nl'];

  for (const m of state.managedPresets) {
    const opts = m.options || {};
    const gm = m.gguf_meta || null;
    const isLoaded = m.router_status === 'loaded';
    const isTuned = Boolean(m.is_tuned);
    const loadDisabled = !isLoaded && slotsFull;
    const vramBtnCls = isLoaded
      ? 'btn btn-sm mod-vram vram-btn unload'
      : (loadDisabled ? 'btn btn-sm mod-vram mod-vram-disabled' : 'btn btn-sm mod-vram vram-btn load');
    const vramBtnLabel = isLoaded ? 'Descargar' : 'Cargar';
    const vramBtnTitle = isLoaded
      ? 'Descargar modelo de VRAM'
      : (loadDisabled
        ? `Límite de modelos en paralelo alcanzado (${loadedCount}/${modelsMax}). Descarga un modelo activo o ajusta models_max.`
        : 'Cargar modelo en VRAM');
    const tuneBtnCls = isTuned ? 'btn btn-sm mod-tune mod-tuned-done' : 'btn btn-sm mod-tune';
    const tuneBtnLabel = isTuned ? 'Auto-tuneado ✓' : 'Auto-tune';
    const tuneBtnTitle = isTuned
      ? 'Este modelo ya tiene los ajustes óptimos para tu hardware'
      : 'Calcular ajuste óptimo a tu hardware';
    const curKv = String(opts['cache-type-k'] || '').trim().toLowerCase();
    const kvOptionsHtml = ['<option value="">Por defecto (f16)</option>']
      .concat(kvList.map(k => `<option value="${escHtml(k)}" ${curKv === k ? 'selected' : ''}>${escHtml(k)}</option>`))
      .join('');
    const hwSummary = gm
      ? `${hwBase} · GGUF: ${Number(gm.weights_gb).toFixed(2)} GB · ${gm.block_count} capas · ctx nativo ${gm.context_length}`
      : hwBase;
    const ctxLabel = gm && gm.context_length > 0
      ? `ctx-size (${minCtx}–${gm.context_length})`
      : `ctx-size (≥ ${minCtx})`;
    const nglLabel = !hasGpu
      ? 'n-gpu-layers (0 · solo CPU)'
      : (gm && gm.block_count > 0 ? `n-gpu-layers (-1 o 0–${gm.block_count})` : 'n-gpu-layers (-1 o ≥ 0)');
    const thrLabel = maxThr > 0 ? `threads (1–${maxThr})` : 'threads (≥ 1)';

    const card = document.createElement('div');
    card.className = 'item-card';
    const srcText = m.hf_repo || m.model_path || 'Preset local';
    card.innerHTML = `
      <div class="item-top">
        <div>
          <div style="font-size:14px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span class="status-dot ${isLoaded ? 'loaded' : ''}"></span>
            <span>${escHtml(m.alias)}</span>
            ${isLoaded ? '<span class="tag-soft ok">En VRAM</span>' : ''}
            ${m.ctx_size ? `<span class="tag-soft">${escHtml(fmtCtx(m.ctx_size))}</span>` : ''}
          </div>
          <div style="font-family:var(--font-mono);font-size:11.5px;color:var(--muted);margin-top:4px;">${escHtml(srcText)}</div>
          <div class="model-caps" style="margin-top:6px;">${capChipsHtml(m)}</div>
        </div>
        <div class="item-actions">
          <button type="button" class="${vramBtnCls}" title="${escHtml(vramBtnTitle)}" ${loadDisabled ? 'disabled' : ''}>${vramBtnLabel}</button>
          <button type="button" class="${tuneBtnCls}" title="${escHtml(tuneBtnTitle)}" ${isTuned ? 'disabled' : ''}>${tuneBtnLabel}</button>
          <button type="button" class="btn btn-sm mod-edit">${ICONS.edit}<span>Editar</span></button>
          <button type="button" class="btn btn-sm btn-danger mod-del">${ICONS.trash}</button>
        </div>
      </div>
      <div class="mcp-edit-panel mod-edit-panel" style="display:none;">
        <div class="mod-hw-hint">${hwSummary}</div>
        <div class="form-grid" style="margin-top:0;">
          <div class="field"><label>${escHtml(ctxLabel)}</label><input type="number" step="256" min="${minCtx}" ${gm && gm.context_length > 0 ? `max="${gm.context_length}"` : ''} class="clean-input mod-ed-ctx" value="${escHtml(opts['ctx-size'] || '')}" placeholder="ej: ${gm && gm.context_length > 0 ? Math.min(8192, gm.context_length) : 8192}" /></div>
          <div class="field"><label>${escHtml(nglLabel)}</label><input type="number" step="1" min="${hasGpu ? -1 : 0}" ${!hasGpu ? 'max="0"' : ''} class="clean-input mod-ed-ngl" value="${escHtml(opts['n-gpu-layers'] || '')}" placeholder="${hasGpu ? (gm && gm.block_count > 0 ? `ej: ${gm.block_count}` : 'ej: -1') : '0'}" /></div>
          <div class="field"><label>temp (0.0–2.0)</label><input type="number" step="0.05" min="0" max="2" class="clean-input mod-ed-temp" value="${escHtml(opts['temp'] || '')}" placeholder="ej: 0.7" /></div>
          <div class="field"><label>${escHtml(thrLabel)}</label><input type="number" step="1" min="1" ${maxThr > 0 ? `max="${maxThr}"` : ''} class="clean-input mod-ed-thr" value="${escHtml(opts['threads'] || '')}" placeholder="ej: ${Math.max(1, Math.floor((maxThr || 8) / 2))}" /></div>
          <div class="field"><label>cache-type-k / v</label><select class="clean-select mod-ed-kv">${kvOptionsHtml}</select></div>
        </div>
        <div class="mod-ed-fit" style="display:none;"></div>
        <div class="mod-ed-warn" style="display:none;"></div>
        <div class="mod-ed-errors" style="display:none;"></div>
        <div style="display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-sm mod-ed-cancel">Cancelar</button>
          ${isLoaded ? '<button type="button" class="btn btn-sm mod-ed-save-reload" title="Guarda en models.ini y recarga el modelo en VRAM al instante">Guardar y recargar</button>' : ''}
          <button type="button" class="btn btn-sm btn-primary mod-ed-save">Guardar en models.ini</button>
        </div>
      </div>`;
    const vramBtn = card.querySelector('.mod-vram');
    vramBtn.onclick = async (e) => {
      if (vramBtn.disabled) return;
      if (isLoaded) await unloadModelVram(m.alias, e.currentTarget);
      else await loadModelVram(m.alias, e.currentTarget);
      await loadManagedModels();
      await refreshConfigOnly();
    };
    const tuneBtn = card.querySelector('.mod-tune');
    tuneBtn.onclick = async (e) => {
      if (tuneBtn.disabled) return;
      const b = e.currentTarget;
      b.disabled = true; b.innerHTML = `${ICONS.loader}<span>...</span>`;
      const r = await fetch('/api/models/tune', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ alias: m.alias, apply: true }),
      });
      const d = await r.json();
      b.disabled = false; b.textContent = 'Auto-tune';
      if (!r.ok) return showToast(d.error || 'No se pudo optimizar', 'err');
      showToast(`${m.alias} optimizado (${d.fit_status || 'OK'})`);
      loadManagedModels();
      refreshConfigOnly();
    };
    const panel = card.querySelector('.mod-edit-panel');
    const inCtx = card.querySelector('.mod-ed-ctx');
    const inNgl = card.querySelector('.mod-ed-ngl');
    const inTemp = card.querySelector('.mod-ed-temp');
    const inThr = card.querySelector('.mod-ed-thr');
    const inKv = card.querySelector('.mod-ed-kv');
    const fitBox = card.querySelector('.mod-ed-fit');
    const warnBox = card.querySelector('.mod-ed-warn');
    const errBox = card.querySelector('.mod-ed-errors');
    const saveBtn = card.querySelector('.mod-ed-save');
    const saveReloadBtn = card.querySelector('.mod-ed-save-reload');
    const runLiveValidation = () => {
      const res = evaluateModelEdit({
        ctx: inCtx.value.trim(),
        ngl: inNgl.value.trim(),
        temp: inTemp.value.trim(),
        thr: inThr.value.trim(),
        kv: inKv.value.trim(),
      }, lim, gm);
      inCtx.classList.toggle('input-invalid', Boolean(res.fieldErrors.ctx));
      inNgl.classList.toggle('input-invalid', Boolean(res.fieldErrors.ngl));
      inTemp.classList.toggle('input-invalid', Boolean(res.fieldErrors.temp));
      inThr.classList.toggle('input-invalid', Boolean(res.fieldErrors.thr));
      inKv.classList.toggle('input-invalid', Boolean(res.fieldErrors.kv));
      if (res.summary) {
        fitBox.style.display = 'block';
        fitBox.className = `mod-ed-fit ${res.status === 'error' ? 'err' : (res.status === 'warn' ? 'warn' : (res.status === 'ok' ? 'ok' : ''))}`;
        fitBox.textContent = res.summary;
      } else {
        fitBox.style.display = 'none';
      }
      warnBox.style.display = res.warnings.length ? 'block' : 'none';
      warnBox.textContent = res.warnings.join(' · ');
      errBox.style.display = res.errors.length ? 'block' : 'none';
      errBox.textContent = res.errors.join(' · ');
      saveBtn.disabled = res.errors.length > 0;
      if (saveReloadBtn) saveReloadBtn.disabled = res.errors.length > 0;
      return res.errors.length === 0;
    };
    for (const inp of [inCtx, inNgl, inTemp, inThr, inKv]) {
      inp.addEventListener('input', runLiveValidation);
      inp.addEventListener('change', runLiveValidation);
    }
    card.querySelector('.mod-edit').onclick = () => {
      const open = panel.style.display === 'none';
      panel.style.display = open ? 'flex' : 'none';
      if (open) runLiveValidation();
    };
    card.querySelector('.mod-ed-cancel').onclick = () => { panel.style.display = 'none'; };
    const submitModelEdit = async (reloadModel = false) => {
      if (!runLiveValidation()) return;
      const kv = inKv.value.trim();
      const options = {
        'ctx-size': inCtx.value.trim(),
        'n-gpu-layers': inNgl.value.trim(),
        'temp': inTemp.value.trim(),
        'threads': inThr.value.trim(),
        'cache-type-k': kv,
        'cache-type-v': kv,
      };
      if (reloadModel && saveReloadBtn) {
        saveReloadBtn.disabled = true;
        saveReloadBtn.innerHTML = `${ICONS.loader}<span>Recargando...</span>`;
      }
      const r = await fetch(`/api/models/${encodeURIComponent(m.alias)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ options, reload: reloadModel }),
      });
      const d = await r.json();
      if (reloadModel && saveReloadBtn) {
        saveReloadBtn.disabled = false;
        saveReloadBtn.textContent = 'Guardar y recargar';
      }
      if (!r.ok) return showToast(d.error || 'Error guardando preset', 'err');
      if (reloadModel && d.reloaded) {
        showToast(`${m.alias} actualizado y recargado en VRAM`, 'ok');
      } else if (Array.isArray(d.warnings) && d.warnings.length) {
        showToast(`Guardado con aviso: ${d.warnings[0]}`);
      } else {
        showToast(`Parámetros de ${m.alias} actualizados`);
      }
      loadManagedModels();
      refreshConfigOnly();
    };
    saveBtn.onclick = () => submitModelEdit(false);
    if (saveReloadBtn) saveReloadBtn.onclick = () => submitModelEdit(true);
    card.querySelector('.mod-del').onclick = async () => {
      if (!await uiConfirm(`¿Eliminar el preset «${m.alias}» de models.ini?`, { title: 'Eliminar preset', confirmLabel: 'Eliminar', danger: true })) return;
      card.style.opacity = '0.45';
      const r = await fetch(`/api/models/${encodeURIComponent(m.alias)}`, { method: 'DELETE' });
      const d = await r.json();
      if (!r.ok) {
        card.style.opacity = '1';
        return showToast(d.error || 'Error eliminando preset', 'err');
      }
      state.managedPresets = state.managedPresets.filter(x => x.alias !== m.alias);
      renderManagedModels();
      showToast(`Preset ${m.alias} eliminado`);
      loadManagedModels();
      refreshConfigOnly();
    };
    box.appendChild(card);
  }
}

function syncHfResetBtn() {
  const rst = $('hfResetSearchBtn');
  if (!rst) return;
  const searching = Boolean(state.hfSearchAbortCtrl);
  const hasQuery = Boolean(($('hfSearchInput')?.value || '').trim());
  const hasResults = Boolean($('hfSearchResults')?.children.length);
  rst.style.display = (searching || hasQuery || hasResults) ? 'inline-flex' : 'none';
  rst.textContent = searching ? 'Cancelar' : 'Limpiar';
  rst.title = searching ? 'Cancelar búsqueda en curso' : 'Resetear búsqueda y resultados';
}

function resetOrCancelHfSearch() {
  if (state.hfSearchAbortCtrl) {
    state.hfSearchAbortCtrl.abort();
    state.hfSearchAbortCtrl = null;
    $('hfSearchResults').innerHTML = '';
    $('hfSearchBtn').disabled = false;
    $('hfSearchBtn').textContent = 'Buscar';
    syncHfResetBtn();
    showToast('Búsqueda cancelada');
    return;
  }
  $('hfSearchInput').value = '';
  $('hfSearchResults').innerHTML = '';
  syncHfResetBtn();
  $('hfSearchInput').focus();
}

async function searchHfModels() {
  const q = $('hfSearchInput').value.trim();
  const trusted = $('hfTrustedChk').checked ? '1' : '0';
  const btn = $('hfSearchBtn');
  const box = $('hfSearchResults');
  if (state.hfSearchAbortCtrl) {
    state.hfSearchAbortCtrl.abort();
  }
  const ctrl = new AbortController();
  state.hfSearchAbortCtrl = ctrl;
  btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Buscando...</span>`;
  box.innerHTML = '';
  syncHfResetBtn();
  try {
    const r = await fetch(`/api/models/search?q=${encodeURIComponent(q)}&trusted=${trusted}&limit=10`, {
      signal: ctrl.signal,
    });
    const d = await r.json();
    if (!r.ok) { showToast(d.error || 'Error consultando Hugging Face', 'err'); return; }
    const results = d.results || [];
    if (!results.length) {
      box.innerHTML = '<div style="font-size:12.5px;color:var(--muted);">Sin resultados GGUF para esa búsqueda.</div>';
      return;
    }
    const existingRepos = new Set(
      (state.managedPresets || []).map(p => String(p.hf_repo || '').split(':')[0].trim().toLowerCase()).filter(Boolean)
    );
    for (const item of results) {
      const already = Boolean(item.already_added) || existingRepos.has(String(item.repo_id || '').toLowerCase());
      const row = document.createElement('div');
      row.className = 'priv-row';
      row.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div style="font-size:13px;font-weight:600;display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span>${escHtml(item.repo_id)}</span>
            ${item.trusted ? '<span class="tag-soft ok">Verificado</span>' : ''}
            ${item.profile ? `<span class="tag-soft">${escHtml(item.profile)}</span>` : ''}
            ${already ? `<span class="tag-soft ok">Ya añadido${item.existing_alias ? ` (${escHtml(item.existing_alias)})` : ''}</span>` : ''}
          </div>
          <div style="font-size:11px;color:var(--muted);margin-top:2px;">${Number(item.downloads || 0).toLocaleString()} descargas · ${Number(item.likes || 0).toLocaleString()} likes</div>
        </div>
        <button type="button" class="btn btn-sm ${already ? 'mod-vram-disabled' : 'btn-primary'} hf-add-btn" ${already ? 'disabled title="Este modelo ya está añadido"' : ''}>${already ? 'Ya añadido' : 'Añadir'}</button>`;
      const addBtn = row.querySelector('.hf-add-btn');
      addBtn.onclick = async (e) => {
        const b = e.currentTarget;
        if (b.disabled) return;
        b.disabled = true; b.innerHTML = `${ICONS.loader}<span>Añadiendo...</span>`;
        const res = await fetch('/api/models/add', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hf_repo: item.repo_id, alias: item.suggested_alias, auto_tune: true }),
        });
        const data = await res.json();
        if (!res.ok) {
          b.disabled = false; b.textContent = 'Añadir';
          return showToast(data.error || 'Error añadiendo modelo', 'err');
        }
        b.disabled = true;
        b.className = 'btn btn-sm mod-vram-disabled hf-add-btn';
        b.textContent = 'Ya añadido';
        const fit = data.tuning?.fit_status ? ` (${data.tuning.fit_status})` : '';
        showToast(`Preset ${data.preset.name} añadido${fit}`);
        loadManagedModels();
        refreshConfigOnly();
      };
      box.appendChild(row);
    }
  } catch (err) {
    if (err && err.name === 'AbortError') return;
    showToast('Error consultando Hugging Face', 'err');
  } finally {
    if (state.hfSearchAbortCtrl === ctrl) state.hfSearchAbortCtrl = null;
    btn.disabled = false; btn.textContent = 'Buscar';
    syncHfResetBtn();
  }
}

$('hfSearchBtn').onclick = searchHfModels;
if ($('hfResetSearchBtn')) $('hfResetSearchBtn').onclick = resetOrCancelHfSearch;
$('hfSearchInput').addEventListener('input', syncHfResetBtn);
$('hfSearchInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); searchHfModels(); }
  else if (e.key === 'Escape') { e.preventDefault(); resetOrCancelHfSearch(); }
});
$('refreshModelsViewBtn').onclick = () => { loadManagedModels(); refreshConfigOnly(); };
$('addManualModelBtn').onclick = async () => {
  const spec = $('manualModelSpec').value.trim();
  const alias = $('manualModelAlias').value.trim();
  const auto_tune = $('manualAutoTuneChk').checked;
  if (!spec) return showToast('Indica un repositorio HF o una ruta .gguf', 'err');
  const isLocal = spec.startsWith('/') || spec.startsWith('~') || spec.endsWith('.gguf');
  const btn = $('addManualModelBtn');
  btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Añadiendo...</span>`;
  try {
    const r = await fetch('/api/models/add', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(isLocal ? { model_path: spec, alias, auto_tune } : { hf_repo: spec, alias, auto_tune }),
    });
    const d = await r.json();
    if (!r.ok) return showToast(d.error || 'Error añadiendo preset', 'err');
    $('manualModelSpec').value = ''; $('manualModelAlias').value = '';
    showToast(`Preset ${d.preset.name} añadido`);
    loadManagedModels();
    refreshConfigOnly();
  } finally {
    btn.disabled = false; btn.textContent = 'Añadir preset';
  }
};

async function loadSystemHealth() {
  const chkBoxPre = $('healthChecksList');
  if (chkBoxPre && !chkBoxPre.children.length) {
    chkBoxPre.innerHTML = `<div class="skeleton-card"><div class="skeleton-line w-40"></div><div class="skeleton-line w-75"></div><div class="skeleton-line w-55"></div></div>`;
  }
  try {
    const r = await fetch('/api/system/health?lines=80');
    if (!r.ok) return;
    const d = await r.json();
    const chkBox = $('healthChecksList');
    chkBox.innerHTML = '';
    for (const c of (d.checks || [])) {
      const cls = c.status === 'ok' ? 'loaded' : (c.status === 'warn' ? 'warn' : (c.status === 'error' ? 'err' : ''));
      const row = document.createElement('div');
      row.className = 'health-check-row';
      row.innerHTML = `<span class="status-dot ${cls}"></span><strong style="min-width:120px;font-size:12px;">${escHtml(c.name)}</strong><span>${escHtml(c.message)}</span>`;
      chkBox.appendChild(row);
    }
    const rag = d.rag || {};
    $('healthRagSummary').textContent = `RAG: ${rag.chunks_total || 0} fragmentos (${rag.mode || 'fts5_bm25'})`;
    const slots = d.slots || [];
    $('healthSlotsList').innerHTML = slots.length
      ? slots.map((s, idx) => `<div>Slot #${s.id ?? idx}: <strong>${s.is_processing ? 'Procesando' : 'Libre'}</strong> · ctx ${s.n_ctx || '-'}</div>`).join('')
      : '<div style="color:var(--muted);">Sin slots activos reportados por llama-server ahora mismo.</div>';
    $('healthLogPath').textContent = d.log_path || 'Sin archivo de log';
    $('healthLogBox').textContent = (d.logs && d.logs.length) ? d.logs.join('\n') : 'No hay líneas recientes de log disponibles.';
  } catch (_) {}
}
$('refreshHealthBtn').onclick = () => { loadSystemHealth(); showToast('Diagnóstico actualizado'); };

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
        ? `Disponible <strong>v${escHtml(d.latest_version)}</strong>${d.release_url ? ` (<a href="${escHtml(d.release_url)}" target="_blank" rel="noopener">ver release</a>)` : ''}${escHtml(sshNote)}`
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

// ── Central Server Console (Dashboard, Scope Ribbons, Projects & Conversations) ─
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
  syncCentralNavCounts();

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
        <select class="clean-select scope-ribbon-select">${usersOpts}</select>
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
    if (!r.ok) return showToast('No se pudo cambiar de usuario', 'err');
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
    const reps = (state.history || []).filter(r => !q || String(r.topic || '').toLowerCase().includes(q));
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
          <button type="button" class="btn btn-sm btn-danger cm-del-btn">${ICONS.trash}</button>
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

// Central Server Console bindings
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
    await fetch('/api/nodes/sync-now', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
    showToast('Sincronización de nodos lanzada', 'ok');
    loadCentralOverview();
    loadNodes();
  };
}
if ($('cdOpenChatBtn')) {
  $('cdOpenChatBtn').onclick = () => resetToEmptyState({ keepProject: false });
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
