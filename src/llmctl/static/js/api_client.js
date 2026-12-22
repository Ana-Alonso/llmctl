// ── Shared SPA API Client (same-origin fetch + safe JSON + uniform error extraction) ──
function apiFetch(url, opts = {}) {
  const {
    json,
    timeoutMs,
    headers: rawHeaders,
    signal: externalSignal,
    method: rawMethod,
    ...rest
  } = opts || {};

  const method = (rawMethod || (json !== undefined ? 'POST' : 'GET')).toUpperCase();
  const headers = Object.assign({}, rawHeaders || {});
  const init = Object.assign(
    { credentials: 'same-origin', method },
    rest,
    { headers },
  );

  if (json !== undefined) {
    init.body = JSON.stringify(json);
    if (!Object.keys(headers).some((k) => k.toLowerCase() === 'content-type')) {
      headers['Content-Type'] = 'application/json';
    }
  }
  if (method !== 'GET' && method !== 'HEAD') {
    if (!Object.keys(headers).some((k) => k.toLowerCase() === 'x-requested-with')) {
      headers['X-Requested-With'] = 'llmctl-spa';
    }
  }

  let controller = null;
  let timer = null;
  if (timeoutMs && Number(timeoutMs) > 0 && typeof AbortController !== 'undefined') {
    controller = new AbortController();
    if (externalSignal) {
      if (externalSignal.aborted) {
        controller.abort(externalSignal.reason);
      } else {
        externalSignal.addEventListener('abort', () => controller.abort(externalSignal.reason), {
          once: true,
        });
      }
    }
    init.signal = controller.signal;
    timer = setTimeout(() => controller.abort(new Error('Request timeout')), Number(timeoutMs));
  } else if (externalSignal) {
    init.signal = externalSignal;
  }

  const p = fetch(url, init);
  if (!timer) return p;
  return p.finally(() => clearTimeout(timer));
}

async function apiJson(url, opts = {}) {
  const { throwOnError = false, ...fetchOpts } = opts || {};
  const response = await apiFetch(url, fetchOpts);
  let data = {};
  try {
    const text = await response.text();
    if (text && text.trim()) {
      const parsed = JSON.parse(text);
      data = parsed && typeof parsed === 'object' ? parsed : { value: parsed };
    }
  } catch (_) {
    data = {};
  }
  const error = response.ok
    ? ''
    : String((data && (data.error || data.detail)) || `HTTP ${response.status}`);
  if (throwOnError && !response.ok) {
    const err = new Error(error);
    err.status = response.status;
    err.data = data;
    throw err;
  }
  return {
    ok: Boolean(response.ok),
    status: Number(response.status || 0),
    data,
    error,
    response,
  };
}
