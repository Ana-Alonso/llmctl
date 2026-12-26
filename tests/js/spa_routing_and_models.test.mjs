import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const modPath = path.resolve('src/llmctl/static/js/spa_routing_and_models.js');
const modCode = fs.readFileSync(modPath, 'utf8');

function loadModule(overrides = {}) {
  const store = new Map();
  const win = {
    location: { hash: '' },
    history: {
      replaceState(_s, _t, url) {
        win.location.hash = url;
      },
    },
  };
  const ctx = vm.createContext({
    window: win,
    sessionStorage: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
    },
    ...overrides,
  });
  vm.runInContext(modCode, ctx);
  return { ctx, win, store };
}

test('serializeRouteHash and parseRouteHash round-trip views, chats, and projects', () => {
  const { ctx } = loadModule();
  assert.equal(ctx.serializeRouteHash('models'), '#/models');
  assert.equal(ctx.serializeRouteHash('chat', { convId: 'c_123' }), '#/chat/c_123');
  assert.equal(ctx.serializeRouteHash('project', { projectId: 'p_42' }), '#/project/p_42');
  assert.equal(ctx.serializeRouteHash('unknown_view'), '#/chat');

  const p1 = ctx.parseRouteHash('#/scheduled');
  assert.equal(p1.view, 'scheduled');
  assert.equal(p1.convId, '');

  const p2 = ctx.parseRouteHash('#/chat/abc-1');
  assert.equal(p2.view, 'chat');
  assert.equal(p2.convId, 'abc-1');

  const p3 = ctx.parseRouteHash('#/project/proj-9');
  assert.equal(p3.view, 'project');
  assert.equal(p3.projectId, 'proj-9');

  assert.equal(ctx.parseRouteHash('#/invalid_xyz'), null);
});

test('persistRouteState and readPersistedRoute preserve view across reload', () => {
  const { ctx, win, store } = loadModule();
  ctx.persistRouteState('nodes');
  assert.equal(win.location.hash, '#/nodes');
  assert.equal(store.get('llmctl_last_route'), '#/nodes');

  const fromHash = ctx.readPersistedRoute();
  assert.equal(fromHash.view, 'nodes');

  // Fallback to sessionStorage if hash was cleared
  win.location.hash = '';
  const fromStorage = ctx.readPersistedRoute();
  assert.equal(fromStorage.view, 'nodes');
});

test('formatModelNodeLabel identifies central server, hybrid node name, and offline state', () => {
  const { ctx } = loadModule();
  assert.equal(
    ctx.formatModelNodeLabel({ alias: 'qwen3@gpu-rig', is_hybrid_node: true, node_name: 'GPU Rig' }),
    'qwen3 · Nodo GPU Rig (online)',
  );
  assert.equal(
    ctx.formatModelNodeLabel({ alias: 'llama@central', is_central_server: true }),
    'llama · Servidor central',
  );
  assert.equal(
    ctx.formatModelNodeLabel('mistral@mac-studio', { name: 'Mac Studio', slug: 'mac-studio', last_status: 'offline' }),
    'mistral · Nodo Mac Studio (offline)',
  );
  assert.equal(
    ctx.formatModelNodeLabel({ alias: 'local-coder' }),
    'local-coder',
  );
});

test('formatDownloadEta and formatDownloadSummary format bytes, percentage, speed, and ETA', () => {
  const { ctx } = loadModule();
  assert.equal(ctx.formatDownloadEta(45), '~45s');
  assert.equal(ctx.formatDownloadEta(135), '~2m 15s');
  assert.equal(ctx.formatDownloadEta(3900), '~1h 5m');

  const summary = ctx.formatDownloadSummary({
    downloading: true,
    downloaded_bytes: 2 * 1024 ** 3,
    total_bytes: 4 * 1024 ** 3,
    remaining_bytes: 2 * 1024 ** 3,
    pct: 50.0,
    speed_bps: 20 * 1024 ** 2,
    eta_seconds: 100,
  });
  assert.equal(summary.badge, 'Descargando · 50%');
  assert.equal(summary.pct, 50);
  assert.match(summary.detail, /2\.00 GiB \/ 4\.00 GiB/);
  assert.match(summary.detail, /quedan 2\.00 GiB \(~1m 40s\)/);
  assert.match(summary.detail, /20\.0 MiB\/s/);

  assert.equal(ctx.formatDownloadSummary({ downloading: false }), null);
});
