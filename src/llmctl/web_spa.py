"""Self-contained light/dark studio SPA frontend & SVG logo for `llmctl web` (zero build / zero deps)."""

from __future__ import annotations

FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    "<defs>"
    '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0%" stop-color="#151b2e"/>'
    '<stop offset="100%" stop-color="#0b0e17"/>'
    "</linearGradient>"
    '<linearGradient id="hex" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0%" stop-color="#818cf8"/>'
    '<stop offset="52%" stop-color="#3b82f6"/>'
    '<stop offset="100%" stop-color="#22d3ee"/>'
    "</linearGradient>"
    "</defs>"
    '<rect x="2" y="2" width="60" height="60" rx="16" fill="url(#bg)" '
    'stroke="#60a5fa" stroke-opacity="0.38" stroke-width="2"/>'
    '<polygon points="32,11 50,21.5 50,42.5 32,53 14,42.5 14,21.5" '
    'fill="none" stroke="url(#hex)" stroke-width="3.2" stroke-linejoin="round"/>'
    '<path d="M32 11v13M50 21.5l-11 6.5M14 21.5l11 6.5M32 53V40M50 42.5L39 36M14 42.5L25 36" '
    'stroke="url(#hex)" stroke-width="2.2" stroke-linecap="round" opacity="0.85"/>'
    '<circle cx="32" cy="32" r="7.2" fill="url(#hex)"/>'
    '<circle cx="32" cy="32" r="3" fill="#f8fafc"/>'
    "</svg>"
)

