import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const apiClientPath = path.resolve('src/llmctl/static/js/api_client.js');
const apiClientCode = fs.readFileSync(apiClientPath, 'utf8');

function loadApiClient(mockFetch) {
  const ctx = vm.createContext({
    fetch: mockFetch,
    AbortController,
    setTimeout,
    clearTimeout,
    Error,
  });
  vm.runInContext(apiClientCode, ctx);
  return { apiFetch: ctx.apiFetch, apiJson: ctx.apiJson };
}

test('apiFetch defaults to GET with same-origin credentials and no X-Requested-With', async () => {
  let captured = null;
  const { apiFetch } = loadApiClient(async (url, init) => {
    captured = { url, init };
    return { ok: true, status: 200, text: async () => '{}' };
  });

  await apiFetch('/api/config');
  assert.equal(captured.url, '/api/config');
  assert.equal(captured.init.method, 'GET');
  assert.equal(captured.init.credentials, 'same-origin');
  assert.equal(captured.init.headers['X-Requested-With'], undefined);
});

test('apiFetch serializes json payload, defaults to POST, and adds CSRF header', async () => {
  let captured = null;
  const { apiFetch } = loadApiClient(async (url, init) => {
    captured = { url, init };
    return { ok: true, status: 200, text: async () => '{"ok":true}' };
  });

  await apiFetch('/api/test', { json: { a: 1 } });
  assert.equal(captured.init.method, 'POST');
  assert.equal(captured.init.body, '{"a":1}');
  assert.equal(captured.init.headers['Content-Type'], 'application/json');
  assert.equal(captured.init.headers['X-Requested-With'], 'llmctl-spa');
});

test('apiJson parses JSON safely and extracts error messages on non-2xx', async () => {
  const { apiJson } = loadApiClient(async () => ({
    ok: false,
    status: 403,
    text: async () => '{"error":"Acceso denegado"}',
  }));

  const res = await apiJson('/api/admin/only', { method: 'POST', json: {} });
  assert.equal(res.ok, false);
  assert.equal(res.status, 403);
  assert.equal(res.error, 'Acceso denegado');
  assert.equal(res.data.error, 'Acceso denegado');

  await assert.rejects(
    () => apiJson('/api/admin/only', { method: 'POST', json: {}, throwOnError: true }),
    (err) => err.message === 'Acceso denegado' && err.status === 403,
  );
});

test('apiJson handles empty or non-JSON responses without throwing', async () => {
  const { apiJson } = loadApiClient(async () => ({
    ok: false,
    status: 502,
    text: async () => '<html>Bad Gateway</html>',
  }));

  const res = await apiJson('/api/broken');
  assert.equal(res.ok, false);
  assert.equal(res.status, 502);
  assert.equal(res.error, 'HTTP 502');
  assert.equal(JSON.stringify(res.data), '{}');
});
