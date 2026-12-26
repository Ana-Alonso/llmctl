// ── SPA Route Persistence (Hot Reload), Node Model Identification & Download Progress ──
const ALLOWED_SPA_VIEWS = new Set([
  'chat',
  'central',
  'conversations',
  'account',
  'models',
  'scheduled',
  'notifications',
  'mcps',
  'project',
  'memory',
  'privacy',
  'nodes',
  'health',
]);

const SPA_ROUTE_STORAGE_KEY = 'llmctl_last_route';

function serializeRouteHash(view, opts = {}) {
  const safeView = ALLOWED_SPA_VIEWS.has(view) ? view : 'chat';
  if (safeView === 'chat' && opts && opts.convId) {
    return `#/chat/${encodeURIComponent(String(opts.convId))}`;
  }
  if (safeView === 'project' && opts && opts.projectId) {
    return `#/project/${encodeURIComponent(String(opts.projectId))}`;
  }
  return `#/${safeView}`;
}

function parseRouteHash(rawHash) {
  const cleaned = String(rawHash || '').trim().replace(/^#\/?/, '');
  if (!cleaned) return null;
  const parts = cleaned.split('/').filter(Boolean);
  if (!parts.length) return null;
  const view = parts[0];
  if (!ALLOWED_SPA_VIEWS.has(view)) return null;
  const subId = parts[1] ? decodeURIComponent(parts[1]) : '';
  return {
    view,
    convId: view === 'chat' ? subId : '',
    projectId: view === 'project' ? subId : '',
  };
}

function persistRouteState(view, opts = {}) {
  const hash = serializeRouteHash(view, opts);
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.setItem(SPA_ROUTE_STORAGE_KEY, hash);
    }
  } catch (_) {}
  try {
    if (typeof window !== 'undefined' && window.location) {
      if (window.location.hash !== hash) {
        if (window.history && typeof window.history.replaceState === 'function') {
          window.history.replaceState(null, '', hash);
        } else {
          window.location.hash = hash;
        }
      }
    }
  } catch (_) {}
  return hash;
}

function readPersistedRoute() {
  try {
    if (typeof window !== 'undefined' && window.location && window.location.hash) {
      const fromHash = parseRouteHash(window.location.hash);
      if (fromHash) return fromHash;
    }
  } catch (_) {}
  try {
    if (typeof sessionStorage !== 'undefined') {
      const saved = sessionStorage.getItem(SPA_ROUTE_STORAGE_KEY);
      if (saved) return parseRouteHash(saved);
    }
  } catch (_) {}
  return null;
}

function formatModelNodeLabel(modelOrRef, nodeMeta = null) {
  if (!modelOrRef) return 'Sin modelos';
  if (typeof modelOrRef === 'string') {
    const raw = modelOrRef.trim();
    const atIdx = raw.lastIndexOf('@');
    const base = atIdx > 0 ? raw.slice(0, atIdx) : raw;
    const slug = atIdx > 0 ? raw.slice(atIdx + 1) : '';
    if (nodeMeta) {
      const nodeLabel = nodeMeta.name || nodeMeta.slug || slug || 'nodo';
      const st = nodeMeta.last_status === 'online' ? 'online' : 'offline';
      return `${base} · Nodo ${nodeLabel} (${st})`;
    }
    return slug ? `${base} · Nodo ${slug}` : base;
  }
  const alias = String(modelOrRef.alias || '').trim();
  const atIdx = alias.lastIndexOf('@');
  const base = atIdx > 0 ? alias.slice(0, atIdx) : alias;
  if (modelOrRef.is_central_server) {
    return `${base} · Servidor central`;
  }
  if (modelOrRef.is_hybrid_node) {
    const nodeLabel =
      modelOrRef.node_name ||
      (nodeMeta && nodeMeta.name) ||
      modelOrRef.node_slug ||
      (atIdx > 0 ? alias.slice(atIdx + 1) : 'nodo');
    const st =
      (nodeMeta && nodeMeta.last_status) ||
      modelOrRef.node_status ||
      'online';
    return `${base} · Nodo ${nodeLabel} (${st === 'offline' ? 'offline' : 'online'})`;
  }
  return alias;
}

function formatDownloadBytes(bytes) {
  const n = Number(bytes || 0);
  if (!Number.isFinite(n) || n <= 0) return '0 B';
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(2)} GiB`;
  if (n >= 1024 ** 2) return `${(n / 1024 ** 2).toFixed(1)} MiB`;
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KiB`;
  return `${Math.round(n)} B`;
}

function formatDownloadEta(etaSeconds) {
  const s = Number(etaSeconds);
  if (!Number.isFinite(s) || s < 0) return '';
  if (s < 60) return `~${Math.max(1, Math.round(s))}s`;
  const mins = Math.floor(s / 60);
  const remS = Math.round(s % 60);
  if (mins < 60) return remS > 0 ? `~${mins}m ${remS}s` : `~${mins}m`;
  const hrs = Math.floor(mins / 60);
  const remM = mins % 60;
  return remM > 0 ? `~${hrs}h ${remM}m` : `~${hrs}h`;
}

function formatDownloadSummary(dl) {
  if (!dl || !dl.downloading) return null;
  const pct = dl.pct != null && Number.isFinite(Number(dl.pct))
    ? Math.max(0, Math.min(99.9, Number(dl.pct)))
    : null;
  const badge = pct != null ? `Descargando · ${Math.round(pct)}%` : 'Descargando...';
  const parts = [];
  if (dl.downloaded_bytes != null && dl.total_bytes != null && dl.total_bytes > 0) {
    parts.push(`${formatDownloadBytes(dl.downloaded_bytes)} / ${formatDownloadBytes(dl.total_bytes)}`);
  } else if (dl.downloaded_bytes != null) {
    parts.push(`${formatDownloadBytes(dl.downloaded_bytes)} descargados`);
  }
  if (dl.remaining_bytes != null && dl.remaining_bytes > 0) {
    const eta = formatDownloadEta(dl.eta_seconds);
    parts.push(
      eta
        ? `quedan ${formatDownloadBytes(dl.remaining_bytes)} (${eta})`
        : `quedan ${formatDownloadBytes(dl.remaining_bytes)}`,
    );
  }
  if (dl.speed_bps != null && dl.speed_bps > 1024) {
    parts.push(`${formatDownloadBytes(dl.speed_bps)}/s`);
  }
  return {
    badge,
    detail: parts.join(' · '),
    pct: pct != null ? pct : 15,
    indeterminate: pct == null,
  };
}