SPA_HTML = r"""<!DOCTYPE html>
<html lang="es" data-theme="dark">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>llmctl</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg" />
<script>
(function(){
  try {
    var saved = localStorage.getItem('llmctl_theme');
    var pref = (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', saved === 'light' || saved === 'dark' ? saved : pref);
  } catch (_) {}
})();
</script>
<style>
  :root {
    --bg: #0b0d12;
    --bg-elev: #111520;
    --bg-surface: #171c29;
    --bg-hover: #1f2638;
    --bg-active: #273047;
    --bg-pop: #141926;
    --bg-glass: rgba(11, 13, 18, 0.78);
    --bg-footer: rgba(0, 0, 0, 0.22);
    --bg-overlay: rgba(8, 10, 16, 0.94);
    --surface-tint: rgba(255, 255, 255, 0.045);
    --surface-tint-strong: rgba(255, 255, 255, 0.08);
    --scroll-thumb: rgba(255, 255, 255, 0.12);
    --border: rgba(255, 255, 255, 0.08);
    --border-strong: rgba(255, 255, 255, 0.16);
    --text: #f3f5fa;
    --text-body: #e2e7f2;
    --text-soft: #b3bdd2;
    --muted: #7c87a0;
    --heading-accent: #dbeafe;
    --accent: #60a5fa;
    --accent-solid: #3b82f6;
    --accent-hover: #2563eb;
    --accent-2: #818cf8;
    --accent-bg: rgba(59, 130, 246, 0.14);
    --ok: #34d399;
    --ok-bg: rgba(52, 211, 153, 0.13);
    --warn: #fbbf24;
    --warn-bg: rgba(251, 191, 36, 0.13);
    --warn-text: #fde68a;
    --err: #f87171;
    --err-bg: rgba(248, 113, 113, 0.13);
    --err-text: #fecaca;
    --code-bg: #0c101a;
    --code-inline-bg: rgba(255, 255, 255, 0.07);
    --send-bg: #f3f5fa;
    --send-fg: #0b0d12;
    --send-bg-hover: #ffffff;
    --brand-grad: linear-gradient(145deg, #1b2440, #0f1320);
    --shadow-composer: 0 12px 36px rgba(0, 0, 0, 0.42);
    --shadow-composer-focus: 0 14px 40px rgba(0, 0, 0, 0.52), 0 0 0 3px rgba(59, 130, 246, 0.12);
    --shadow-pop: 0 20px 50px rgba(0, 0, 0, 0.65);
    --shadow-toast: 0 12px 32px rgba(0, 0, 0, 0.55);
    --bg-glow-1: rgba(59, 130, 246, 0.12);
    --bg-glow-2: rgba(129, 140, 248, 0.08);
    --drag-bg: #1a2133;
    --ease: cubic-bezier(0.16, 1, 0.3, 1);
    --radius-lg: 20px;
    --radius-md: 12px;
    --font-sans: "Plus Jakarta Sans", "SF Pro Display", "Segoe UI Variable", ui-sans-serif, system-ui, -apple-system, sans-serif;
    --font-mono: "JetBrains Mono", "Fira Code", ui-monospace, SFMono-Regular, Menlo, monospace;
  }

  html[data-theme="light"] {
    --bg: #f5f7fc;
    --bg-elev: #ffffff;
    --bg-surface: #ffffff;
    --bg-hover: #eef2fa;
    --bg-active: #e2eaf8;
    --bg-pop: #ffffff;
    --bg-glass: rgba(245, 247, 252, 0.84);
    --bg-footer: rgba(15, 23, 42, 0.025);
    --bg-overlay: rgba(241, 245, 252, 0.94);
    --surface-tint: rgba(15, 23, 42, 0.04);
    --surface-tint-strong: rgba(15, 23, 42, 0.08);
    --scroll-thumb: rgba(15, 23, 42, 0.16);
    --border: rgba(15, 23, 42, 0.09);
    --border-strong: rgba(15, 23, 42, 0.17);
    --text: #0f172a;
    --text-body: #1e293b;
    --text-soft: #475569;
    --muted: #64748b;
    --heading-accent: #1d4ed8;
    --accent: #2563eb;
    --accent-solid: #2563eb;
    --accent-hover: #1d4ed8;
    --accent-2: #4f46e5;
    --accent-bg: rgba(37, 99, 235, 0.10);
    --ok: #059669;
    --ok-bg: rgba(5, 150, 105, 0.11);
    --warn: #d97706;
    --warn-bg: rgba(217, 119, 6, 0.11);
    --warn-text: #92400e;
    --err: #dc2626;
    --err-bg: rgba(220, 38, 38, 0.09);
    --err-text: #991b1b;
    --code-bg: #f1f5f9;
    --code-inline-bg: rgba(15, 23, 42, 0.06);
    --send-bg: #0f172a;
    --send-fg: #ffffff;
    --send-bg-hover: #1e293b;
    --brand-grad: linear-gradient(145deg, #eff6ff, #e0e7ff);
    --shadow-composer: 0 10px 28px rgba(15, 23, 42, 0.08);
    --shadow-composer-focus: 0 12px 34px rgba(37, 99, 235, 0.12), 0 0 0 3px rgba(37, 99, 235, 0.10);
    --shadow-pop: 0 18px 44px rgba(15, 23, 42, 0.14);
    --shadow-toast: 0 10px 28px rgba(15, 23, 42, 0.14);
    --bg-glow-1: rgba(37, 99, 235, 0.07);
    --bg-glow-2: rgba(79, 70, 229, 0.06);
    --drag-bg: #eff6ff;
  }

  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; }
  body {
    font-family: var(--font-sans);
    color: var(--text);
    background:
      radial-gradient(62% 45% at 58% -8%, var(--bg-glow-1), transparent 72%),
      radial-gradient(40% 35% at 15% 105%, var(--bg-glow-2), transparent 70%),
      var(--bg);
    display: flex;
    overflow: hidden;
    -webkit-font-smoothing: antialiased;
    transition: background-color .24s var(--ease), color .2s ease;
  }

  svg.ic { width: 16px; height: 16px; stroke: currentColor; fill: none; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; flex-shrink: 0; }
  svg.ic-sm { width: 13px; height: 13px; }
  button { font-family: inherit; }
  button:active:not(:disabled) { transform: scale(0.975); }

  /* Sidebar */
  aside {
    width: 286px;
    flex-shrink: 0;
    background: var(--bg-elev);
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    height: 100dvh;
    transition: width .28s var(--ease), transform .28s var(--ease), opacity .22s ease;
    overflow: hidden;
  }
  aside.collapsed { width: 0; border-right: none; opacity: 0; pointer-events: none; }
  .sb-backdrop {
    display: none; position: fixed; inset: 0; z-index: 45;
    background: rgba(0, 0, 0, 0.58); backdrop-filter: blur(2px);
    animation: fadeIn .2s ease;
  }
  .sb-backdrop.open { display: block; }

  .sb-top { padding: 15px 14px 10px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .brand { display: flex; align-items: center; gap: 9px; font-weight: 600; font-size: 14px; letter-spacing: -0.01em; }
  .brand-mark {
    width: 28px; height: 28px; border-radius: 9px;
    background: var(--brand-grad);
    border: 1px solid rgba(96, 165, 250, 0.36);
    display: grid; place-items: center; color: var(--accent);
    box-shadow: 0 2px 10px rgba(59, 130, 246, 0.14);
    transition: transform .22s var(--ease), box-shadow .22s ease;
  }
  .brand:hover .brand-mark { transform: rotate(8deg) scale(1.04); }
  .icon-btn {
    width: 30px; height: 30px; border-radius: 8px; border: 1px solid transparent;
    background: transparent; color: var(--muted); cursor: pointer; display: grid; place-items: center;
    transition: background .16s ease, color .16s ease, border-color .16s ease, transform .14s var(--ease);
  }
  .icon-btn:hover { background: var(--bg-hover); color: var(--text); border-color: var(--border); }

  .sb-nav { padding: 0 12px 10px; display: flex; flex-direction: column; gap: 3px; }
  .nav-btn {
    width: 100%; padding: 8.5px 11px; border-radius: 10px; border: 1px solid transparent;
    background: transparent; color: var(--text-soft); font-size: 13px; font-weight: 500;
    cursor: pointer; display: flex; align-items: center; justify-content: space-between; gap: 8px;
    transition: background .16s ease, color .16s ease, border-color .16s ease, transform .14s var(--ease);
  }
  .nav-btn-left { display: flex; align-items: center; gap: 9px; }
  .nav-btn:hover { background: var(--bg-surface); color: var(--text); }
  .nav-btn.active { background: var(--bg-surface); color: var(--text); border-color: var(--border-strong); }

  .sb-scroll { flex: 1; overflow-y: auto; padding: 6px 12px 12px; display: flex; flex-direction: column; gap: 16px; }
  .sb-scroll::-webkit-scrollbar, .feed::-webkit-scrollbar, .view-scroll::-webkit-scrollbar { width: 6px; }
  .sb-scroll::-webkit-scrollbar-thumb, .feed::-webkit-scrollbar-thumb, .view-scroll::-webkit-scrollbar-thumb {
    background: var(--scroll-thumb); border-radius: 99px;
  }

  .sb-section-title {
    font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em;
    color: var(--muted); padding: 0 6px; margin-bottom: 6px;
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
  }
  .sb-section-toggle {
    background: none; border: none; color: inherit; font: inherit; letter-spacing: inherit;
    text-transform: inherit; padding: 2px 0; cursor: pointer; display: inline-flex; align-items: center; gap: 5px;
    transition: color .14s ease;
  }
  .sb-section-toggle:hover { color: var(--text-soft); }
  .sb-chev { transition: transform .18s var(--ease); }
  .sb-section-toggle.collapsed .sb-chev { transform: rotate(-90deg); }
  .sb-section-body.collapsed { display: none; }
  .sb-more-row { display: flex; align-items: center; gap: 6px; margin-top: 4px; }
  .sb-more-btn {
    flex: 1; background: var(--surface-tint); border: 1px solid var(--border); color: var(--text-soft);
    border-radius: 8px; padding: 5px 8px; font-size: 11.5px; cursor: pointer; text-align: center;
    transition: background .14s ease, color .14s ease, border-color .14s ease;
  }
  .sb-more-btn:hover { background: var(--bg-surface); color: var(--text); border-color: var(--border-strong); }
  .sb-section-actions { display: flex; align-items: center; gap: 4px; }
  .sb-mini-btn {
    width: 22px; height: 22px; border-radius: 6px; border: 1px solid transparent;
    background: transparent; color: var(--muted); cursor: pointer; display: grid; place-items: center;
    transition: background .14s ease, color .14s ease, border-color .14s ease;
  }
  .sb-mini-btn:hover, .sb-mini-btn.active { background: var(--bg-surface); color: var(--text); border-color: var(--border); }
  .collapsible-filter {
    max-height: 0; opacity: 0; overflow: hidden; margin-bottom: 0;
    transition: max-height .22s var(--ease), opacity .18s ease, margin-bottom .2s ease;
  }
  .collapsible-filter.open { max-height: 46px; opacity: 1; margin-bottom: 7px; }
  .count-pill {
    font-family: var(--font-mono); font-size: 10px; padding: 1px 6px; border-radius: 99px;
    background: var(--surface-tint); color: var(--text-soft);
  }
  .count-pill.ok { background: var(--ok-bg); color: var(--ok); }
  .notif-dot {
    width: 7px; height: 7px; border-radius: 50%; background: var(--accent-solid);
    display: none; box-shadow: 0 0 8px rgba(59, 130, 246, 0.8);
  }
  .notif-dot.show { display: inline-block; animation: pulseDot 1.6s ease-in-out infinite; }

  .model-list { display: flex; flex-direction: column; gap: 4px; }
  .model-row {
    width: 100%; text-align: left; padding: 8px 10px; border-radius: 10px;
    border: 1px solid transparent; background: transparent; color: var(--text);
    cursor: pointer; display: flex; flex-direction: column; gap: 5px;
    transition: background .16s ease, border-color .16s ease, opacity .16s ease, transform .14s var(--ease);
  }
  .model-row:hover { background: var(--bg-surface); border-color: var(--border); }
  .model-row.active { background: var(--bg-surface); border-color: rgba(110, 168, 254, 0.38); }
  .model-row.locked { opacity: 0.42; }
  .model-row-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
  .model-name-wrap { display: flex; align-items: center; gap: 7px; min-width: 0; }
  .status-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; background: var(--muted); opacity: 0.55; transition: background .25s ease, box-shadow .25s ease, opacity .25s ease; }
  .status-dot.loaded { background: var(--ok); opacity: 1; box-shadow: 0 0 8px rgba(52, 211, 153, 0.55); }
  .status-dot.warn { background: var(--warn); opacity: 1; box-shadow: 0 0 8px rgba(251, 191, 36, 0.55); }
  .status-dot.err { background: var(--err); opacity: 1; box-shadow: 0 0 8px rgba(248, 113, 113, 0.5); }
  .status-dot.pulse { animation: pulseDot 1.6s ease-in-out infinite; }
  .model-row-right { display: flex; align-items: center; gap: 5px; flex-shrink: 0; }
  .vram-head {
    padding: 8px 10px 10px; border-bottom: 1px solid var(--border); margin-bottom: 6px;
    display: flex; flex-direction: column; gap: 6px;
  }
  .vram-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 11.5px; color: var(--text-soft); }
  .vram-gpu { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 215px; font-weight: 500; }
  .vram-bar { height: 6px; border-radius: 99px; background: var(--surface-tint-strong); overflow: hidden; }
  .vram-fill { height: 100%; border-radius: 99px; background: linear-gradient(90deg, var(--ok), var(--accent-solid)); transition: width .42s var(--ease); }
  .vram-fill.high { background: linear-gradient(90deg, var(--warn), var(--err)); }
  .vram-fill.loading { background: linear-gradient(90deg, var(--accent-solid), var(--ok), var(--accent-2)); background-size: 200% 100%; animation: shimmerBar 1.4s linear infinite; }
  .vram-sub { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 11px; color: var(--muted); font-family: var(--font-mono); }
  .vram-live-pill {
    display: none; align-items: center; gap: 6px; height: 30px; padding: 0 10px; border-radius: 99px;
    background: var(--bg-surface); border: 1px solid var(--border); color: var(--text-soft);
    font-family: var(--font-mono); font-size: 11px; cursor: pointer;
    transition: background .16s ease, border-color .16s ease, color .16s ease;
  }
  .vram-live-pill.show { display: inline-flex; }
  .vram-live-pill:hover { background: var(--bg-hover); border-color: var(--border-strong); color: var(--text); }
  .vram-live-pill.busy { border-color: rgba(52, 211, 153, 0.35); }
  .vram-btn {
    border: 1px solid var(--border-strong); background: var(--surface-tint); color: var(--text-soft);
    border-radius: 7px; padding: 2.5px 8px; font-size: 11px; font-weight: 500; cursor: pointer;
    display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0;
    transition: background .16s ease, color .16s ease, border-color .16s ease, transform .14s var(--ease);
  }
  .vram-btn:hover:not(:disabled) { background: var(--bg-hover); color: var(--text); }
  .vram-btn.load { color: var(--ok); border-color: rgba(52,211,153,0.3); background: var(--ok-bg); }
  .vram-btn.load:hover:not(:disabled) { background: rgba(52,211,153,0.22); }
  .vram-btn.unload { color: var(--warn); border-color: rgba(251,191,36,0.3); background: var(--warn-bg); }
  .vram-btn.unload:hover:not(:disabled) { background: rgba(251,191,36,0.22); }
  .vram-btn:disabled { opacity: 0.45; cursor: wait; }
  .model-alias { font-size: 12.5px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .ctx-tag { font-family: var(--font-mono); font-size: 10px; color: var(--muted); flex-shrink: 0; }
  .model-caps { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
  .cap-mini {
    display: inline-flex; align-items: center; gap: 3px; font-size: 10px; padding: 1.5px 6px;
    border-radius: 6px; background: var(--surface-tint); color: var(--text-soft);
    border: 1px solid var(--border);
  }
  .cap-mini.off { color: var(--muted); opacity: 0.45; background: transparent; border-color: transparent; text-decoration: line-through; }
  .cap-mini.meta { color: var(--accent); background: var(--accent-bg); border-color: rgba(96, 165, 250, 0.22); font-family: var(--font-mono); }
  .cap-mini.code { color: var(--accent-2); background: rgba(129, 140, 248, 0.12); border-color: rgba(129, 140, 248, 0.24); }

  .search-wrap { position: relative; margin-bottom: 6px; }
  .search-wrap svg { position: absolute; left: 9px; top: 50%; transform: translateY(-50%); color: var(--muted); pointer-events: none; }
  .search-box {
    width: 100%; background: var(--bg-surface); border: 1px solid var(--border); color: var(--text);
    border-radius: 9px; padding: 7px 10px 7px 30px; font-size: 12px; outline: none; transition: border-color .16s ease;
  }
  .search-box:focus { border-color: var(--border-strong); }

  .history-list { display: flex; flex-direction: column; gap: 3px; }
  .history-item {
    padding: 7.5px 9px; border-radius: 9px; cursor: pointer; border: 1px solid transparent;
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    transition: background .15s ease, border-color .15s ease;
  }
  .history-item:hover { background: var(--bg-surface); border-color: var(--border); }
  .history-item.active { background: var(--bg-surface); border-color: rgba(110, 168, 254, 0.35); }
  .history-body { min-width: 0; flex: 1; }
  .history-title { font-size: 12.5px; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .history-meta { font-size: 10.5px; color: var(--muted); margin-top: 2px; font-variant-numeric: tabular-nums; }
  .history-del {
    opacity: 0; width: 22px; height: 22px; border-radius: 6px; border: none; background: transparent;
    color: var(--muted); cursor: pointer; display: grid; place-items: center; flex-shrink: 0;
    transition: opacity .14s ease, background .14s ease, color .14s ease;
  }
  .history-item:hover .history-del, .history-del:focus { opacity: 1; }
  .history-del:hover { background: var(--err-bg); color: var(--err); }

  .sb-footer {
    border-top: 1px solid var(--border); padding: 11px 14px; font-size: 11.5px; color: var(--muted);
    display: flex; flex-direction: column; gap: 5px; background: var(--bg-footer);
  }
  .sb-server-line { display: flex; align-items: center; gap: 7px; }
  .sb-server-line code { font-family: var(--font-mono); font-size: 11px; color: var(--text-soft); }
  .sb-footer a { color: var(--muted); text-decoration: none; display: inline-flex; align-items: center; gap: 4px; font-size: 11px; transition: color .14s ease; }
  .sb-footer a:hover { color: var(--accent); }

  /* Main Stage & Views */
  main { flex: 1; display: flex; flex-direction: column; height: 100dvh; min-width: 0; position: relative; }
  .topbar {
    height: 52px; padding: 0 18px; display: flex; align-items: center; justify-content: space-between;
    border-bottom: 1px solid transparent; flex-shrink: 0; transition: border-color .2s ease, background .2s ease;
  }
  main:not(.empty-state) .topbar, main.subview .topbar {
    border-bottom-color: var(--border); background: var(--bg-glass); backdrop-filter: blur(12px);
  }
  .topbar-left, .topbar-right { display: flex; align-items: center; gap: 10px; }
  .mode-indicator {
    display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 500;
    color: var(--text-soft); padding: 4px 10px; border-radius: 99px;
    background: var(--bg-surface); border: 1px solid var(--border);
    transition: background .2s ease, color .2s ease, border-color .2s ease;
  }
  .mode-indicator.dr-on { color: var(--accent); background: var(--accent-bg); border-color: rgba(110,168,254,0.34); }
  .mode-indicator.temp-on { color: var(--warn); background: var(--warn-bg); border: 1px dashed rgba(251,191,36,0.52); }
  .temp-btn {
    height: 30px; padding: 0 10px; border-radius: 99px; border: 1px dashed var(--border-strong);
    background: transparent; color: var(--text-soft); font-size: 12px; font-weight: 500;
    cursor: pointer; display: inline-flex; align-items: center; gap: 6px; transition: .16s var(--ease);
  }
  .temp-btn:hover { background: var(--bg-surface); color: var(--text); }
  .temp-btn.active { border-color: rgba(251,191,36,0.65); background: var(--warn-bg); color: var(--warn); }

  .view-panel { display: none; flex: 1; flex-direction: column; min-height: 0; animation: viewIn .28s var(--ease); }
  .view-panel.active { display: flex; }

  main.empty-state #chatView { justify-content: center; padding-bottom: 6vh; }

  .feed { flex: 1; overflow-y: auto; padding: 24px 24px 12px; width: 100%; max-width: 860px; margin: 0 auto; scroll-behavior: smooth; }
  main.empty-state .feed { flex: 0 0 auto; overflow: visible; padding: 0 24px 18px; }

  .hero { text-align: center; animation: fadeUp .42s var(--ease); min-height: 54px; display: flex; align-items: center; justify-content: center; }
  .hero h1 { font-size: clamp(26px, 3.6vw, 40px); font-weight: 500; letter-spacing: -0.03em; margin: 0; display: inline-flex; align-items: center; gap: 2px; }
  .type-caret {
    display: inline-block; width: 2.5px; height: 0.92em; background: var(--accent);
    border-radius: 2px; margin-left: 2px; animation: caretBlink .85s steps(1) infinite;
  }

  /* Messages & Streaming continuity */
  .msg { margin-bottom: 18px; line-height: 1.66; animation: msgIn .32s var(--ease); }
  .msg-user-wrap { display: flex; flex-direction: column; align-items: flex-end; margin-bottom: 18px; animation: msgIn .28s var(--ease); }
  .msg-user-wrap .msg.user { margin-bottom: 0; }
  .msg.user {
    background: var(--bg-surface); border: 1px solid var(--border);
    padding: 12px 16px; border-radius: 18px 18px 6px 18px; max-width: 78%; margin-left: auto;
    font-size: 14.5px; white-space: pre-wrap; box-shadow: 0 2px 10px rgba(0,0,0,0.06);
    transition: border-color .18s ease, background-color .2s ease;
  }
  .msg-actions {
    display: flex; align-items: center; gap: 4px; margin-top: 5px;
    opacity: 0; transform: translateY(-2px); pointer-events: none;
    transition: opacity .18s var(--ease), transform .18s var(--ease);
  }
  .msg-user-wrap:hover .msg-actions, .msg-user-wrap:focus-within .msg-actions,
  .msg.assistant:hover .msg-actions, .msg.assistant:focus-within .msg-actions {
    opacity: 1; transform: translateY(0); pointer-events: auto;
  }
  .msg-act-btn {
    border: 1px solid var(--border); background: var(--bg-elev); color: var(--muted);
    border-radius: 8px; padding: 3px 8px; font-size: 11px; font-weight: 500; cursor: pointer;
    display: inline-flex; align-items: center; gap: 4px;
    transition: background .14s ease, color .14s ease, border-color .14s ease, transform .14s var(--ease);
  }
  .msg-act-btn:hover { background: var(--bg-hover); color: var(--text); border-color: var(--border-strong); }
  .msg.assistant { padding: 4px 4px 12px; font-size: 14.5px; }
  .msg-role-bar { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--muted); margin-bottom: 8px; }
  .msg-stopped-tag { font-size: 11px; color: var(--muted); font-style: italic; margin-top: 6px; }
  .typing-dots { display: inline-flex; align-items: center; gap: 4px; padding: 4px 2px; }
  .typing-dots span {
    width: 6px; height: 6px; border-radius: 50%; background: var(--accent); opacity: 0.35;
    animation: bounceDot 1.2s infinite ease-in-out;
  }
  .typing-dots span:nth-child(2) { animation-delay: .16s; }
  .typing-dots span:nth-child(3) { animation-delay: .32s; }
  .streaming-md::after {
    content: ""; display: inline-block; width: 7px; height: 15px; margin-left: 3px;
    vertical-align: -2px; border-radius: 2px; background: var(--accent);
    animation: caretBlink .9s steps(1) infinite;
  }
  .mcp-activity { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
  .mcp-pill {
    display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px;
    padding: 4px 10px; border-radius: 99px; background: var(--accent-bg);
    border: 1px solid rgba(110,168,254,0.3); color: var(--accent);
    animation: fadeUp .2s var(--ease);
  }
  .mcp-pill.done { background: var(--ok-bg); border-color: rgba(52,211,153,0.28); color: var(--ok); }
  .spin { animation: spin 1s linear infinite; }

  /* Composer */
  .composer-wrap { width: 100%; max-width: 860px; margin: 0 auto; padding: 10px 24px 20px; position: relative; transition: padding .28s var(--ease); }
  main.empty-state .composer-wrap { padding-top: 8px; padding-bottom: 16px; }

  .dr-controls {
    background: var(--bg-elev); border: 1px solid rgba(110, 168, 254, 0.25); border-radius: 16px;
    padding: 14px 16px; margin-bottom: 10px; display: none; flex-direction: column; gap: 12px;
    animation: springPop .24s var(--ease);
  }
  .dr-controls.active { display: flex; }
  .dr-cap-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding: 8px 12px; border-radius: 10px; font-size: 12.5px; background: var(--bg-surface); border: 1px solid var(--border);
  }
  .dr-cap-bar.err { background: var(--err-bg); border-color: rgba(248,113,113,0.35); color: var(--err-text); }
  .dr-cap-bar.warn { background: var(--warn-bg); border-color: rgba(251,191,36,0.38); color: var(--warn-text); }
  .dr-cap-pills { display: flex; gap: 6px; flex-wrap: wrap; }
  .cap-pill { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 500; padding: 2px 8px; border-radius: 99px; border: 1px solid var(--border); color: var(--muted); }
  .cap-pill.ok { color: var(--ok); background: var(--ok-bg); border-color: rgba(52,211,153,0.28); }
  .cap-pill.miss { color: var(--err); background: var(--err-bg); border-color: rgba(248,113,113,0.35); }

  .rigor-header { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-size: 12px; }
  .rigor-desc { color: var(--muted); font-size: 11.5px; }
  .rigor-segmented {
    display: grid; grid-template-columns: repeat(5, 1fr); gap: 4px; background: var(--bg-surface);
    padding: 4px; border-radius: 11px; border: 1px solid var(--border);
  }
  .rigor-step {
    border: none; background: transparent; color: var(--muted); padding: 6px; border-radius: 8px;
    font-size: 11.5px; font-weight: 500; cursor: pointer; transition: .15s var(--ease);
    display: flex; flex-direction: column; align-items: center; gap: 1px;
  }
  .rigor-step span.num { font-family: var(--font-mono); font-size: 10px; opacity: .7; }
  .rigor-step:hover { color: var(--text); background: var(--surface-tint); }
  .rigor-step.active { background: var(--accent-bg); color: var(--accent); box-shadow: inset 0 0 0 1px rgba(110,168,254,0.35); }

  .dr-meta-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; font-size: 12px; color: var(--text-soft); }
  .dr-group { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .seg-mini { display: inline-flex; background: var(--bg-surface); border: 1px solid var(--border); border-radius: 8px; padding: 2px; gap: 2px; }
  .seg-mini button { border: none; background: transparent; color: var(--muted); font-size: 11.5px; padding: 4px 9px; border-radius: 6px; cursor: pointer; font-weight: 500; transition: .15s ease; }
  .seg-mini button.active { background: var(--bg-active); color: var(--text); }

  select.clean-select, input.clean-input, textarea.clean-textarea {
    background: var(--bg-surface); color: var(--text); border: 1px solid var(--border);
    border-radius: 9px; padding: 7px 10px; font-size: 13px; font-family: inherit; outline: none;
    transition: border-color .16s ease, box-shadow .16s ease;
  }
  select.clean-select:focus, input.clean-input:focus, textarea.clean-textarea:focus {
    border-color: rgba(110,168,254,0.48); box-shadow: 0 0 0 3px rgba(59,130,246,0.09);
  }
  .chk-label { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; font-size: 12px; color: var(--text-soft); }
  .chk-label input { accent-color: var(--accent-solid); }

  .chips { display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 8px; }
  .chip {
    display: inline-flex; align-items: center; gap: 7px; font-size: 12px; background: var(--bg-surface);
    border: 1px solid var(--border); border-radius: 10px; padding: 5px 9px; color: var(--text-soft);
    animation: springPop .2s var(--ease);
  }
  .chip img { width: 20px; height: 20px; border-radius: 4px; object-fit: cover; }
  .chip .warn-dot { color: var(--warn); font-weight: 700; }
  .chip button { background: none; border: none; color: var(--muted); cursor: pointer; padding: 0 2px; display: grid; place-items: center; }

  .composer {
    background: var(--bg-surface); border: 1px solid var(--border-strong); border-radius: var(--radius-lg);
    padding: 12px 14px 10px; display: flex; flex-direction: column; gap: 10px;
    box-shadow: var(--shadow-composer);
    transition: border-color .18s ease, box-shadow .22s var(--ease), background-color .2s ease;
  }
  .composer:focus-within { border-color: rgba(96, 165, 250, 0.48); box-shadow: var(--shadow-composer-focus); }
  .composer.dragover { border-color: var(--accent); background: var(--drag-bg); }
  .composer.temp-mode { border-style: dashed; border-color: rgba(251,191,36,0.5); }

  textarea#promptInput {
    width: 100%; background: transparent; border: none; color: var(--text); resize: none;
    font-family: inherit; font-size: 15px; line-height: 1.5; min-height: 28px; max-height: 180px; outline: none; padding: 2px 4px;
  }
  textarea#promptInput::placeholder { color: var(--muted); }
  .composer-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .toolbar-left, .toolbar-right { display: flex; align-items: center; gap: 6px; }

  .tool-pill {
    height: 32px; padding: 0 10px; border-radius: 99px; border: 1px solid var(--border);
    background: var(--surface-tint); color: var(--text-soft); font-size: 12.5px; font-weight: 500;
    cursor: pointer; display: inline-flex; align-items: center; gap: 6px; transition: .16s var(--ease);
  }
  .tool-pill:hover { background: var(--bg-hover); color: var(--text); border-color: var(--border-strong); }
  .tool-pill.icon-only { width: 32px; padding: 0; justify-content: center; }
  .tool-pill.active { background: var(--accent-bg); color: var(--accent); border-color: rgba(110, 168, 254, 0.42); }

  .model-trigger {
    height: 32px; padding: 0 11px; border-radius: 99px; border: 1px solid var(--border);
    background: var(--bg-elev); color: var(--text); font-size: 12.5px; font-weight: 500;
    cursor: pointer; display: inline-flex; align-items: center; gap: 7px; max-width: 250px; transition: .16s var(--ease);
  }
  .model-trigger:hover { border-color: var(--border-strong); background: var(--bg-hover); }
  .model-trigger .lbl { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  .send-btn {
    width: 34px; height: 34px; border-radius: 50%; border: none; background: var(--send-bg); color: var(--send-fg);
    cursor: pointer; display: grid; place-items: center; transition: transform .18s var(--ease), background .18s ease, box-shadow .18s ease; flex-shrink: 0;
  }
  .send-btn:hover { background: var(--send-bg-hover); transform: translateY(-1px); }
  .send-btn.stop { background: var(--err); color: #ffffff; box-shadow: 0 0 0 4px var(--err-bg); animation: pulseSoft 1.5s ease-in-out infinite; }
  .send-btn.stop:hover { background: #ef4444; transform: scale(1.04); }
  .send-btn:disabled { opacity: .35; cursor: not-allowed; transform: none; }

  .popover {
    position: absolute; bottom: 74px; z-index: 40; background: var(--bg-pop);
    border: 1px solid var(--border-strong); border-radius: 14px; padding: 6px;
    box-shadow: var(--shadow-pop); display: none; transform-origin: bottom center;
    animation: springPop .2s var(--ease);
  }
  .popover.open { display: block; }
  .tools-popover { left: 24px; width: 268px; }
  .models-popover { right: 24px; width: 390px; max-height: 430px; overflow-y: auto; }

  .pop-item {
    width: 100%; background: none; border: none; color: var(--text); text-align: left;
    padding: 9px 10px; border-radius: 9px; cursor: pointer; font-size: 13px;
    display: flex; align-items: center; justify-content: space-between; gap: 8px; transition: background .12s ease;
  }
  .pop-item:hover { background: var(--bg-hover); }
  .pop-item.soon { opacity: .45; cursor: default; }
  .pop-item.soon:hover { background: none; }
  .pop-item-left { display: flex; align-items: center; gap: 9px; }
  .pop-sep { height: 1px; background: var(--border); margin: 5px 4px; }
  .tag-soft { font-size: 10.5px; padding: 2px 7px; border-radius: 99px; background: var(--surface-tint); color: var(--muted); }
  .tag-soft.on { background: var(--accent-bg); color: var(--accent); }
  .tag-soft.ok { background: var(--ok-bg); color: var(--ok); }
  .tag-soft.warn { background: var(--warn-bg); color: var(--warn); }
  .tag-soft.err { background: var(--err-bg); color: var(--err); }

  /* Scheduled & MCP Views */
  .view-scroll { flex: 1; overflow-y: auto; padding: 28px 28px 40px; width: 100%; max-width: 880px; margin: 0 auto; }
  .view-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 20px; flex-wrap: wrap; }
  .view-head h1 { font-size: 28px; font-weight: 500; letter-spacing: -0.03em; margin: 0 0 6px; }
  .view-head p { margin: 0; font-size: 13.5px; color: var(--muted); max-width: 600px; line-height: 1.5; }

  .card {
    background: var(--bg-elev); border: 1px solid var(--border); border-radius: 16px;
    padding: 16px 18px; margin-bottom: 16px; transition: border-color .18s ease, transform .18s var(--ease);
  }
  .card:hover { border-color: var(--border-strong); }
  .card-title { font-size: 13.5px; font-weight: 600; margin: 0 0 12px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }

  .sug-list { background: var(--bg-elev); border: 1px solid var(--border); border-radius: 16px; overflow: hidden; margin-bottom: 22px; }
  .sug-row {
    width: 100%; text-align: left; background: transparent; border: none; border-bottom: 1px solid var(--border);
    padding: 14px 18px; cursor: pointer; display: flex; align-items: center; justify-content: space-between; gap: 12px;
    transition: background .15s ease, padding-left .18s var(--ease);
  }
  .sug-row:last-child { border-bottom: none; }
  .sug-row:hover { background: var(--bg-surface); padding-left: 22px; }
  .sug-row h4 { margin: 0 0 3px; font-size: 14px; font-weight: 500; color: var(--text); }
  .sug-row p { margin: 0; font-size: 12.5px; color: var(--muted); }

  .form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin-top: 10px; }
  .field { display: flex; flex-direction: column; gap: 4px; }
  .field label { font-size: 11.5px; color: var(--muted); font-weight: 500; }

  .item-card {
    background: var(--bg-elev); border: 1px solid var(--border); border-radius: 14px;
    padding: 14px 16px; margin-bottom: 10px; display: flex; flex-direction: column; gap: 10px;
    animation: fadeUp .22s var(--ease); transition: border-color .16s ease;
  }
  .item-card:hover { border-color: var(--border-strong); }
  .item-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .item-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .tool-badges { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }
  .tool-badge {
    font-family: var(--font-mono); font-size: 11px; padding: 3px 8px; border-radius: 7px;
    background: var(--bg-surface); border: 1px solid var(--border); color: var(--text-soft);
  }
  .tool-more-btn {
    font-size: 11px; font-weight: 500; padding: 3px 9px; border-radius: 7px; cursor: pointer;
    background: var(--accent-bg); border: 1px solid rgba(110,168,254,0.3); color: var(--accent);
    transition: background .14s ease, color .14s ease;
  }
  .tool-more-btn:hover { background: rgba(59,130,246,0.24); color: #fff; }
  .err-box {
    margin-top: 8px; padding: 9px 12px; border-radius: 10px; font-size: 12.5px; line-height: 1.48;
    background: var(--err-bg); border: 1px solid rgba(248,113,113,0.34); color: var(--err-text);
    word-break: break-word;
  }
  .mcp-search-head {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    margin-bottom: 10px;
  }
  .mcp-search-head .search-wrap { margin-bottom: 0; width: 280px; max-width: 100%; }
  .priv-row {
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    padding: 10px 0; border-bottom: 1px solid var(--border);
  }
  .priv-row:last-child { border-bottom: none; padding-bottom: 2px; }
  .priv-path { font-family: var(--font-mono); font-size: 11.5px; color: var(--muted); word-break: break-all; margin-top: 2px; }

  /* Switch */
  .switch { position: relative; display: inline-block; width: 34px; height: 19px; flex-shrink: 0; }
  .switch input { opacity: 0; width: 0; height: 0; }
  .slider {
    position: absolute; inset: 0; cursor: pointer; background: var(--bg-active);
    border-radius: 99px; transition: background .2s ease; border: 1px solid var(--border);
  }
  .slider::before {
    content: ""; position: absolute; height: 13px; width: 13px; left: 2px; top: 2px;
    background: var(--text); border-radius: 50%; transition: transform .2s var(--ease);
  }
  .switch input:checked + .slider { background: var(--accent-solid); border-color: transparent; }
  .switch input:checked + .slider::before { transform: translateX(15px); }

  /* Buttons, Plan, Report */
  .plan-card, .report-card {
    background: var(--bg-elev); border: 1px solid var(--border-strong); border-radius: 16px;
    padding: 18px 20px; margin-bottom: 18px; animation: fadeUp .24s var(--ease);
  }
  .plan-card label { font-size: 11.5px; color: var(--muted); display: block; margin-top: 10px; font-weight: 500; }
  .plan-card input, .plan-card textarea {
    width: 100%; background: var(--bg-surface); border: 1px solid var(--border); border-radius: 9px;
    padding: 8px 10px; color: var(--text); font-family: inherit; font-size: 13px; margin-top: 4px; outline: none;
  }

  .btn {
    border: 1px solid var(--border-strong); background: var(--bg-surface); color: var(--text);
    border-radius: 9px; padding: 7px 13px; cursor: pointer; font-size: 12.5px; font-weight: 500;
    display: inline-flex; align-items: center; gap: 6px; transition: background .15s ease, border-color .15s ease, transform .14s var(--ease);
  }
  .btn:hover { background: var(--bg-hover); }
  .btn-sm { padding: 5px 10px; font-size: 12px; }
  .btn-primary { background: var(--accent-solid); border-color: transparent; color: #fff; }
  .btn-primary:hover { background: var(--accent-hover); }
  .btn-danger { color: var(--err); border-color: rgba(248,113,113,0.28); }
  .btn-danger:hover { background: var(--err-bg); }

  .timeline { font-size: 12.5px; color: var(--text-soft); display: flex; flex-direction: column; gap: 5px; margin: 10px 0; }
  .timeline-row { display: flex; align-items: center; gap: 8px; animation: fadeUp .2s var(--ease); }
  .progress-bar { height: 5px; border-radius: 99px; background: var(--surface-tint-strong); overflow: hidden; margin: 10px 0 12px; position: relative; }
  .progress-fill {
    height: 100%; width: 0%; transition: width .35s var(--ease);
    background: linear-gradient(90deg, var(--accent-solid), #60a5fa, var(--ok));
    background-size: 200% 100%; animation: shimmerBar 2s linear infinite;
  }

  .report-header { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding-bottom: 12px; margin-bottom: 16px; border-bottom: 1px solid var(--border); }
  .report-actions { display: flex; gap: 7px; flex-wrap: wrap; }

  /* Markdown */
  .md h1 { font-size: 22px; font-weight: 600; letter-spacing: -0.02em; margin: 0 0 12px; color: var(--text); }
  .md h2 { font-size: 17.5px; font-weight: 600; margin: 20px 0 8px; color: var(--heading-accent); }
  .md h3 { font-size: 15px; font-weight: 600; margin: 14px 0 6px; color: var(--text); }
  .md p { margin: 0 0 10px; color: var(--text-body); }
  .md ul, .md ol { margin: 6px 0 12px; padding-left: 22px; }
  .md li { margin-bottom: 4px; color: var(--text-body); }
  .md blockquote {
    margin: 10px 0; padding: 8px 14px; border-left: 3px solid var(--accent);
    background: var(--surface-tint); border-radius: 0 9px 9px 0; color: var(--text-soft);
  }
  .md hr { border: none; border-top: 1px solid var(--border-strong); margin: 16px 0; }
  .md del { opacity: 0.65; }
  .code-block {
    margin: 12px 0; border-radius: 11px; overflow: hidden;
    border: 1px solid var(--border); background: var(--code-bg);
  }
  .code-head {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6px 11px; background: var(--surface-tint); border-bottom: 1px solid var(--border);
    font-size: 11px; color: var(--muted); font-family: var(--font-mono);
  }
  .code-copy-btn {
    border: 1px solid var(--border); background: var(--bg-elev); color: var(--text-soft);
    border-radius: 6px; padding: 2px 8px; font-size: 11px; font-family: var(--font-sans);
    cursor: pointer; display: inline-flex; align-items: center; gap: 4px;
    transition: background .14s ease, color .14s ease, border-color .14s ease;
  }
  .code-copy-btn:hover { background: var(--bg-hover); color: var(--text); border-color: var(--border-strong); }
  .code-copy-btn.copied { color: var(--ok); border-color: rgba(52, 211, 153, 0.35); background: var(--ok-bg); }
  .code-block pre { margin: 0; border: none; border-radius: 0; background: transparent; padding: 12px 14px; overflow-x: auto; }
  .md pre { background: var(--code-bg); padding: 13px 14px; border-radius: 10px; overflow-x: auto; border: 1px solid var(--border); margin: 12px 0; }
  .mcp-edit-panel {
    margin-top: 10px; padding-top: 12px; border-top: 1px solid var(--border);
    display: flex; flex-direction: column; gap: 10px; animation: fadeUp .18s var(--ease);
  }
  .ctx-pill {
    font-family: var(--font-mono); font-size: 11px; padding: 3px 8px; border-radius: 99px;
    background: var(--surface-tint); border: 1px solid var(--border); color: var(--muted);
    white-space: nowrap; transition: color .18s ease, border-color .18s ease, background .18s ease;
  }
  .ctx-pill.warn { color: var(--warn); background: var(--warn-bg); border-color: rgba(251, 191, 36, 0.35); }
  .chat-opts-pop { right: 24px; width: 320px; padding: 12px 14px; display: none; flex-direction: column; gap: 10px; }
  .chat-opts-pop.open { display: flex; }
  .msg-att-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
  .msg-att-thumb {
    width: 64px; height: 64px; border-radius: 9px; object-fit: cover;
    border: 1px solid var(--border-strong); display: block;
  }
  .msg-att-chip {
    display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px;
    padding: 3px 8px; border-radius: 8px; background: var(--surface-tint);
    border: 1px solid var(--border); color: var(--text-soft);
  }
  .log-box {
    background: var(--code-bg); border: 1px solid var(--border); border-radius: 11px;
    padding: 12px 14px; font-family: var(--font-mono); font-size: 11.5px; line-height: 1.55;
    color: var(--text-body); max-height: 360px; overflow: auto; white-space: pre-wrap; word-break: break-word;
  }
  .health-check-row {
    display: flex; align-items: center; gap: 9px; padding: 7px 0;
    border-bottom: 1px solid var(--border); font-size: 13px;
  }
  .health-check-row:last-child { border-bottom: none; }
  .md code { font-family: var(--font-mono); font-size: 12.5px; background: var(--code-inline-bg); padding: 1px 5px; border-radius: 5px; }
  .md pre code { background: none; padding: 0; }
  .md table { width: 100%; border-collapse: collapse; margin: 14px 0; font-size: 13px; }
  .md th, .md td { border: 1px solid var(--border); padding: 8px 10px; text-align: left; }
  .md th { background: var(--surface-tint); font-weight: 600; }
  .md a { color: var(--accent); text-decoration: none; }
  .md a:hover { text-decoration: underline; }
  .cite-pill {
    display: inline-block; font-family: var(--font-mono); font-size: 10.5px; font-weight: 600;
    padding: 0.5px 5px; margin: 0 1.5px; border-radius: 5px; background: var(--accent-bg); color: var(--accent);
    vertical-align: super; text-decoration: none !important; transition: background .15s ease, color .15s ease;
  }
  .cite-pill:hover { background: var(--accent-solid); color: #fff; }
  details.thinking { margin-bottom: 10px; background: var(--bg-elev); border: 1px solid var(--border); padding: 8px 12px; border-radius: 10px; font-size: 12px; color: var(--muted); }
  details.thinking summary { cursor: pointer; font-weight: 500; }
  details.thinking pre { white-space: pre-wrap; margin: 8px 0 0; font-family: var(--font-mono); font-size: 11.5px; }

  /* Toast Stack */
  .toast-stack { position: fixed; right: 20px; bottom: 20px; z-index: 90; display: flex; flex-direction: column; gap: 8px; pointer-events: none; }
  .toast {
    pointer-events: auto; background: var(--bg-pop); border: 1px solid var(--border-strong); color: var(--text);
    padding: 10px 14px; border-radius: 11px; font-size: 13px; box-shadow: var(--shadow-toast);
    display: flex; align-items: center; gap: 8px; animation: toastIn .26s var(--ease); max-width: 420px;
  }
  .toast.ok { border-color: rgba(52,211,153,0.4); }
  .toast.err { border-color: rgba(248,113,113,0.45); color: var(--err-text); }

  /* Projects, Memory, MCP Catalog & Collapsible Run Accordions */
  .proj-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
  .proj-pill {
    display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 500;
    padding: 3px 9px; border-radius: 99px; background: var(--bg-surface); border: 1px solid var(--border-strong);
    color: var(--text);
  }
  .proj-pill button {
    background: none; border: none; color: var(--muted); cursor: pointer; padding: 0; display: grid; place-items: center;
  }
  .proj-pill button:hover { color: var(--text); }
  .color-dots { display: flex; align-items: center; gap: 7px; }
  .color-swatch {
    width: 20px; height: 20px; border-radius: 50%; border: 2px solid transparent; cursor: pointer;
    transition: transform .14s ease, border-color .14s ease;
  }
  .color-swatch:hover { transform: scale(1.12); }
  .color-swatch.active { border-color: var(--text); transform: scale(1.12); }

  .mcp-catalog-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
    gap: 10px; margin-bottom: 18px;
  }
  .mcp-cat-card {
    background: var(--bg-elev); border: 1px solid var(--border); border-radius: 14px;
    padding: 13px 14px; display: flex; flex-direction: column; gap: 8px;
    transition: border-color .16s ease, transform .16s var(--ease);
  }
  .mcp-cat-card:hover { border-color: var(--border-strong); transform: translateY(-1px); }
  .mcp-cat-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
  .mcp-cat-desc { font-size: 12px; color: var(--muted); line-height: 1.45; flex: 1; }
  .mcp-cat-foot { display: flex; align-items: center; gap: 6px; margin-top: 2px; }
  .mcp-cat-foot.multi { flex-direction: column; align-items: stretch; gap: 6px; }
  .mcp-cat-foot input { flex: 1; min-width: 0; font-size: 12px; padding: 5px 8px; }

  .sched-runs-drawer {
    margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border);
    display: none; flex-direction: column; gap: 7px; animation: fadeUp .18s var(--ease);
  }
  .sched-runs-drawer.open { display: flex; }
  .sched-runs-head {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    font-size: 11.5px; color: var(--muted);
  }
  .run-item {
    background: var(--bg-surface); border: 1px solid var(--border); border-radius: 11px;
    overflow: hidden; transition: border-color .15s ease;
  }
  .run-item:hover, .run-item[open] { border-color: var(--border-strong); }
  .run-summary {
    list-style: none; padding: 9px 11px; cursor: pointer;
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    user-select: none;
  }
  .run-summary::-webkit-details-marker { display: none; }
  .run-sum-left { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }
  .run-sum-chev { color: var(--muted); transition: transform .18s var(--ease); flex-shrink: 0; }
  .run-item[open] .run-sum-chev { transform: rotate(90deg); }
  .run-sum-meta { font-family: var(--font-mono); font-size: 11px; color: var(--text-soft); white-space: nowrap; }
  .run-sum-prev { font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; flex: 1; }
  .run-body {
    padding: 12px 14px 14px; border-top: 1px solid var(--border); background: var(--bg-footer);
  }
  .run-body-actions { display: flex; align-items: center; justify-content: flex-end; gap: 6px; margin-bottom: 10px; }

  .fact-card {
    background: var(--bg-elev); border: 1px solid var(--border); border-radius: 12px;
    padding: 11px 14px; margin-bottom: 8px; display: flex; align-items: center; justify-content: space-between; gap: 10px;
    animation: fadeUp .2s var(--ease);
  }
  .fact-card:hover { border-color: var(--border-strong); }
  .fact-text { font-size: 13.5px; color: var(--text); line-height: 1.45; }

  /* Project Folders in Sidebar */
  .proj-folder { display: flex; flex-direction: column; gap: 2px; }
  .proj-folder-row {
    padding: 7px 8px; border-radius: 9px; cursor: pointer; border: 1px solid transparent;
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    transition: background .15s ease, border-color .15s ease;
  }
  .proj-folder-row:hover { background: var(--bg-surface); border-color: var(--border); }
  .proj-folder-row.active { background: var(--bg-surface); border-color: rgba(110, 168, 254, 0.35); }
  .proj-folder-left { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1; }
  .proj-folder-chev { color: var(--muted); transition: transform .16s var(--ease); flex-shrink: 0; display: grid; place-items: center; }
  .proj-folder.open .proj-folder-chev { transform: rotate(90deg); }
  .proj-folder-name { font-size: 12.5px; font-weight: 500; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .proj-folder-cnt { font-family: var(--font-mono); font-size: 10px; color: var(--muted); flex-shrink: 0; }
  .proj-folder-actions { display: flex; align-items: center; gap: 2px; opacity: 0; transition: opacity .14s ease; flex-shrink: 0; }
  .proj-folder-row:hover .proj-folder-actions, .proj-folder-row.active .proj-folder-actions, .proj-folder-actions:focus-within { opacity: 1; }
  .proj-folder-children {
    display: none; flex-direction: column; gap: 2px;
    margin-left: 14px; padding-left: 8px; border-left: 1.5px solid var(--border);
  }
  .proj-folder.open .proj-folder-children { display: flex; }
  .proj-child-item {
    padding: 5.5px 8px; border-radius: 8px; cursor: pointer; border: 1px solid transparent;
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    font-size: 12px; color: var(--text-soft); transition: background .14s ease, color .14s ease, border-color .14s ease;
  }
  .proj-child-item:hover { background: var(--bg-surface); color: var(--text); border-color: var(--border); }
  .proj-child-item.active { background: var(--bg-surface); color: var(--text); border-color: rgba(110,168,254,0.35); }
  .proj-child-title { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; min-width: 0; }
  .proj-child-empty { font-size: 11px; color: var(--muted); padding: 4px 8px; }
  .inst-label-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }

  /* Slash MCP Command Popover */
  .slash-popover {
    left: 24px; right: 24px; bottom: 100%; margin-bottom: 8px;
    max-height: 270px; overflow-y: auto; padding: 6px;
  }
  .slash-head {
    font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted);
    padding: 4px 8px 6px; display: flex; align-items: center; justify-content: space-between;
  }
  .slash-item {
    width: 100%; background: none; border: none; color: var(--text); text-align: left;
    padding: 8px 10px; border-radius: 9px; cursor: pointer;
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    transition: background .12s ease;
  }
  .slash-item:hover, .slash-item.active { background: var(--bg-hover); }
  .slash-cmd { font-family: var(--font-mono); font-size: 12.5px; color: var(--accent); font-weight: 500; white-space: nowrap; }
  .slash-desc { font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; text-align: right; }

  /* Homelab Login Overlay */
  .login-overlay {
    position: fixed; inset: 0; z-index: 120; display: none; place-items: center; padding: 20px;
    background: radial-gradient(65% 50% at 50% 0%, var(--bg-glow-1), transparent 70%), var(--bg-overlay);
    backdrop-filter: blur(12px);
  }
  .login-overlay.open { display: grid; }
  .login-card {
    width: 100%; max-width: 390px; background: var(--bg-elev); border: 1px solid var(--border-strong);
    border-radius: 20px; padding: 26px 24px 24px; box-shadow: var(--shadow-pop);
    display: flex; flex-direction: column; gap: 14px; animation: springPop .24s var(--ease);
  }
  .login-card h2 { margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -0.02em; }
  .login-card p { margin: 0; font-size: 13px; color: var(--muted); line-height: 1.5; }
  .login-err { font-size: 12.5px; color: var(--err-text); background: var(--err-bg); border: 1px solid rgba(248,113,113,0.35); border-radius: 9px; padding: 8px 10px; display: none; }
  .login-err.show { display: block; }

  @keyframes fadeUp { from { opacity: 0; transform: translateY(7px); } to { opacity: 1; transform: translateY(0); } }
  @keyframes msgIn { from { opacity: 0; transform: translateY(10px) scale(0.99); } to { opacity: 1; transform: translateY(0) scale(1); } }
  @keyframes viewIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
  @keyframes springPop { from { opacity: 0; transform: scale(0.95) translateY(7px); } to { opacity: 1; transform: scale(1) translateY(0); } }
  @keyframes toastIn { from { opacity: 0; transform: translateX(18px) scale(0.96); } to { opacity: 1; transform: translateX(0) scale(1); } }
  @keyframes pulseDot { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.45; transform: scale(0.85); } }
  @keyframes pulseSoft { 0%, 100% { box-shadow: 0 0 0 3px var(--err-bg); } 50% { box-shadow: 0 0 0 7px var(--err-bg); } }
  @keyframes bounceDot { 0%, 80%, 100% { opacity: 0.3; transform: translateY(0); } 40% { opacity: 1; transform: translateY(-4px); } }
  @keyframes caretBlink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }
  @keyframes shimmerBar { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }
  @keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }
  @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }

  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation-duration: 0.01ms !important; transition-duration: 0.01ms !important; }
  }
  @media (max-width: 860px) {
    aside {
      position: fixed; left: 0; top: 0; bottom: 0; z-index: 50; width: 280px;
      box-shadow: 20px 0 48px rgba(0, 0, 0, 0.72);
      transform: translateX(0);
    }
    aside.collapsed { width: 280px; transform: translateX(-104%); opacity: 1; }
    .topbar { padding: 0 12px; }
    .feed { padding: 16px 14px 10px; }
    .composer-wrap { padding: 0 12px 14px; }
    .view-scroll { padding: 18px 14px 30px; }
    .msg.user { max-width: 90%; }
    .rigor-segmented { grid-template-columns: repeat(3, 1fr); }
    .tools-popover, .models-popover { left: 12px; right: 12px; width: auto; max-width: none; }
    .md table { display: block; overflow-x: auto; white-space: nowrap; }
    .history-del { opacity: 0.75; }
    .msg-actions { opacity: 0.9; pointer-events: auto; transform: none; }
  }
  @media (max-width: 540px) {
    .rigor-segmented { grid-template-columns: repeat(2, 1fr); }
    .model-trigger { max-width: 155px; }
    .tool-pill span { font-size: 11.5px; }
    .view-head h1 { font-size: 22px; }
    .form-grid { grid-template-columns: 1fr; }
    .toast-stack { left: 12px; right: 12px; bottom: 12px; }
  }
</style>
</head>
<body>
  <div class="login-overlay" id="loginOverlay" role="dialog" aria-modal="true" aria-labelledby="loginTitle">
    <form class="login-card" id="loginForm">
      <div class="brand">
        <span class="brand-mark">
          <svg class="ic" viewBox="0 0 24 24"><polygon points="12 2.5 20.5 7.25 20.5 16.75 12 21.5 3.5 16.75 3.5 7.25"/><path d="M12 2.5V8.5M20.5 7.25 15.2 10.2M3.5 7.25 8.8 10.2M12 21.5v-6M20.5 16.75l-5.3-3M3.5 16.75l5.3-3"/><circle cx="12" cy="12" r="2.6" fill="currentColor" stroke="none"/></svg>
        </span>
        <span>llmctl · Homelab</span>
      </div>
      <div>
        <h2 id="loginTitle">Iniciar sesión</h2>
        <p>Este servidor local requiere contraseña para acceder a la Web UI y la API.</p>
      </div>
      <div class="login-err" id="loginError"></div>
      <div class="field">
        <label for="loginPassword">Contraseña</label>
        <input class="clean-input" type="password" id="loginPassword" autocomplete="current-password" placeholder="Introduce tu contraseña..." required />
      </div>
      <button type="submit" class="btn btn-primary" id="loginSubmitBtn" style="justify-content:center;padding:9px 14px;">Entrar</button>
    </form>
  </div>

  <div class="sb-backdrop" id="sbBackdrop"></div>
  <aside id="sidebar">
    <div class="sb-top">
      <div class="brand">
        <span class="brand-mark">
          <svg class="ic" viewBox="0 0 24 24"><polygon points="12 2.5 20.5 7.25 20.5 16.75 12 21.5 3.5 16.75 3.5 7.25"/><path d="M12 2.5V8.5M20.5 7.25 15.2 10.2M3.5 7.25 8.8 10.2M12 21.5v-6M20.5 16.75l-5.3-3M3.5 16.75l5.3-3"/><circle cx="12" cy="12" r="2.6" fill="currentColor" stroke="none"/></svg>
        </span>
        <span>llmctl</span>
      </div>
      <button class="icon-btn" id="collapseBtn" title="Ocultar panel">
        <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>
      </button>
    </div>

    <nav class="sb-nav">
      <button class="nav-btn active" id="navChat" data-view="chat">
        <span class="nav-btn-left">
          <svg class="ic" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>
          <span>Nueva conversación</span>
        </span>
      </button>
      <button class="nav-btn" id="navModels" data-view="models">
        <span class="nav-btn-left">
          <svg class="ic" viewBox="0 0 24 24"><path d="M12 2 2 7l10 5 10-5-10-5z"/><path d="m2 17 10 5 10-5"/><path d="m2 12 10 5 10-5"/></svg>
          <span>Modelos</span>
        </span>
        <span class="count-pill" id="modelsNavCount">0</span>
      </button>
      <button class="nav-btn" id="navScheduled" data-view="scheduled">
        <span class="nav-btn-left">
          <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
          <span>Programado</span>
        </span>
        <span style="display:flex;align-items:center;gap:6px;">
          <span class="notif-dot" id="schedNotifDot" title="Nueva ejecución completada"></span>
          <span class="count-pill" id="schedCount">0</span>
        </span>
      </button>
      <button class="nav-btn" id="navMcps" data-view="mcps">
        <span class="nav-btn-left">
          <svg class="ic" viewBox="0 0 24 24"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8z"/></svg>
          <span>Conectores MCP</span>
        </span>
        <span class="count-pill" id="mcpCount">0</span>
      </button>
      <button class="nav-btn" id="navNodes" data-view="nodes">
        <span class="nav-btn-left">
          <svg class="ic" viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="7" rx="2"/><rect x="2" y="14" width="20" height="7" rx="2"/><line x1="6" y1="6.5" x2="6.01" y2="6.5"/><line x1="6" y1="17.5" x2="6.01" y2="17.5"/></svg>
          <span>Nodos híbridos</span>
        </span>
        <span class="count-pill" id="nodesCount">0</span>
      </button>
      <button class="nav-btn" id="navMemory" data-view="memory">
        <span class="nav-btn-left">
          <svg class="ic" viewBox="0 0 24 24"><path d="m12 3 1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/></svg>
          <span>Memoria</span>
        </span>
        <span class="count-pill" id="memoryCount">0</span>
      </button>
      <button class="nav-btn" id="navPrivacy" data-view="privacy">
        <span class="nav-btn-left">
          <svg class="ic" viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
          <span>Privacidad y datos</span>
        </span>
      </button>
      <button class="nav-btn" id="navHealth" data-view="health">
        <span class="nav-btn-left">
          <svg class="ic" viewBox="0 0 24 24"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
          <span>Diagnóstico y logs</span>
        </span>
      </button>
    </nav>

    <div class="sb-scroll">
      <div>
        <div class="sb-section-title" title="Espacios de trabajo aislados con contexto propio entre sus conversaciones">
          <button type="button" class="sb-section-toggle" id="projSectionToggle" aria-expanded="true">
            <svg class="ic ic-sm sb-chev" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
            <span>Proyectos</span>
          </button>
          <div class="sb-section-actions">
            <button type="button" class="sb-mini-btn" id="newProjectBtn" title="Crear proyecto">
              <svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>
            </button>
            <span class="count-pill" id="projCount">0</span>
          </div>
        </div>
        <div class="sb-section-body" id="projSectionBody">
          <div class="history-list" id="projList"></div>
        </div>
      </div>

      <div>
        <div class="sb-section-title" title="Historial persistente en SQLite (limpieza automática a los 90 días)">
          <button type="button" class="sb-section-toggle" id="convSectionToggle" aria-expanded="true">
            <svg class="ic ic-sm sb-chev" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
            <span>Conversaciones</span>
          </button>
          <div class="sb-section-actions">
            <button type="button" class="sb-mini-btn" id="convFilterToggle" title="Filtrar conversaciones">
              <svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
            </button>
            <span class="count-pill" id="convCount">0</span>
          </div>
        </div>
        <div class="sb-section-body" id="convSectionBody">
          <div class="collapsible-filter" id="convFilterWrap">
            <div class="search-wrap" style="margin-bottom:0;">
              <svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
              <input class="search-box" id="convFilter" placeholder="Buscar conversación..." />
            </div>
          </div>
          <div class="history-list" id="convList"></div>
        </div>
      </div>

      <div>
        <div class="sb-section-title">
          <button type="button" class="sb-section-toggle" id="reportSectionToggle" aria-expanded="true">
            <svg class="ic ic-sm sb-chev" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
            <span>Informes Deep Research</span>
          </button>
          <div class="sb-section-actions">
            <button type="button" class="sb-mini-btn" id="reportFilterToggle" title="Filtrar informes">
              <svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
            </button>
            <span class="count-pill" id="reportCount">0</span>
          </div>
        </div>
        <div class="sb-section-body" id="reportSectionBody">
          <div class="collapsible-filter" id="reportFilterWrap">
            <div class="search-wrap" style="margin-bottom:0;">
              <svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
              <input class="search-box" id="historyFilter" placeholder="Filtrar informes..." />
            </div>
          </div>
          <div class="history-list" id="historyList"></div>
        </div>
      </div>
    </div>

    <div class="sb-footer" id="sidebarFooter"></div>
  </aside>

  <main id="mainEl" class="empty-state">
    <header class="topbar">
      <div class="topbar-left">
        <button class="icon-btn" id="openSidebarBtn" title="Mostrar panel" style="display:none">
          <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>
        </button>
        <div class="mode-indicator" id="modeIndicator">
          <svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
          <span>Chat local</span>
        </div>
      </div>
      <div class="topbar-right">
        <button type="button" class="vram-live-pill" id="vramLivePill" title="Consumo real de VRAM en GPU">
          <span class="status-dot" id="vramLiveDot"></span>
          <span id="vramLiveText">VRAM</span>
        </button>
        <button type="button" class="icon-btn" id="exportChatBtn" title="Exportar conversación a Markdown (.md)" style="display:none">
          <svg class="ic" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/></svg>
        </button>
        <button class="temp-btn" id="tempChatBtn" title="Chat temporal: no se guarda en el historial">
          <svg class="ic ic-sm" viewBox="0 0 24 24"><path stroke-dasharray="3 3" d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
          <span>Temporal</span>
        </button>
        <button class="icon-btn" id="themeToggleBtn" title="Cambiar tema claro/oscuro" aria-label="Cambiar tema">
          <svg class="ic" id="themeToggleIcon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>
        </button>
        <button class="icon-btn" id="refreshBtn" title="Actualizar estado">
          <svg class="ic" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>
        </button>
        <button class="icon-btn" id="logoutBtn" title="Cerrar sesión" style="display:none">
          <svg class="ic" viewBox="0 0 24 24"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
        </button>
      </div>
    </header>

    <!-- VIEW 1: CHAT & DEEP RESEARCH -->
    <section class="view-panel active" id="chatView">
      <div class="feed" id="feed">
        <div class="hero" id="hero">
          <h1><span id="heroTyped">¿Por dónde empezamos?</span><span class="type-caret" aria-hidden="true"></span></h1>
        </div>
      </div>

      <div class="composer-wrap">
        <div class="dr-controls" id="drControls">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div class="dr-cap-bar" id="capBanner" style="flex:1;"></div>
            <button type="button" class="icon-btn" id="closeDrPanelBtn" title="Ocultar opciones de Deep Research" style="flex-shrink:0;">
              <svg class="ic ic-sm" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
            </button>
          </div>

          <div>
            <div class="rigor-header">
              <strong>Baremo académico</strong>
              <span class="rigor-desc" id="rigorDesc"></span>
            </div>
            <div class="rigor-segmented" id="rigorSegmented" style="margin-top:6px;">
              <button type="button" class="rigor-step" data-level="1"><span class="num">1</span><span>Divulgativo</span></button>
              <button type="button" class="rigor-step" data-level="2"><span class="num">2</span><span>Equilibrado</span></button>
              <button type="button" class="rigor-step active" data-level="3"><span class="num">3</span><span>Técnico</span></button>
              <button type="button" class="rigor-step" data-level="4"><span class="num">4</span><span>Académico</span></button>
              <button type="button" class="rigor-step" data-level="5"><span class="num">5</span><span>Estricto</span></button>
            </div>
          </div>

          <div class="dr-meta-row">
            <div class="dr-group">
              <span>Profundidad:</span>
              <div class="seg-mini" id="depthSeg">
                <button type="button" data-depth="quick">Quick</button>
                <button type="button" data-depth="standard" class="active">Standard</button>
                <button type="button" data-depth="deep">Deep</button>
              </div>
              <select class="clean-select" id="providerSelect" title="Motor de búsqueda">
                <option value="duckduckgo">DuckDuckGo</option>
                <option value="searxng">SearXNG</option>
                <option value="brave">Brave Search</option>
                <option value="tavily">Tavily</option>
              </select>
            </div>
            <label class="chk-label">
              <input type="checkbox" id="localOnlyChk" />
              <span>Solo adjuntos (sin web)</span>
            </label>
          </div>
        </div>

        <div class="chips" id="chips"></div>

        <div class="popover tools-popover" id="toolsMenu">
          <button class="pop-item" id="uploadTrigger">
            <span class="pop-item-left">
              <svg class="ic" viewBox="0 0 24 24"><path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>
              <span>Subir archivos o imágenes</span>
            </span>
          </button>
          <button class="pop-item" id="uploadFolderTrigger">
            <span class="pop-item-left">
              <svg class="ic" viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
              <span>Adjuntar carpeta local (ruta mixta)</span>
            </span>
          </button>
          <button class="pop-item" id="attachPathTrigger">
            <span class="pop-item-left">
              <svg class="ic" viewBox="0 0 24 24"><path d="M4 17l6-6-6-6"/><path d="M12 19h8"/></svg>
              <span>Explorar ruta del servidor (@)</span>
            </span>
          </button>
          <div class="pop-sep"></div>
          <button class="pop-item" id="drToggleItem">
            <span class="pop-item-left">
              <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8"/><path d="M12 3a14 14 0 0 0 0 18M12 3a14 14 0 0 1 0 18"/></svg>
              <span>Deep Research</span>
            </span>
            <span class="tag-soft" id="drStateTag">OFF</span>
          </button>
          <button class="pop-item" id="tempChatMenuItem">
            <span class="pop-item-left">
              <svg class="ic" viewBox="0 0 24 24"><path stroke-dasharray="3 3" d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
              <span>Chat temporal</span>
            </span>
            <span class="tag-soft" id="tempStateTag">OFF</span>
          </button>
          <button class="pop-item" id="openSchedFromMenu">
            <span class="pop-item-left">
              <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
              <span>Programar tarea</span>
            </span>
          </button>
          <button class="pop-item" id="openMcpFromMenu">
            <span class="pop-item-left">
              <svg class="ic" viewBox="0 0 24 24"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8z"/></svg>
              <span>Conectores MCP</span>
            </span>
          </button>
        </div>

        <div class="popover models-popover" id="modelsMenu"></div>
        <div class="popover chat-opts-pop" id="chatOptsMenu">
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <strong style="font-size:12.5px;">Ajustes de esta conversación</strong>
            <button type="button" class="btn btn-sm" id="resetChatOptsBtn">Restablecer</button>
          </div>
          <div class="field">
            <label style="display:flex;justify-content:space-between;"><span>Temperatura</span><span id="chatTempVal" style="font-family:var(--font-mono);">Por defecto</span></label>
            <input type="range" id="chatTempRange" min="0" max="1.5" step="0.05" value="0.7" />
            <label class="chk-label" style="margin-top:2px;"><input type="checkbox" id="chatTempCustomChk" /><span>Usar temperatura personalizada</span></label>
          </div>
          <div class="field">
            <label>Instrucciones rápidas de sesión (System prompt)</label>
            <textarea class="clean-textarea" id="chatSysPromptInput" rows="3" placeholder="ej: Sé conciso, responde con ejemplos en Python..."></textarea>
          </div>
        </div>
        <div class="popover slash-popover" id="slashMenu"></div>
        <div class="popover slash-popover" id="atMenu"></div>

        <div class="composer" id="composer">
          <input type="file" id="fileInput" multiple style="display:none" />
          <input type="file" id="folderInput" webkitdirectory directory multiple style="display:none" />
          <textarea id="promptInput" rows="1" placeholder="Escribe un mensaje... Usa @ para adjuntar archivos/carpetas (locales o servidor) y / para MCPs o /learn"></textarea>
          <div class="composer-toolbar">
            <div class="toolbar-left">
              <button class="tool-pill icon-only" id="plusBtn" title="Herramientas">
                <svg class="ic" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>
              </button>
              <button class="tool-pill" id="drQuickBtn" title="Activar Deep Research">
                <svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8"/><path d="M12 3a14 14 0 0 0 0 18M12 3a14 14 0 0 1 0 18"/></svg>
                <span>Deep Research</span>
              </button>
              <button class="tool-pill" id="drOptsToggleBtn" title="Mostrar u ocultar baremo y opciones" style="display:none;">
                <span id="drOptsSummary">Rigor 3/5 · Standard</span>
                <svg class="ic ic-sm" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
              </button>
              <button class="tool-pill icon-only" id="attachQuickBtn" title="Adjuntar archivos o imágenes">
                <svg class="ic ic-sm" viewBox="0 0 24 24"><path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>
              </button>
              <button class="tool-pill icon-only" id="chatOptsBtn" title="Temperatura e instrucciones de sesión">
                <svg class="ic ic-sm" viewBox="0 0 24 24"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>
              </button>
            </div>
            <div class="toolbar-right">
              <span class="ctx-pill" id="ctxUsagePill" title="Uso estimado de la ventana de contexto del modelo"></span>
              <button class="model-trigger" id="modelPickerBtn" type="button">
                <span class="status-dot" id="activeModelDot"></span>
                <span class="lbl" id="activeModelLabel">Seleccionar modelo</span>
                <svg class="ic ic-sm" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
              </button>
              <button class="send-btn" id="sendBtn" title="Enviar">
                <svg class="ic" viewBox="0 0 24 24"><path d="M12 19V5"/><path d="m5 12 7-7 7 7"/></svg>
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- VIEW 2: PROGRAMADO (SCHEDULED TASKS) -->
    <section class="view-panel" id="scheduledView">
      <div class="view-scroll">
        <div class="view-head">
          <div>
            <h1>Programado</h1>
            <p>Rutinas automáticas en segundo plano con aviso por navegador, Telegram o Discord cuando se ejecutan.</p>
            <div style="margin-top:8px;"><span class="tag-soft ok" id="schedStorageHint" title="Almacenamiento persistente independiente del historial">Persistente en schedules.db</span></div>
          </div>
          <div class="seg-mini" id="schedFilterSeg">
            <button type="button" data-filter="all" class="active">Todas</button>
            <button type="button" data-filter="active">Activas</button>
            <button type="button" data-filter="paused">Pausadas</button>
          </div>
        </div>

        <div class="card">
          <div class="card-title"><span>Nueva tarea programada</span></div>
          <input class="clean-input" id="schedTitle" placeholder="Título corto (ej: Resumen diario de IA)" style="width:100%;margin-bottom:8px;" />
          <textarea class="clean-textarea" id="schedPrompt" rows="2" placeholder="Describe una tarea..." style="width:100%;"></textarea>
          <div class="form-grid">
            <div class="field">
              <label>Frecuencia</label>
              <select class="clean-select" id="schedPreset">
                <option value="daily">Diario</option>
                <option value="hourly">Cada hora</option>
                <option value="weekly">Semanal</option>
                <option value="custom">Cron personalizado</option>
              </select>
            </div>
            <div class="field" id="schedTimeField">
              <label>Hora</label>
              <input class="clean-input" type="time" id="schedTime" value="09:00" />
            </div>
            <div class="field" id="schedDayField" style="display:none">
              <label>Día de la semana</label>
              <select class="clean-select" id="schedWeekday">
                <option value="1">Lunes</option><option value="2">Martes</option><option value="3">Miércoles</option>
                <option value="4">Jueves</option><option value="5">Viernes</option><option value="6">Sábado</option><option value="0">Domingo</option>
              </select>
            </div>
            <div class="field" id="schedCronField" style="display:none">
              <label>Expresión cron (5 campos)</label>
              <input class="clean-input" id="schedCron" placeholder="0 9 * * 1-5" />
            </div>
            <div class="field">
              <label>Modelo</label>
              <select class="clean-select" id="schedModel"></select>
            </div>
          </div>
          <div style="margin-top:14px;display:flex;justify-content:flex-end;">
            <button class="btn btn-primary" id="saveSchedBtn">Guardar tarea programada</button>
          </div>
        </div>

        <div class="card" id="notifCard">
          <div class="card-title">
            <span>Avisos al ejecutarse (Navegador, Telegram, Discord)</span>
            <button type="button" class="btn btn-sm" id="toggleNotifFormBtn">Configurar</button>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--text-soft);" id="notifSummaryBar">
            <span class="tag-soft" id="notifPushBadge">Navegador: pendiente</span>
            <span class="tag-soft" id="notifTgBadge">Telegram: inactivo</span>
            <span class="tag-soft" id="notifDcBadge">Discord: inactivo</span>
          </div>
          <div id="notifFormBody" style="display:none;margin-top:14px;padding-top:14px;border-top:1px solid var(--border);">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
              <div>
                <div style="font-size:13px;font-weight:500;">Notificaciones Push del navegador</div>
                <div style="font-size:11.5px;color:var(--muted);">Aviso nativo del sistema operativo cuando termina una tarea programada.</div>
              </div>
              <div style="display:flex;align-items:center;gap:8px;">
                <label class="switch"><input type="checkbox" id="notifPushChk" checked /><span class="slider"></span></label>
                <button type="button" class="btn btn-sm" id="reqPushPermBtn">Activar permiso</button>
                <button type="button" class="btn btn-sm" id="testPushBtn">Probar</button>
              </div>
            </div>

            <div style="padding-top:12px;border-top:1px solid var(--border);margin-bottom:14px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
                <span style="font-size:13px;font-weight:500;">Telegram Bot</span>
                <div style="display:flex;align-items:center;gap:8px;">
                  <label class="switch"><input type="checkbox" id="notifTgChk" /><span class="slider"></span></label>
                  <button type="button" class="btn btn-sm" id="testTgBtn">Probar Telegram</button>
                </div>
              </div>
              <div class="form-grid" style="margin-top:0;">
                <div class="field">
                  <label>Bot Token (@BotFather)</label>
                  <input class="clean-input" type="password" id="notifTgToken" placeholder="123456:ABC-DEF... (vacío para conservar)" />
                </div>
                <div class="field">
                  <label>Chat ID</label>
                  <input class="clean-input" id="notifTgChatId" placeholder="ej: 987654321" />
                </div>
              </div>
            </div>

            <div style="padding-top:12px;border-top:1px solid var(--border);">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
                <span style="font-size:13px;font-weight:500;">Discord Webhook</span>
                <div style="display:flex;align-items:center;gap:8px;">
                  <label class="switch"><input type="checkbox" id="notifDcChk" /><span class="slider"></span></label>
                  <button type="button" class="btn btn-sm" id="testDcBtn">Probar Discord</button>
                </div>
              </div>
              <div class="field">
                <label>Webhook URL</label>
                <input class="clean-input" type="password" id="notifDcWebhook" placeholder="https://discord.com/api/webhooks/... (vacío para conservar)" />
              </div>
            </div>

            <div style="margin-top:14px;display:flex;justify-content:flex-end;">
              <button type="button" class="btn btn-primary" id="saveNotifBtn">Guardar avisos</button>
            </div>
          </div>
        </div>

        <div class="sb-section-title" style="padding:0;margin-bottom:8px;"><span>Sugerencias</span></div>
        <div class="sug-list" id="schedSuggestions"></div>

        <div class="sb-section-title" style="padding:0;margin-bottom:8px;"><span>Mis tareas programadas</span></div>
        <div id="schedList"></div>
      </div>
    </section>

    <!-- VIEW 3: CONECTORES MCP -->
    <section class="view-panel" id="mcpsView">
      <div class="view-scroll">
        <div class="view-head">
          <div>
            <h1>Conectores MCP</h1>
            <p>Conecta en 1 clic los servidores <strong>Model Context Protocol</strong> más populares o añade uno personalizado (Stdio local o HTTP). Sus herramientas quedan disponibles automáticamente en el chat.</p>
          </div>
          <div class="seg-mini" id="mcpCatFilterSeg">
            <button type="button" data-cat="all" class="active">Todos</button>
            <button type="button" data-cat="Homelab">Homelab</button>
            <button type="button" data-cat="Web">Web</button>
            <button type="button" data-cat="Notas">Notas</button>
            <button type="button" data-cat="Productividad">Productividad</button>
            <button type="button" data-cat="Archivos">Archivos</button>
          </div>
        </div>

        <div class="sb-section-title" style="padding:0;margin-bottom:8px;"><span>Conexiones directas (MCPs populares)</span></div>
        <div class="mcp-catalog-grid" id="mcpCatalogGrid"></div>

        <div class="card">
          <div class="card-title">
            <span>Añadir servidor MCP personalizado</span>
            <div class="seg-mini" id="mcpTransportSeg">
              <button type="button" data-transport="stdio" class="active">Stdio (local)</button>
              <button type="button" data-transport="http">HTTP / Streamable</button>
            </div>
          </div>
          <div class="form-grid">
            <div class="field">
              <label>Nombre</label>
              <input class="clean-input" id="mcpName" placeholder="ej: filesystem, obsidian, github" />
            </div>
            <div class="field" id="mcpCmdField">
              <label>Comando</label>
              <input class="clean-input" id="mcpCommand" placeholder="ej: npx, uvx, python3" />
            </div>
            <div class="field" id="mcpArgsField">
              <label>Argumentos</label>
              <input class="clean-input" id="mcpArgs" placeholder="ej: -y @modelcontextprotocol/server-filesystem /ruta" />
            </div>
            <div class="field" id="mcpUrlField" style="display:none">
              <label>URL del servidor MCP</label>
              <input class="clean-input" id="mcpUrl" placeholder="http://127.0.0.1:3001/mcp" />
            </div>
          </div>
          <div class="field" style="margin-top:10px;">
            <label id="mcpExtraLabel">Variables de entorno opcionales (una por línea: CLAVE=valor)</label>
            <textarea class="clean-textarea" id="mcpExtra" rows="2" placeholder="TOKEN=..."></textarea>
          </div>
          <div style="margin-top:14px;display:flex;justify-content:flex-end;gap:8px;">
            <button class="btn btn-primary" id="saveMcpBtn">Añadir y conectar</button>
          </div>
        </div>

        <div class="mcp-search-head">
          <div class="sb-section-title" style="padding:0;margin-bottom:0;">
            <span>Servidores configurados</span>
            <span class="count-pill" id="mcpFilteredCount" style="margin-left:6px;">0</span>
          </div>
          <div class="search-wrap">
            <svg class="ic ic-sm" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
            <input class="search-box" id="mcpSearchInput" placeholder="Buscar servidor, /comando o herramienta..." />
          </div>
        </div>
        <div id="mcpList"></div>
      </div>
    </section>

    <!-- VIEW 4: PROYECTO AISLADO -->
    <section class="view-panel" id="projectView">
      <div class="view-scroll">
        <div class="view-head">
          <div>
            <h1 id="projViewTitle">Proyectos</h1>
            <p id="projViewSub">Agrupa conversaciones sobre un mismo tema con contexto compartido y totalmente aislado del resto de chats.</p>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;" id="projViewActions"></div>
        </div>

        <div class="card" id="projCreateCard" style="display:none;">
          <div class="card-title"><span>Nuevo proyecto aislado</span></div>
          <div class="form-grid" style="margin-top:0;">
            <div class="field">
              <label>Nombre del proyecto</label>
              <input class="clean-input" id="projNewName" placeholder="ej: Tesis IA, App Finanzas, Viaje Japón..." />
            </div>
            <div class="field">
              <label>Color</label>
              <div class="color-dots" id="projColorDots" style="padding-top:5px;">
                <button type="button" class="color-swatch active" data-color="#6ea8fe" style="background:#6ea8fe"></button>
                <button type="button" class="color-swatch" data-color="#34d399" style="background:#34d399"></button>
                <button type="button" class="color-swatch" data-color="#fbbf24" style="background:#fbbf24"></button>
                <button type="button" class="color-swatch" data-color="#c084fc" style="background:#c084fc"></button>
                <button type="button" class="color-swatch" data-color="#f87171" style="background:#f87171"></button>
                <button type="button" class="color-swatch" data-color="#38bdf8" style="background:#38bdf8"></button>
              </div>
            </div>
          </div>
          <div class="field" style="margin-top:10px;">
            <label>Descripción breve (opcional)</label>
            <input class="clean-input" id="projNewDesc" placeholder="Objetivo o alcance del proyecto..." />
          </div>
          <div class="field" style="margin-top:10px;">
            <div class="inst-label-row">
              <label>Instrucciones personalizadas del proyecto (se inyectan en cada chat del proyecto)</label>
              <button type="button" class="btn btn-sm" id="projNewFileBtn">Cargar archivo</button>
              <input type="file" id="projNewFileInput" accept=".txt,.md,.markdown,.pdf,.docx,.odt,.json,.yaml,.yml,.csv" style="display:none" />
            </div>
            <textarea class="clean-textarea" id="projNewInst" rows="3" placeholder="ej: Responde siempre en español técnico, prioriza Python 3.12 sin dependencias..."></textarea>
          </div>
          <div style="margin-top:14px;display:flex;justify-content:flex-end;gap:8px;">
            <button type="button" class="btn" id="cancelProjCreateBtn">Cancelar</button>
            <button type="button" class="btn btn-primary" id="saveProjCreateBtn">Crear proyecto</button>
          </div>
        </div>

        <div id="projDetailArea" style="display:none;">
          <div class="card">
            <div class="card-title">
              <span>Configuración e instrucciones del proyecto</span>
              <button type="button" class="btn btn-sm btn-primary" id="saveProjInstBtn">Guardar cambios</button>
            </div>
            <div class="form-grid" style="margin-top:0;">
              <div class="field">
                <label>Nombre del proyecto</label>
                <input class="clean-input" id="projEditName" placeholder="Nombre del proyecto..." />
              </div>
              <div class="field">
                <label>Color</label>
                <div class="color-dots" id="projEditColorDots" style="padding-top:5px;">
                  <button type="button" class="color-swatch" data-color="#6ea8fe" style="background:#6ea8fe"></button>
                  <button type="button" class="color-swatch" data-color="#34d399" style="background:#34d399"></button>
                  <button type="button" class="color-swatch" data-color="#fbbf24" style="background:#fbbf24"></button>
                  <button type="button" class="color-swatch" data-color="#c084fc" style="background:#c084fc"></button>
                  <button type="button" class="color-swatch" data-color="#f87171" style="background:#f87171"></button>
                  <button type="button" class="color-swatch" data-color="#38bdf8" style="background:#38bdf8"></button>
                </div>
              </div>
            </div>
            <div class="field" style="margin-top:10px;">
              <label>Descripción</label>
              <input class="clean-input" id="projEditDesc" placeholder="Descripción opcional del proyecto..." />
            </div>
            <div class="field" style="margin-top:10px;">
              <div class="inst-label-row">
                <label>Instrucciones (compartidas solo entre las conversaciones de este proyecto)</label>
                <button type="button" class="btn btn-sm" id="projEditFileBtn">Cargar archivo</button>
                <input type="file" id="projEditFileInput" accept=".txt,.md,.markdown,.pdf,.docx,.odt,.json,.yaml,.yml,.csv" style="display:none" />
              </div>
              <textarea class="clean-textarea" id="projEditInst" rows="4" placeholder="Instrucciones persistentes para este proyecto..."></textarea>
            </div>
          </div>
          <div class="card">
            <div class="card-title">
              <span>Documentos del proyecto (RAG local aislado)</span>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span class="tag-soft" id="projRagStatsBadge">RAG listo</span>
                <button type="button" class="btn btn-sm" id="projRagReindexBtn" title="Reconstruir índice RAG">Reindexar</button>
                <button type="button" class="btn btn-sm btn-primary" id="projDocUploadBtn">+ Subir documentos</button>
                <input type="file" id="projDocFileInput" multiple style="display:none" />
              </div>
            </div>
            <p style="margin:0 0 10px;font-size:12px;color:var(--muted);">Sube PDFs, DOCX, Markdown o código. Se indexan automáticamente en SQLite FTS5/RAG aislados para este proyecto y se recuperan solo los fragmentos relevantes en cada pregunta.</p>
            <div id="projDocsList"></div>
          </div>
          <div class="sb-section-title" style="padding:0;margin-bottom:8px;">
            <span>Conversaciones de este proyecto</span>
            <span class="count-pill" id="projConvCount">0</span>
          </div>
          <div id="projConvList"></div>
        </div>
      </div>
    </section>

    <!-- VIEW 5: MEMORIA DEL USUARIO -->
    <section class="view-panel" id="memoryView">
      <div class="view-scroll">
        <div class="view-head">
          <div>
            <h1>Memoria del usuario</h1>
            <p>Aprende de forma automática tus preferencias, stack, idioma o contexto a partir de tus conversaciones (nunca en chats temporales). Todo se guarda en local en <code>user_memory.json</code>.</p>
          </div>
          <div style="display:flex;align-items:center;gap:10px;">
            <label class="chk-label" style="font-size:13px;">
              <span>Aprender automáticamente</span>
              <label class="switch"><input type="checkbox" id="memEnabledChk" checked /><span class="slider"></span></label>
            </label>
            <button type="button" class="btn btn-sm btn-danger" id="clearMemBtn">Vaciar memoria</button>
          </div>
        </div>

        <div class="card">
          <div class="card-title"><span>Añadir recuerdo manualmente</span></div>
          <div class="form-grid" style="margin-top:0;grid-template-columns:1fr 160px auto;align-items:end;">
            <div class="field">
              <label>Qué quieres que recuerde sobre ti</label>
              <input class="clean-input" id="memFactInput" placeholder="ej: Prefiero respuestas concisas, sistema métrico y ejemplos prácticos" />
            </div>
            <div class="field">
              <label>Categoría</label>
              <select class="clean-select" id="memFactCat">
                <option value="perfil">Perfil</option>
                <option value="preferencia">Preferencia</option>
                <option value="tecnologia">Tecnología</option>
                <option value="proyecto">Proyecto</option>
                <option value="contexto" selected>Contexto</option>
              </select>
            </div>
            <button type="button" class="btn btn-primary" id="addMemFactBtn">Añadir</button>
          </div>
        </div>

        <div class="sb-section-title" style="padding:0;margin-bottom:8px;"><span>Recuerdos guardados</span></div>
        <div id="memFactList"></div>
      </div>
    </section>

    <!-- VIEW 6: PRIVACIDAD Y CONTROL TOTAL DE DATOS -->
    <section class="view-panel" id="privacyView">
      <div class="view-scroll">
        <div class="view-head">
          <div>
            <h1>Privacidad y tus datos</h1>
            <p>Todos tus datos son tuyos y viven únicamente en tu equipo o homelab (<strong>0 telemetría</strong>). Cuando borras algo, desaparece físicamente de las bases de datos y contextos (<code>secure_delete + VACUUM</code>).</p>
            <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;">
              <span class="tag-soft ok">100% local · Sin telemetría</span>
              <span class="tag-soft" id="privTotalSize">Calculando...</span>
            </div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary" id="exportDataBtn">Exportar mis datos (.zip)</button>
            <button type="button" class="btn" id="importDataBtn">Importar copia (.zip)</button>
            <input type="file" id="importDataInput" accept=".zip" style="display:none" />
          </div>
        </div>

        <div class="card">
          <div class="card-title"><span>Tus archivos en disco</span></div>
          <div id="privacyFilesList"></div>
        </div>

        <div class="card">
          <div class="card-title">
            <span>Borrado definitivo por categoría</span>
            <button type="button" class="btn btn-sm btn-danger" id="purgeAllDataBtn">Borrar TODOS mis datos</button>
          </div>
          <div id="privacyPurgeList"></div>
        </div>
      </div>
    </section>

    <!-- VIEW 7: NODOS HÍBRIDOS DE INFERENCIA -->
    <section class="view-panel" id="nodesView">
      <div class="view-scroll">
        <div class="view-head">
          <div>
            <h1>Nodos híbridos de inferencia</h1>
            <p>Ejecuta modelos grandes en tu portátil o PC con GPU mientras tus conversaciones, proyectos, memoria y MCPs siguen viviendo centralizados en este servidor.</p>
          </div>
          <button type="button" class="btn" id="refreshNodesBtn">Comprobar nodos</button>
        </div>

        <div class="card">
          <div class="card-title"><span>Cómo conectar tu equipo local (Modo Híbrido)</span></div>
          <p style="font-size:12.5px;color:var(--muted);line-height:1.5;margin:0 0 10px 0;">
            Arranca <code>llmctl on</code> en tu equipo con GPU y enlázalo por Tailscale o mediante puente SSH seguro sin abrir puertos:
          </p>
          <div style="font-size:12px;background:var(--bg-surface);border:1px solid var(--border);border-radius:10px;padding:10px 12px;font-family:var(--mono);line-height:1.6;">
            <div># 1. En tu equipo local (portátil/PC con GPU):</div>
            <div>llmctl node bridge usuario@servidor</div>
            <div style="margin-top:6px;"># 2. Regístralo aquí (o desde terminal):</div>
            <div>llmctl node add portatil http://127.0.0.1:18081</div>
          </div>
        </div>

        <div class="card">
          <div class="card-title"><span>Registrar nodo de inferencia</span></div>
          <div class="form-grid">
            <div class="field">
              <label>Nombre del nodo</label>
              <input class="clean-input" id="nodeNameInput" placeholder="ej: portatil, pc-gpu" />
            </div>
            <div class="field">
              <label>URL de su API (llama-server)</label>
              <input class="clean-input" id="nodeUrlInput" placeholder="http://127.0.0.1:18081 o http://192.168.1.50:8081" />
            </div>
            <div class="field">
              <label>API Key Bearer (opcional)</label>
              <input class="clean-input" id="nodeKeyInput" type="password" placeholder="tu-api-key-opcional" />
            </div>
            <div class="field">
              <label>SSH para rutas mixtas @nodo:/ruta (opcional)</label>
              <input class="clean-input" id="nodeSshInput" placeholder="ej: usuario@portatil" />
            </div>
          </div>
          <div style="margin-top:14px;display:flex;justify-content:flex-end;gap:8px;">
            <button type="button" class="btn btn-primary" id="saveNodeBtn">Añadir y probar</button>
          </div>
        </div>

        <div class="sb-section-title" style="padding:0;margin-bottom:8px;"><span>Nodos registrados</span></div>
        <div id="nodesList"></div>
      </div>
    </section>

    <!-- VIEW 8: GESTIÓN DE MODELOS -->
    <section class="view-panel" id="modelsView">
      <div class="view-scroll">
        <div class="view-head">
          <div>
            <h1>Modelos locales</h1>
            <p>Busca modelos GGUF en Hugging Face, añádelos con ajuste automático a tu hardware, optimiza presets existentes o edita sus parámetros de <code>models.ini</code>.</p>
          </div>
          <button type="button" class="btn" id="refreshModelsViewBtn">Actualizar</button>
        </div>

        <div class="card">
          <div class="card-title"><span>Buscar en Hugging Face o añadir preset</span></div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
            <input class="clean-input" id="hfSearchInput" style="flex:1;min-width:200px;" placeholder="Buscar GGUF en Hugging Face (ej: qwen3, gemma, llama)..." />
            <label class="chk-label"><input type="checkbox" id="hfTrustedChk" checked /><span>Solo verificados</span></label>
            <button type="button" class="btn btn-primary" id="hfSearchBtn">Buscar</button>
          </div>
          <div id="hfSearchResults" style="display:flex;flex-direction:column;gap:6px;"></div>
          <div class="form-grid" style="margin-top:12px;padding-top:12px;border-top:1px solid var(--border);">
            <div class="field">
              <label>Repo HF (org/modelo:quant) o ruta .gguf</label>
              <input class="clean-input" id="manualModelSpec" placeholder="ej: unsloth/Qwen3-8B-GGUF:Q4_K_M" />
            </div>
            <div class="field">
              <label>Alias (opcional)</label>
              <input class="clean-input" id="manualModelAlias" placeholder="ej: qwen3-8b" />
            </div>
          </div>
          <div style="margin-top:10px;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <label class="chk-label"><input type="checkbox" id="manualAutoTuneChk" checked /><span>Ajustar automáticamente a mi VRAM/RAM (auto-tune)</span></label>
            <button type="button" class="btn btn-primary" id="addManualModelBtn">Añadir preset</button>
          </div>
        </div>

        <div class="sb-section-title" style="padding:0;margin-bottom:8px;">
          <span>Presets configurados en models.ini</span>
          <span class="count-pill" id="modelsManageCount">0</span>
        </div>
        <div id="modelsManageList"></div>
      </div>
    </section>

    <!-- VIEW 9: DIAGNÓSTICO Y LOGS -->
    <section class="view-panel" id="healthView">
      <div class="view-scroll">
        <div class="view-head">
          <div>
            <h1>Diagnóstico y logs</h1>
            <p>Estado en vivo del entorno, slots activos de <code>llama-server</code>, índice RAG local y últimas líneas del registro del servidor.</p>
          </div>
          <button type="button" class="btn btn-primary" id="refreshHealthBtn">Actualizar</button>
        </div>

        <div class="card">
          <div class="card-title"><span>Comprobaciones del sistema</span></div>
          <div id="healthChecksList"></div>
        </div>

        <div class="card">
          <div class="card-title">
            <span>Slots activos e índice RAG</span>
            <span class="tag-soft" id="healthRagSummary">RAG</span>
          </div>
          <div id="healthSlotsList" style="font-size:12.5px;color:var(--text-soft);"></div>
        </div>

        <div class="card">
          <div class="card-title">
            <span>Últimas líneas de log</span>
            <span class="tag-soft" id="healthLogPath" style="font-family:var(--font-mono);"></span>
          </div>
          <pre class="log-box" id="healthLogBox">Cargando registros...</pre>
        </div>
      </div>
    </section>
  </main>

  <div class="toast-stack" id="toastStack"></div>

<script>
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
  schedSuggestions: [],
  schedFilter: 'all',
  notifCfg: null,
  notifEs: null,
  mcpServers: [],
  mcpCatalog: [],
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
  const low = txt.toLowerCase();
  if (low.includes('model limit reached')) return 'Límite de modelos en memoria alcanzado. Libera el modelo actual e inténtalo de nuevo.';
  if (low.includes('connection refused') || low.includes('errno 111') || low.includes('winerror 10061')) return 'No se pudo conectar con el servidor.';
  if (low.includes('timed out') || low.includes('timeout')) return 'El servidor tardó demasiado en responder.';
  if (low.includes('out of memory') || low.includes('cuda_error_out_of_memory')) return 'No hay suficiente memoria VRAM disponible.';
  txt = txt.replace(/^(?:Error de conexión con|Connection error (?:to|with))\s+https?:\/\/\S+\s*:\s*/i, '').trim();
  txt = txt.replace(/\[Errno\s+\d+\]\s*/ig, '').trim();
  const firstLine = txt.split('\n').map(l => l.trim()).find(Boolean) || txt;
  return firstLine.length > 200 ? `${firstLine.slice(0, 197).trimEnd()}...` : firstLine;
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
function safeUrl(u) { return /^https?:\/\//i.test(u) ? escHtml(u) : '#'; }
function fmtCtx(n) { if (!n || n <= 0) return ''; return n >= 1024 ? `${Math.round(n / 1024)}k ctx` : `${n} ctx`; }

function showToast(msg, type = 'ok') {
  const clean = type === 'err' ? cleanUiError(msg) : String(msg || '');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `${type === 'err' ? ICONS.x : ICONS.check}<span>${escHtml(clean)}</span>`;
  $('toastStack').appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateX(14px)';
    el.style.transition = 'opacity .2s ease, transform .2s ease';
    setTimeout(() => el.remove(), 220);
  }, 3000);
}

function switchView(view) {
  state.activeView = view;
  for (const b of document.querySelectorAll('.nav-btn')) b.classList.toggle('active', b.dataset.view === view);
  $('chatView').classList.toggle('active', view === 'chat');
  $('modelsView').classList.toggle('active', view === 'models');
  $('scheduledView').classList.toggle('active', view === 'scheduled');
  $('mcpsView').classList.toggle('active', view === 'mcps');
  $('projectView').classList.toggle('active', view === 'project');
  $('memoryView').classList.toggle('active', view === 'memory');
  $('privacyView').classList.toggle('active', view === 'privacy');
  $('nodesView').classList.toggle('active', view === 'nodes');
  $('healthView').classList.toggle('active', view === 'health');
  $('mainEl').classList.toggle('subview', view !== 'chat');
  if (isMobileViewport()) setSidebarOpen(false);
  updateTopModeIndicator();
  if (view === 'models') loadManagedModels();
  if (view === 'health') loadSystemHealth();
  if (view === 'scheduled') {
    $('schedNotifDot')?.classList.remove('show');
    loadSchedules();
    loadNotifications();
  }
  if (view === 'mcps') loadMcps();
  if (view === 'nodes') loadNodes();
  if (view === 'memory') loadMemory();
  if (view === 'privacy') loadPrivacy();
}

function exitEmptyState() {
  stopHeroTypewriter();
  $('mainEl').classList.remove('empty-state');
  $('hero')?.remove();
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
  updateTempChatUI();
  renderProjectsSidebar();
  renderConversationList();
  switchView('chat');
  $('mainEl').classList.add('empty-state');
  $('feed').innerHTML = `
    <div class="hero" id="hero">
      <h1><span id="heroTyped">¿Por dónde empezamos?</span><span class="type-caret" aria-hidden="true"></span></h1>
    </div>`;
  renderModelsUI();
  startHeroTypewriter();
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

function renderInline(text) {
  let out = escHtml(text);
  out = out.replace(/\[\[(\d+|D\d+|I\d+)\]\]\((https?:\/\/[^\s)]+)\)/g,
    (_, n, u) => `<a class="cite-pill" href="${safeUrl(u)}" target="_blank" rel="noopener noreferrer">[${n}]</a>`);
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    (_, lbl, u) => `<a href="${safeUrl(u)}" target="_blank" rel="noopener noreferrer">${lbl}</a>`);
  out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/~~([^~]+)~~/g, '<del>$1</del>');
  out = out.replace(/\*([^*]+)\*/g, '<em>$1</em>');
  return out;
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
    const hm = st.match(/^(#{1,4})\s+(.*)$/);
    if (hm) { const lvl = hm[1].length; html += `<h${lvl}>${renderInline(hm[2])}</h${lvl}>`; i++; continue; }
    if (st.startsWith('>')) {
      const qLines = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        qLines.push(lines[i].trim().replace(/^>\s?/, '')); i++;
      }
      html += `<blockquote>${qLines.map(renderInline).join('<br />')}</blockquote>`;
      continue;
    }
    if (st.includes('|') && i + 1 < lines.length && /^\|?(\s*:?-{3,}:?\s*\|)+/.test(lines[i+1].trim())) {
      const splitRow = (r) => r.trim().replace(/^\||\|$/g,'').split('|').map(c => c.trim());
      const head = splitRow(st); i += 2;
      let t = '<table><thead><tr>' + head.map(c => `<th>${renderInline(c)}</th>`).join('') + '</tr></thead><tbody>';
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        const row = splitRow(lines[i]);
        t += '<tr>' + row.map(c => `<td>${renderInline(c)}</td>`).join('') + '</tr>';
        i++;
      }
      html += t + '</tbody></table>';
      continue;
    }
    if (/^\s*[-*]\s+/.test(ln)) {
      html += '<ul>';
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        html += `<li>${renderInline(lines[i].replace(/^\s*[-*]\s+/, ''))}</li>`; i++;
      }
      html += '</ul>'; continue;
    }
    if (/^\s*\d+[.)]\s+/.test(ln)) {
      html += '<ol>';
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        html += `<li>${renderInline(lines[i].replace(/^\s*\d+[.)]\s+/, ''))}</li>`; i++;
      }
      html += '</ol>'; continue;
    }
    html += `<p>${renderInline(st)}</p>`; i++;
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

function getSelectedModelObj() {
  return ((state.cfg && state.cfg.models) || []).find(m => m.alias === state.selectedModel) || null;
}
function selectModel(alias) {
  const target = ((state.cfg && state.cfg.models) || []).find(m => m.alias === alias);
  if (!target) return;
  state.selectedModel = alias;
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
  return { cls: isLoaded ? 'loaded' : '', reason: isLoaded ? 'Cargado en VRAM' : 'Listo (sin cargar en VRAM)' };
}

function updateVramLivePill() {
  const pill = $('vramLivePill');
  const dot = $('vramLiveDot');
  const txt = $('vramLiveText');
  if (!pill || !dot || !txt) return;
  const hw = (state.cfg && state.cfg.hardware) || {};
  const models = (state.cfg && state.cfg.models) || [];
  const loaded = models.filter(m => !m.is_hybrid_node && m.router_status === 'loaded');
  const hasVram = hw.vram_total_gb > 0 && hw.vram_used_gb != null;
  if (!hasVram && !loaded.length) {
    pill.classList.remove('show');
    return;
  }
  pill.classList.add('show');
  pill.classList.toggle('busy', loaded.length > 0 || Boolean(state.loadingModelAlias));
  if (state.loadingModelAlias) {
    dot.className = 'status-dot warn pulse';
    txt.textContent = hasVram
      ? `${hw.vram_used_gb.toFixed(1)} / ${hw.vram_total_gb.toFixed(1)} GiB`
      : 'Cargando...';
  } else if (loaded.length) {
    dot.className = 'status-dot loaded';
    txt.textContent = hasVram
      ? `${hw.vram_used_gb.toFixed(1)} / ${hw.vram_total_gb.toFixed(1)} GiB`
      : `${loaded.length} en VRAM`;
  } else {
    dot.className = 'status-dot';
    txt.textContent = `${hw.vram_used_gb.toFixed(1)} / ${hw.vram_total_gb.toFixed(1)} GiB`;
  }
  const loadedNames = loaded.map(m => m.alias).join(', ');
  pill.title = loadedNames ? `En VRAM: ${loadedNames}` : 'Memoria VRAM de la GPU';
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
      const vramNote = (d.model_vram_gb && d.model_vram_gb > 0)
        ? ` (${Number(d.model_vram_gb).toFixed(1)} GiB VRAM)`
        : (d.hardware && d.hardware.vram_used_gb != null ? ` (${Number(d.hardware.vram_used_gb).toFixed(1)} GiB VRAM)` : '');
      showToast(`${alias} cargado en VRAM${vramNote}`);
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
    state.selectedModel = models.some(m => m.alias === state.cfg.default_model) ? state.cfg.default_model : models[0].alias;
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

  // Populate Scheduled model selector
  const schedSel = $('schedModel');
  const prevS = schedSel.value;
  schedSel.innerHTML = models.map(m => `<option value="${escHtml(m.alias)}">${escHtml(m.alias)}</option>`).join('');
  if (prevS && models.some(m => m.alias === prevS)) schedSel.value = prevS;
  else if (current) schedSel.value = current.alias;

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
    if (m.is_hybrid_node) {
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
    banner.innerHTML = `<span><strong>Modo híbrido activo (@ ${escHtml(selected.node_name || selected.node_slug)}):</strong> inferencia en tu nodo remoto, informes guardados en este servidor.</span>`;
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
      setGenerating(false);
      const report = JSON.parse(ev.data);
      planCard.remove();
      appendReportCard(report);
      loadHistory();
      refreshVramAndStatus();
      showToast('Investigación completada');
    });
    es.addEventListener('error', (ev) => {
      es.close();
      state.researchEs = null;
      setGenerating(false);
      live.classList.remove('streaming-md');
      const rawMsg = ev.data ? (JSON.parse(ev.data).message || 'Error') : 'Conexión cerrada';
      planCard.insertAdjacentHTML('beforeend', formatErrorBoxHtml(rawMsg));
    });
  };
}

function setGenerating(active) {
  state.isGenerating = Boolean(active);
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

function renderAssistantMsgNode(m, msgIndex, isLast) {
  const aDiv = document.createElement('div');
  aDiv.className = 'msg assistant';
  aDiv.dataset.msgIdx = String(msgIndex);
  const thHtml = m.thinking ? `<details class="thinking"><summary>Razonamiento</summary><pre class="th-body">${escHtml(m.thinking)}</pre></details>` : '';
  aDiv.innerHTML = `<div class="msg-role-bar"><span class="status-dot loaded"></span><span>${escHtml(m.model || state.selectedModel)}</span></div>${thHtml}<div class="md">${renderMarkdown(m.content || '')}</div>`;
  const actions = document.createElement('div');
  actions.className = 'msg-actions';
  const copyBtn = document.createElement('button');
  copyBtn.type = 'button';
  copyBtn.className = 'msg-act-btn';
  copyBtn.innerHTML = `${ICONS.copy}<span>Copiar</span>`;
  copyBtn.onclick = () => {
    navigator.clipboard?.writeText(m.content || '');
    showToast('Respuesta copiada');
  };
  actions.appendChild(copyBtn);
  if (isLast && msgIndex > 0 && state.messages[msgIndex - 1]?.role === 'user') {
    const regenBtn = document.createElement('button');
    regenBtn.type = 'button';
    regenBtn.className = 'msg-act-btn';
    regenBtn.title = 'Volver a generar esta respuesta';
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
    lines.push(who, '', String(m.content || ''), '');
  }
  const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${title.replace(/[^a-zA-Z0-9_-]+/g, '-').slice(0, 48) || 'chat'}.md`;
  a.click();
  URL.revokeObjectURL(a.href);
  showToast('Conversación exportada (.md)');
}

function renderFeedFromState() {
  const feed = $('feed');
  feed.innerHTML = '';
  if (!state.messages.length) {
    $('mainEl').classList.add('empty-state');
    feed.innerHTML = `
      <div class="hero" id="hero">
        <h1><span id="heroTyped">¿Por dónde empezamos?</span><span class="type-caret" aria-hidden="true"></span></h1>
      </div>`;
    startHeroTypewriter();
    updateCtxUsagePill();
    return;
  }
  exitEmptyState();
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
    <div class="msg-role-bar"><span class="status-dot loaded pulse"></span><span>${escHtml(model)}</span></div>
    <div class="mcp-activity"></div>
    <details class="thinking" style="display:none"><summary>Razonamiento</summary><pre class="th-body"></pre></details>
    <div class="typing-dots"><span></span><span></span><span></span></div>
    <div class="md"></div>`;
  $('feed').appendChild(aDiv);
  const roleDot = aDiv.querySelector('.status-dot');
  const mcpAct = aDiv.querySelector('.mcp-activity');
  const thBox = aDiv.querySelector('.thinking');
  const thPre = aDiv.querySelector('.th-body');
  const dots = aDiv.querySelector('.typing-dots');
  const mdDiv = aDiv.querySelector('.md');
  $('feed').scrollTop = $('feed').scrollHeight;

  state.attachments = []; renderChips();

  const abortCtrl = new AbortController();
  state.chatAbortCtrl = abortCtrl;
  setGenerating(true);

  let full = '', thinking = '', wasAborted = false, sawFirstEvent = false;
  try {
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
    const scheduleStreamRender = () => {
      if (renderRaf) return;
      renderRaf = requestAnimationFrame(() => {
        renderRaf = null;
        const pinned = isFeedNearBottom();
        if (thinking) thPre.textContent = thinking;
        if (full) mdDiv.innerHTML = renderMarkdown(full);
        scrollFeedIfPinned(pinned);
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
          continue;
        }
        if (!sawFirstEvent && (evName === 'token' || evName === 'thinking')) {
          sawFirstEvent = true;
          refreshVramAndStatus();
        }
        if (evName === 'tool') {
          const pinned = isFeedNearBottom();
          dots.style.display = 'none';
          const pillId = `mcp_${data.server}_${data.tool}`.replace(/[^a-zA-Z0-9_]/g, '_');
          let pill = mcpAct.querySelector(`#${pillId}`);
          if (!pill) { pill = document.createElement('span'); pill.id = pillId; mcpAct.appendChild(pill); }
          pill.className = `mcp-pill ${data.status === 'done' ? 'done' : ''}`;
          pill.innerHTML = `${data.status === 'done' ? ICONS.check : ICONS.loader}<span>MCP ${escHtml(data.server)} · ${escHtml(data.tool)}</span>`;
          scrollFeedIfPinned(pinned);
        } else if (evName === 'thinking') {
          dots.style.display = 'none';
          thBox.style.display = 'block';
          thinking += data.text || '';
          scheduleStreamRender();
        } else if (evName === 'token') {
          dots.style.display = 'none';
          mdDiv.classList.add('streaming-md');
          full += data.text || '';
          scheduleStreamRender();
        } else if (evName === 'error') {
          const pinned = isFeedNearBottom();
          dots.style.display = 'none';
          mdDiv.innerHTML = formatErrorBoxHtml(data.message);
          scrollFeedIfPinned(pinned);
        }
      }
    }
    if (renderRaf) {
      cancelAnimationFrame(renderRaf);
      renderRaf = null;
    }
    const pinnedEnd = isFeedNearBottom();
    if (thinking) thPre.textContent = thinking;
    if (full) mdDiv.innerHTML = renderMarkdown(full);
    scrollFeedIfPinned(pinnedEnd);
  } catch (err) {
    if (err && err.name === 'AbortError') {
      wasAborted = true;
    } else {
      dots.style.display = 'none';
      mdDiv.innerHTML = formatErrorBoxHtml(err?.message || 'Error de conexión');
    }
  } finally {
    state.chatAbortCtrl = null;
    setGenerating(false);
    dots.style.display = 'none';
    mdDiv.classList.remove('streaming-md');
    roleDot.classList.remove('pulse');
  }

  if (wasAborted) {
    if (full) {
      const stopNote = document.createElement('div');
      stopNote.className = 'msg-stopped-tag';
      stopNote.textContent = 'Respuesta detenida.';
      aDiv.appendChild(stopNote);
      state.messages.push({ role: 'assistant', content: full, thinking, model });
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
  } else if (full) {
    state.messages.push({ role: 'assistant', content: full, thinking, model });
    renderFeedFromState();
    await persistCurrentConversation(model);
  }
  refreshVramAndStatus();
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
      if (d.conversation && d.conversation.id) state.currentConvId = d.conversation.id;
      loadConversations();
      if (state.activeProjectId) {
        state.openProjectFolders[state.activeProjectId] = true;
        loadProjects();
        loadProjectFolderConversations(state.activeProjectId);
      }
    }
  } catch (_) {}
}

async function loadConversations() {
  try {
    const q = ($('convFilter')?.value || '').trim();
    const qs = new URLSearchParams({ limit: String(state.convLimit), offset: '0', project_id: '' });
    if (q) qs.set('q', q);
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
  if (!items.length) {
    list.innerHTML = '<div style="font-size:12px;color:var(--muted);padding:6px 8px;">Sin conversaciones guardadas</div>';
    return;
  }
  for (const c of items) {
    const item = document.createElement('div');
    item.className = `history-item ${c.id === state.currentConvId ? 'active' : ''}`;
    const body = document.createElement('div');
    body.className = 'history-body';
    body.innerHTML = `<div class="history-title">${escHtml(c.title)}</div><div class="history-meta">${escHtml(c.model || 'chat')} · ${c.message_count || 0} msgs</div>`;
    body.onclick = () => openConversation(c.id);
    const delBtn = document.createElement('button');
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
    item.append(body, delBtn);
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
async function loadSchedules() {
  const res = await fetch('/api/schedules');
  const data = await res.json();
  state.schedTasks = data.tasks || [];
  state.schedSuggestions = data.suggestions || [];
  if (data.storage_path && $('schedStorageHint')) {
    $('schedStorageHint').title = `Base de datos dedicada: ${data.storage_path}`;
  }
  const activeCount = state.schedTasks.filter(t => t.enabled).length;
  $('schedCount').textContent = String(activeCount);
  $('schedCount').classList.toggle('ok', activeCount > 0);
  renderSchedules();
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
  const filtered = state.schedTasks.filter(t =>
    state.schedFilter === 'all' ? true : (state.schedFilter === 'active' ? t.enabled : !t.enabled)
  );
  if (!filtered.length) {
    list.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">No hay tareas programadas en este filtro. Elige una sugerencia o crea una arriba.</div>';
    return;
  }
  for (const t of filtered) {
    const card = document.createElement('div');
    card.className = 'item-card';
    const isOpen = Boolean(state.openSchedRuns[t.id]);
    const stBadge = t.last_status === 'ok' ? '<span class="tag-soft ok">OK</span>'
      : (t.last_status === 'error' ? '<span class="tag-soft err">Error</span>'
      : (t.last_status === 'running' ? '<span class="tag-soft on">Ejecutando...</span>' : '<span class="tag-soft">Pendiente</span>'));
    card.innerHTML = `
      <div class="item-top">
        <div>
          <div style="font-size:14px;font-weight:600;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span>${escHtml(t.title)}</span>
            <span class="tag-soft on">${escHtml(t.schedule_label)}</span>
            ${stBadge}
          </div>
          <div style="font-size:12.5px;color:var(--text-soft);margin-top:5px;">${escHtml(t.prompt)}</div>
          <div style="font-size:11.5px;color:var(--muted);margin-top:5px;">Modelo: ${escHtml(t.model || '-')} ${t.last_run_at ? `· Última ejecución: ${escHtml(t.last_run_at)}` : ''}</div>
        </div>
        <div class="item-actions">
          <label class="switch" title="Activar / Pausar"><input type="checkbox" ${t.enabled ? 'checked' : ''} class="tog-chk" /><span class="slider"></span></label>
          <button class="btn btn-sm run-btn">${ICONS.play}<span>Ejecutar ahora</span></button>
          <button class="btn btn-sm runs-btn ${isOpen ? 'btn-primary' : ''}"><span>Historial</span></button>
          <button class="btn btn-sm btn-danger del-btn">${ICONS.trash}</button>
        </div>
      </div>
      <div class="sched-runs-drawer ${isOpen ? 'open' : ''}"></div>`;
    const drawer = card.querySelector('.sched-runs-drawer');
    const runsBtn = card.querySelector('.runs-btn');

    card.querySelector('.tog-chk').onchange = async (e) => {
      await fetch(`/api/schedules/${t.id}/toggle`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: e.target.checked }),
      });
      showToast(e.target.checked ? 'Tarea activada' : 'Tarea pausada');
      loadSchedules();
    };
    card.querySelector('.run-btn').onclick = async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Ejecutando...</span>`;
      const r = await fetch(`/api/schedules/${t.id}/run`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const d = await r.json();
      btn.disabled = false; btn.innerHTML = `${ICONS.play}<span>Ejecutar ahora</span>`;
      if (r.ok && d.run) {
        showToast(d.run.status === 'ok' ? 'Tarea ejecutada con éxito' : 'Tarea finalizada con error', d.run.status === 'ok' ? 'ok' : 'err');
        state.openSchedRuns[t.id] = true;
        delete state.schedRunsCache[t.id];
        await loadSchedules();
      }
    };
    runsBtn.onclick = async () => {
      const nextOpen = !state.openSchedRuns[t.id];
      state.openSchedRuns[t.id] = nextOpen;
      drawer.classList.toggle('open', nextOpen);
      runsBtn.classList.toggle('btn-primary', nextOpen);
      if (nextOpen) {
        await loadAndRenderTaskRuns(t, drawer);
      }
    };
    card.querySelector('.del-btn').onclick = async () => {
      await fetch(`/api/schedules/${t.id}`, { method: 'DELETE' });
      delete state.openSchedRuns[t.id];
      delete state.schedRunsCache[t.id];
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
  drawer.innerHTML = `<div style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:6px;">${ICONS.loader}<span>Cargando historial...</span></div>`;
  try {
    const res = await fetch(`/api/schedules/${task.id}/runs`);
    const data = await res.json();
    const runs = data.runs || [];
    state.schedRunsCache[task.id] = runs;
    renderTaskRunsDrawer(task, drawer, runs);
  } catch (_) {
    drawer.innerHTML = '<div style="font-size:12px;color:var(--err);">Error cargando historial.</div>';
  }
}

function renderTaskRunsDrawer(task, drawer, runs) {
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
    await fetch(`/api/schedules/${task.id}/runs`, { method: 'DELETE' });
    state.schedRunsCache[task.id] = [];
    renderTaskRunsDrawer(task, drawer, []);
    showToast('Historial de la tarea borrado');
  };
  drawer.appendChild(head);

  for (const r of runs) {
    const det = document.createElement('details');
    det.className = 'run-item';
    const preview = String(r.output_md || '').replace(/[#*`>_~]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 110);
    const badgeCls = r.status === 'ok' ? 'ok' : 'err';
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
        <div class="md">${renderMarkdown(r.output_md || '')}</div>
      </div>`;
    det.querySelector('.del-run-btn').onclick = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      await fetch(`/api/schedules/runs/${r.id}`, { method: 'DELETE' });
      const next = (state.schedRunsCache[task.id] || runs).filter(x => x.id !== r.id);
      state.schedRunsCache[task.id] = next;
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

function updateSchedPresetFields() {
  const p = $('schedPreset').value;
  $('schedTimeField').style.display = (p === 'custom') ? 'none' : 'flex';
  $('schedDayField').style.display = (p === 'weekly') ? 'flex' : 'none';
  $('schedCronField').style.display = (p === 'custom') ? 'flex' : 'none';
}

/* Notifications (Browser Push, Telegram Bot, Discord Webhook) */
function renderNotificationBadges() {
  const n = state.notifCfg || {};
  const perm = ('Notification' in window) ? Notification.permission : 'unsupported';
  const pushOk = Boolean(n.browser_push_enabled) && perm === 'granted';
  const pushB = $('notifPushBadge');
  if (pushB) {
    pushB.className = `tag-soft ${pushOk ? 'ok' : ''}`;
    pushB.textContent = perm === 'unsupported' ? 'Navegador: no soportado'
      : (pushOk ? 'Navegador: activo' : (perm === 'denied' ? 'Navegador: bloqueado' : 'Navegador: sin permiso'));
  }
  const tgOk = Boolean(n.telegram_enabled && n.telegram_has_token && n.telegram_chat_id);
  const tgB = $('notifTgBadge');
  if (tgB) {
    tgB.className = `tag-soft ${tgOk ? 'ok' : ''}`;
    tgB.textContent = tgOk ? 'Telegram: conectado' : 'Telegram: inactivo';
  }
  const dcOk = Boolean(n.discord_enabled && n.discord_has_webhook);
  const dcB = $('notifDcBadge');
  if (dcB) {
    dcB.className = `tag-soft ${dcOk ? 'ok' : ''}`;
    dcB.textContent = dcOk ? 'Discord: conectado' : 'Discord: inactivo';
  }
}

async function loadNotifications() {
  try {
    const r = await fetch('/api/notifications/config');
    const d = await r.json();
    state.notifCfg = d.notifications || {};
    $('notifPushChk').checked = Boolean(state.notifCfg.browser_push_enabled);
    $('notifTgChk').checked = Boolean(state.notifCfg.telegram_enabled);
    $('notifTgChatId').value = state.notifCfg.telegram_chat_id || '';
    $('notifTgToken').placeholder = state.notifCfg.telegram_has_token
      ? 'Token guardado (deja vacío para conservar)' : '123456:ABC-DEF...';
    $('notifDcChk').checked = Boolean(state.notifCfg.discord_enabled);
    $('notifDcWebhook').placeholder = state.notifCfg.discord_has_webhook
      ? 'Webhook guardado (deja vacío para conservar)' : 'https://discord.com/api/webhooks/...';
    renderNotificationBadges();
  } catch (_) {}
}

function connectNotificationStream() {
  if (state.notifEs) return;
  try {
    const es = new EventSource('/api/notifications/events');
    state.notifEs = es;
    es.addEventListener('scheduled_done', (ev) => {
      const d = JSON.parse(ev.data || '{}');
      const ok = d.status === 'ok';
      showToast(`Programado: ${d.title || 'Tarea'} (${ok ? 'OK' : 'Error'})`, ok ? 'ok' : 'err');
      if (state.activeView !== 'scheduled') $('schedNotifDot')?.classList.add('show');
      else loadSchedules();
      if (('Notification' in window) && Notification.permission === 'granted' && (!state.notifCfg || state.notifCfg.browser_push_enabled !== false)) {
        try {
          const n = new Notification(`llmctl · ${d.title || 'Tarea ejecutada'}`, {
            body: d.preview || 'La tarea programada ha finalizado.',
            icon: '/favicon.svg',
          });
          n.onclick = () => { window.focus(); switchView('scheduled'); };
        } catch (_) {}
      }
    });
    es.addEventListener('memory_updated', (ev) => {
      const d = JSON.parse(ev.data || '{}');
      loadMemory();
      if (d.added > 0) {
        showToast(`Memoria actualizada (+${d.added})`);
      }
    });
  } catch (_) {}
}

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
  const items = state.mcpCatalog.filter(c => state.mcpCatFilter === 'all' || c.category === state.mcpCatFilter);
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
        <span style="display:flex;gap:4px;align-items:center;">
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
        const raw = prompt(`Añadir nueva(s) ruta(s) a «${s.name}» (separadas por coma):`, '/home/usuario/carpeta');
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
    body.innerHTML = `<div class="history-title">${escHtml(r.topic)}</div><div class="history-meta">${escHtml(r.alias)} · Rigor ${r.rigor_level}/5</div>`;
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
          ci.innerHTML = `<span class="proj-child-title" title="${escHtml(c.title)}">${escHtml(c.title)}</span><button type="button" class="history-del" title="Eliminar conversación">${ICONS.trash}</button>`;
          ci.onclick = () => openConversation(c.id);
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
          <div style="font-size:11.5px;color:var(--muted);margin-top:3px;">${escHtml(c.model || 'chat')} · ${c.message_count || 0} msgs · ${escHtml(c.updated_at || '')}</div>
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

/* Slash `/` Command Autocomplete (/learn + general MCP connectors) */
function buildSlashCandidates(query) {
  const q = String(query || '').toLowerCase();
  const out = [
    {
      cmd: '/learn',
      desc: 'Guardar un recuerdo en tu memoria personal (/learn <dato> o /learn)',
    },
  ];
  const activeMcps = state.mcpServers.filter(s => s.enabled && s.last_status === 'connected' && s.slug);
  for (const s of activeMcps) {
    const cnt = s.tool_count || (s.tools || []).length;
    out.push({
      cmd: `/${s.slug}`,
      desc: `${s.name} · ${cnt} ${cnt === 1 ? 'herramienta' : 'herramientas'} (el modelo decide)`,
    });
  }
  if (!q || q === '/') return out.slice(0, 14);
  return out.filter(item =>
    item.cmd.toLowerCase().includes(q) || item.desc.toLowerCase().includes(q.slice(1))
  ).slice(0, 14);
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
  head.innerHTML = '<span>Comandos (/learn y conectores MCP)</span><span>Tab / Enter</span>';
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
  } catch (_) {}
}

function renderMemoryView() {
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

async function loadPrivacy() {
  try {
    const res = await fetch('/api/privacy/inventory');
    if (!res.ok) return;
    const inv = await res.json();
    renderPrivacyView(inv);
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
        if (!window.confirm(`¿Borrar definitivamente «${sc.label}» de las bases de datos y contextos? Esta acción no se puede deshacer.`)) return;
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
  loadProjects();
  loadConversations();
  loadHistory();
  loadSchedules();
  loadNotifications();
  loadMcps();
  loadNodes();
  loadMemory();
  connectNotificationStream();
  startHeroTypewriter();
}

async function loadNodes() {
  try {
    const r = await fetch('/api/nodes');
    if (!r.ok) return;
    const d = await r.json();
    state.nodes = d.nodes || [];
    const online = state.nodes.filter(n => n.enabled && n.last_status === 'online').length;
    if ($('nodesCount')) $('nodesCount').textContent = String(online || state.nodes.length);
    renderNodes();
  } catch (_) {}
}

function renderNodes() {
  const box = $('nodesList');
  if (!box) return;
  box.innerHTML = '';
  if (!state.nodes.length) {
    box.innerHTML = '<div class="card" style="text-align:center;color:var(--muted);font-size:13px;">Aún no hay nodos híbridos registrados. Añade tu portátil o PC con GPU arriba para correr modelos pesados en local guardando todo en este servidor.</div>';
    return;
  }
  for (const n of state.nodes) {
    const row = document.createElement('div');
    row.className = 'item-row';
    const isOnline = n.last_status === 'online';
    const dotCls = isOnline ? 'loaded' : (n.last_status === 'offline' ? 'err' : '');
    const statusBadge = isOnline
      ? `<span class="tag-soft ok">Online · ${n.model_count || 0} modelos</span>`
      : (n.last_status === 'offline' ? '<span class="tag-soft warn">Offline</span>' : '<span class="tag-soft">Sin probar</span>');
    const modelsHtml = (n.models && n.models.length)
      ? `<div class="tool-list">${n.models.map(m => `<span class="tool-badge">${escHtml(m)}@${escHtml(n.slug)}</span>`).join('')}</div>`
      : '';
    row.innerHTML = `
      <div class="item-row-head">
        <div class="item-row-title">
          <span class="status-dot ${dotCls}"></span>
          <strong>${escHtml(n.name)}</strong>
          <span class="tool-badge">@${escHtml(n.slug)}</span>
          ${statusBadge}
        </div>
        <div class="item-row-actions">
          <label class="switch" title="Activar/desactivar nodo">
            <input type="checkbox" ${n.enabled ? 'checked' : ''} class="node-toggle" />
            <span class="slider"></span>
          </label>
          <button type="button" class="btn btn-sm node-test-btn">Probar</button>
          <button type="button" class="btn btn-sm btn-danger node-del-btn" title="Eliminar">${ICONS.trash}</button>
        </div>
      </div>
      <div class="item-row-sub">${escHtml(n.api_url)}</div>
      ${n.last_error ? formatErrorBoxHtml(n.last_error) : ''}
      ${modelsHtml}`;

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
      if (!confirm(`¿Eliminar el nodo híbrido «${n.name}»?`)) return;
      await fetch(`/api/nodes/${n.id}`, { method: 'DELETE' });
      showToast('Nodo eliminado');
      await loadNodes();
      await refreshConfigOnly();
    };
    box.appendChild(row);
  }
}

// Event bindings
$('navChat').onclick = () => resetToEmptyState({ keepProject: false });
$('navScheduled').onclick = () => switchView('scheduled');
$('navMcps').onclick = () => switchView('mcps');
$('navNodes').onclick = () => switchView('nodes');
$('navMemory').onclick = () => switchView('memory');
$('navPrivacy').onclick = () => switchView('privacy');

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
  if (!name || !api_url) return showToast('Indica nombre y URL del nodo', 'err');
  const btn = $('saveNodeBtn');
  btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Probando...</span>`;
  const r = await fetch('/api/nodes', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, api_url, api_key, ssh_target, auto_test: true }),
  });
  const d = await r.json();
  btn.disabled = false; btn.textContent = 'Añadir y probar';
  if (!r.ok) return showToast(d.error || 'Error guardando nodo', 'err');
  $('nodeNameInput').value = '';
  $('nodeUrlInput').value = '';
  $('nodeKeyInput').value = '';
  if ($('nodeSshInput')) $('nodeSshInput').value = '';
  const ok = d.node && d.node.last_status === 'online';
  showToast(ok ? `Nodo ${d.node.name} conectado (${d.node.model_count} modelos)` : `Nodo ${d.node.name} guardado (offline ahora)`, ok ? 'ok' : 'err');
  await loadNodes();
  await refreshConfigOnly();
};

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
  if (!window.confirm('¿Borrar ABSOLUTAMENTE TODOS tus datos locales (conversaciones, proyectos, memoria, informes, tareas programadas y MCPs) de forma física e irreversible?')) return;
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
$('refreshBtn').onclick = () => { init(); showToast('Estado actualizado'); };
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

$('toggleNotifFormBtn').onclick = () => {
  const box = $('notifFormBody');
  const open = box.style.display === 'none';
  box.style.display = open ? 'block' : 'none';
  $('toggleNotifFormBtn').textContent = open ? 'Ocultar' : 'Configurar';
};
$('reqPushPermBtn').onclick = async () => {
  if (!('Notification' in window)) return showToast('Tu navegador no soporta Notification API', 'err');
  const perm = await Notification.requestPermission();
  renderNotificationBadges();
  showToast(perm === 'granted' ? 'Notificaciones del navegador activadas' : `Permiso: ${perm}`, perm === 'granted' ? 'ok' : 'err');
};
$('saveNotifBtn').onclick = async () => {
  const payload = {
    browser_push_enabled: $('notifPushChk').checked,
    telegram_enabled: $('notifTgChk').checked,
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
  renderNotificationBadges();
  showToast('Configuración de avisos guardada');
};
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
$('testPushBtn').onclick = () => testNotifChannel('browser');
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

$('saveSchedBtn').onclick = async () => {
  const payload = {
    title: $('schedTitle').value.trim(),
    prompt: $('schedPrompt').value.trim(),
    preset: $('schedPreset').value,
    time: $('schedTime').value,
    weekday: Number($('schedWeekday').value),
    custom_cron: $('schedCron').value.trim(),
    mode: 'chat',
    model: $('schedModel').value || state.selectedModel,
  };
  const r = await fetch('/api/schedules', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.error || 'Error guardando tarea', 'err');
  $('schedTitle').value = ''; $('schedPrompt').value = '';
  showToast('Tarea programada guardada');
  loadSchedules();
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
function syncChatOptsUI() {
  $('chatTempCustomChk').checked = state.chatTempCustom;
  $('chatTempRange').value = String(state.chatTemp);
  $('chatTempRange').disabled = !state.chatTempCustom;
  $('chatTempVal').textContent = state.chatTempCustom ? state.chatTemp.toFixed(2) : 'Por defecto';
  $('chatSysPromptInput').value = state.chatSystemPrompt;
  $('chatOptsBtn').classList.toggle('active', state.chatTempCustom || Boolean(state.chatSystemPrompt.trim()));
  updateCtxUsagePill();
}
$('chatTempCustomChk').onchange = (e) => { state.chatTempCustom = e.target.checked; syncChatOptsUI(); };
$('chatTempRange').oninput = (e) => { state.chatTemp = parseFloat(e.target.value); state.chatTempCustom = true; syncChatOptsUI(); };
$('chatSysPromptInput').oninput = (e) => { state.chatSystemPrompt = e.target.value || ''; syncChatOptsUI(); };
$('resetChatOptsBtn').onclick = () => { state.chatTempCustom = false; state.chatTemp = 0.7; state.chatSystemPrompt = ''; syncChatOptsUI(); showToast('Ajustes de sesión restablecidos'); };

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
  try {
    const r = await fetch('/api/models/presets');
    if (!r.ok) return;
    const d = await r.json();
    state.managedPresets = d.presets || [];
    if ($('modelsManageCount')) $('modelsManageCount').textContent = String(state.managedPresets.length);
    if ($('modelsNavCount')) $('modelsNavCount').textContent = String(state.managedPresets.length);
    renderManagedModels();
  } catch (_) {}
}

function renderManagedModels() {
  const box = $('modelsManageList');
  if (!box) return;
  box.innerHTML = '';
  if (!state.managedPresets.length) {
    box.innerHTML = '<div class="card" style="color:var(--muted);font-size:13px;">No hay modelos configurados todavía. Busca uno en Hugging Face arriba para añadirlo.</div>';
    return;
  }
  for (const m of state.managedPresets) {
    const opts = m.options || {};
    const isLoaded = m.router_status === 'loaded';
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
          <button type="button" class="btn btn-sm mod-vram">${isLoaded ? 'Liberar' : 'Cargar'}</button>
          <button type="button" class="btn btn-sm mod-tune" title="Calcular ajuste óptimo a tu hardware">Auto-tune</button>
          <button type="button" class="btn btn-sm mod-edit">${ICONS.edit}<span>Editar</span></button>
          <button type="button" class="btn btn-sm btn-danger mod-del">${ICONS.trash}</button>
        </div>
      </div>
      <div class="mcp-edit-panel mod-edit-panel" style="display:none;">
        <div class="form-grid" style="margin-top:0;">
          <div class="field"><label>ctx-size</label><input class="clean-input mod-ed-ctx" value="${escHtml(opts['ctx-size'] || '')}" placeholder="ej: 32768" /></div>
          <div class="field"><label>n-gpu-layers</label><input class="clean-input mod-ed-ngl" value="${escHtml(opts['n-gpu-layers'] || '')}" placeholder="ej: 99" /></div>
          <div class="field"><label>temp</label><input class="clean-input mod-ed-temp" value="${escHtml(opts['temp'] || '')}" placeholder="ej: 0.7" /></div>
          <div class="field"><label>threads</label><input class="clean-input mod-ed-thr" value="${escHtml(opts['threads'] || '')}" placeholder="ej: 8" /></div>
          <div class="field"><label>cache-type-k / v</label><input class="clean-input mod-ed-kv" value="${escHtml(opts['cache-type-k'] || '')}" placeholder="f16, q8_0, q4_0" /></div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-sm mod-ed-cancel">Cancelar</button>
          <button type="button" class="btn btn-sm btn-primary mod-ed-save">Guardar en models.ini</button>
        </div>
      </div>`;
    card.querySelector('.mod-vram').onclick = async (e) => {
      if (isLoaded) await unloadModelVram(m.alias, e.currentTarget);
      else await loadModelVram(m.alias, e.currentTarget);
      loadManagedModels();
    };
    card.querySelector('.mod-tune').onclick = async (e) => {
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
    card.querySelector('.mod-edit').onclick = () => { panel.style.display = panel.style.display === 'none' ? 'flex' : 'none'; };
    card.querySelector('.mod-ed-cancel').onclick = () => { panel.style.display = 'none'; };
    card.querySelector('.mod-ed-save').onclick = async () => {
      const kv = card.querySelector('.mod-ed-kv').value.trim();
      const options = {
        'ctx-size': card.querySelector('.mod-ed-ctx').value.trim(),
        'n-gpu-layers': card.querySelector('.mod-ed-ngl').value.trim(),
        'temp': card.querySelector('.mod-ed-temp').value.trim(),
        'threads': card.querySelector('.mod-ed-thr').value.trim(),
        'cache-type-k': kv,
        'cache-type-v': kv,
      };
      const r = await fetch(`/api/models/${encodeURIComponent(m.alias)}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ options }),
      });
      const d = await r.json();
      if (!r.ok) return showToast(d.error || 'Error guardando preset', 'err');
      showToast(`Parámetros de ${m.alias} actualizados`);
      loadManagedModels();
      refreshConfigOnly();
    };
    card.querySelector('.mod-del').onclick = async () => {
      if (!confirm(`¿Eliminar el preset «${m.alias}» de models.ini?`)) return;
      const r = await fetch(`/api/models/${encodeURIComponent(m.alias)}`, { method: 'DELETE' });
      const d = await r.json();
      if (!r.ok) return showToast(d.error || 'Error eliminando preset', 'err');
      showToast(`Preset ${m.alias} eliminado`);
      loadManagedModels();
      refreshConfigOnly();
    };
    box.appendChild(card);
  }
}

async function searchHfModels() {
  const q = $('hfSearchInput').value.trim();
  const trusted = $('hfTrustedChk').checked ? '1' : '0';
  const btn = $('hfSearchBtn');
  const box = $('hfSearchResults');
  btn.disabled = true; btn.innerHTML = `${ICONS.loader}<span>Buscando...</span>`;
  box.innerHTML = '';
  try {
    const r = await fetch(`/api/models/search?q=${encodeURIComponent(q)}&trusted=${trusted}&limit=10`);
    const d = await r.json();
    if (!r.ok) { showToast(d.error || 'Error consultando Hugging Face', 'err'); return; }
    const results = d.results || [];
    if (!results.length) {
      box.innerHTML = '<div style="font-size:12.5px;color:var(--muted);">Sin resultados GGUF para esa búsqueda.</div>';
      return;
    }
    for (const item of results) {
      const row = document.createElement('div');
      row.className = 'priv-row';
      row.innerHTML = `
        <div style="min-width:0;flex:1;">
          <div style="font-size:13px;font-weight:600;display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span>${escHtml(item.repo_id)}</span>
            ${item.trusted ? '<span class="tag-soft ok">Verificado</span>' : ''}
            ${item.profile ? `<span class="tag-soft">${escHtml(item.profile)}</span>` : ''}
          </div>
          <div style="font-size:11px;color:var(--muted);margin-top:2px;">${Number(item.downloads || 0).toLocaleString()} descargas · ${Number(item.likes || 0).toLocaleString()} likes</div>
        </div>
        <button type="button" class="btn btn-sm btn-primary hf-add-btn">Añadir</button>`;
      row.querySelector('.hf-add-btn').onclick = async (e) => {
        const b = e.currentTarget;
        b.disabled = true; b.innerHTML = `${ICONS.loader}<span>Añadiendo...</span>`;
        const res = await fetch('/api/models/add', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hf_repo: item.repo_id, alias: item.suggested_alias, auto_tune: true }),
        });
        const data = await res.json();
        b.disabled = false; b.textContent = 'Añadir';
        if (!res.ok) return showToast(data.error || 'Error añadiendo modelo', 'err');
        const fit = data.tuning?.fit_status ? ` (${data.tuning.fit_status})` : '';
        showToast(`Preset ${data.preset.name} añadido${fit}`);
        loadManagedModels();
        refreshConfigOnly();
      };
      box.appendChild(row);
    }
  } catch (_) {
    showToast('Error consultando Hugging Face', 'err');
  } finally {
    btn.disabled = false; btn.textContent = 'Buscar';
  }
}

$('hfSearchBtn').onclick = searchHfModels;
$('hfSearchInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); searchHfModels(); } });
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

syncChatOptsUI();
applyTheme(document.documentElement.getAttribute('data-theme') || 'dark');
init();
</script>
</body>
</html>
"""
