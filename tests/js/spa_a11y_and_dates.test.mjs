import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const a11yJsPath = path.resolve(__dirname, '../../src/llmctl/static/js/a11y_helpers.js');
const mdJsPath = path.resolve(__dirname, '../../src/llmctl/static/js/markdown_renderer.js');

const a11ySrc = fs.readFileSync(a11yJsPath, 'utf8');
const mdSrc = fs.readFileSync(mdJsPath, 'utf8');

test('makeKeyboardActivatable wires role=button, tabIndex=0, and Enter/Space activation', () => {
  const sandbox = {};
  vm.createContext(sandbox);
  vm.runInContext(a11ySrc, sandbox);

  const attrs = {};
  let calls = 0;
  const fakeEl = {
    tabIndex: -1,
    setAttribute(k, v) { attrs[k] = v; },
    onclick: null,
    onkeydown: null,
  };
  sandbox.makeKeyboardActivatable(fakeEl, () => { calls += 1; });
  assert.equal(attrs.role, 'button');
  assert.equal(fakeEl.tabIndex, 0);

  let prevented = false;
  fakeEl.onkeydown({ target: fakeEl, key: 'Enter', preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(calls, 1);

  fakeEl.onkeydown({ target: fakeEl, key: ' ', preventDefault() {} });
  assert.equal(calls, 2);

  // Bubbled event from child must NOT activate parent
  fakeEl.onkeydown({ target: {}, key: 'Enter', preventDefault() {} });
  assert.equal(calls, 2);
});

test('parseIsoDateSafe and getConvDateBucket handle SQLite timestamps and invalid inputs', () => {
  const sandbox = {};
  vm.createContext(sandbox);
  vm.runInContext(mdSrc, sandbox);

  assert.equal(sandbox.parseIsoDateSafe(''), null);
  assert.equal(sandbox.parseIsoDateSafe('not-a-date'), null);
  const parsed = sandbox.parseIsoDateSafe('2026-12-20 14:30:00');
  assert.ok(parsed && typeof parsed.getUTCFullYear === 'function');
  assert.equal(parsed.getUTCFullYear(), 2026);
  assert.equal(sandbox.getConvDateBucket(''), 'Sin fecha');
  assert.equal(sandbox.getConvDateBucket(new Date().toISOString()), 'Hoy');
});
