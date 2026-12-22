// ── Pure Formatting, URL Sanitization, Think-Block & Markdown Renderer ──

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

function safeRawUrl(u) {
  const s = String(u || '').trim();
  return /^https?:\/\//i.test(s) ? s : '#';
}
function safeUrl(u) { return escHtml(safeRawUrl(u)); }
function fmtCtx(n) { if (!n || n <= 0) return ''; return n >= 1024 ? `${Math.round(n / 1024)}k ctx` : `${n} ctx`; }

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
  const linkSpans = [];
  const shielded = String(text || '').replace(/`([^`\n]+)`/g, (_, code) => {
    const token = `\u0000CODE${codeSpans.length}\u0000`;
    codeSpans.push(`<code>${escHtml(code)}</code>`);
    return token;
  });
  let out = escHtml(shielded);
  out = out.replace(/\[\[(\d+|D\d+|I\d+)\]\]\((https?:\/\/[^\s)]+)\)/g, (_, n, u) => {
    const rawU = u.replace(/&amp;/g, '&');
    const token = `\u0000LINK${linkSpans.length}\u0000`;
    linkSpans.push(
      `<a class="cite-pill" href="${safeUrl(rawU)}" target="_blank" rel="noopener noreferrer">[${n}]</a>`
    );
    return token;
  });
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, lbl, u) => {
    const rawU = u.replace(/&amp;/g, '&');
    const token = `\u0000LINK${linkSpans.length}\u0000`;
    linkSpans.push(
      `<a href="${safeUrl(rawU)}" target="_blank" rel="noopener noreferrer">${lbl}</a>`
    );
    return token;
  });
  out = out.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/__([^_\n]+)__/g, '<strong>$1</strong>');
  out = out.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
  out = out.replace(/(^|[^\w*])\*([^*\n]+)\*(?!\w)/g, '$1<em>$2</em>');
  out = out.replace(/\u0000LINK(\d+)\u0000/g, (_, idx) => linkSpans[Number(idx)] || '');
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
