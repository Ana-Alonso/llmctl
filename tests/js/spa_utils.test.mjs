import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const mdJsPath = path.resolve(__dirname, '../../src/llmctl/static/js/markdown_renderer.js');
const appJsSrc = fs.readFileSync(mdJsPath, 'utf8');

function extractFunction(src, name) {
  const start = src.indexOf(`function ${name}(`);
  assert.notEqual(start, -1, `Function ${name} not found in app.js`);
  let braceStart = src.indexOf('{', start);
  let depth = 0;
  for (let i = braceStart; i < src.length; i += 1) {
    const ch = src[i];
    if (ch === '{') depth += 1;
    else if (ch === '}') {
      depth -= 1;
      if (depth === 0) return src.slice(start, i + 1);
    }
  }
  throw new Error(`Unclosed function ${name}`);
}

const sandbox = {};
vm.createContext(sandbox);
for (const fn of [
  'escHtml',
  'safeRawUrl',
  'safeUrl',
  'fmtCtx',
  'splitThinkBlocks',
  'renderInline',
]) {
  vm.runInContext(extractFunction(appJsSrc, fn), sandbox);
}

test('escHtml escapes all HTML special characters', () => {
  assert.equal(
    sandbox.escHtml(`<img src="x" onerror='alert(1)'> &`),
    '&lt;img src=&quot;x&quot; onerror=&#39;alert(1)&#39;&gt; &amp;'
  );
});

test('safeRawUrl and safeUrl reject javascript/data/vbscript URLs', () => {
  assert.equal(sandbox.safeRawUrl('https://example.com/a?b=1&c=2'), 'https://example.com/a?b=1&c=2');
  assert.equal(sandbox.safeUrl('https://example.com/a?b=1&c=2'), 'https://example.com/a?b=1&amp;c=2');
  assert.equal(sandbox.safeUrl('javascript:alert(1)'), '#');
  assert.equal(sandbox.safeUrl('  JAVASCRIPT:alert(1)  '), '#');
  assert.equal(sandbox.safeUrl('data:text/html,<script>alert(1)</script>'), '#');
  assert.equal(sandbox.safeUrl(''), '#');
});

test('renderInline shields links from emphasis regexes and avoids double-encoding ampersands', () => {
  const html = sandbox.renderInline('See [my_doc](https://example.com/a__b__c?x=1&y=2) and **bold**');
  assert.ok(html.includes('href="https://example.com/a__b__c?x=1&amp;y=2"'), html);
  assert.ok(!html.includes('&amp;amp;'), html);
  assert.ok(!html.includes('<strong>b</strong>'), html);
  assert.ok(html.includes('<strong>bold</strong>'), html);
});

test('renderInline blocks XSS in markdown labels, code spans, and non-http links', () => {
  const html = sandbox.renderInline('<script>alert(1)</script> `[x](javascript:alert(1))` [bad](javascript:alert(1))');
  assert.ok(!html.includes('<script>'), html);
  assert.ok(!html.includes('href="javascript:'), html);
  assert.ok(html.includes('<code>[x](javascript:alert(1))</code>'), html);
});

test('splitThinkBlocks extracts paired, orphan-close, and streaming unclosed think blocks', () => {
  const paired = sandbox.splitThinkBlocks('<think>internal plan</think>\nFinal answer');
  assert.equal(paired.thinking, 'internal plan');
  assert.equal(paired.body, 'Final answer');

  const streaming = sandbox.splitThinkBlocks('Hello <think>still reasoning...');
  assert.equal(streaming.thinking, 'still reasoning...');
  assert.equal(streaming.body, 'Hello ');

  const orphan = sandbox.splitThinkBlocks('hidden thought</think>Visible reply');
  assert.equal(orphan.thinking, 'hidden thought');
  assert.equal(orphan.body, 'Visible reply');
});

test('fmtCtx formats token budgets cleanly', () => {
  assert.equal(sandbox.fmtCtx(0), '');
  assert.equal(sandbox.fmtCtx(512), '512 ctx');
  assert.equal(sandbox.fmtCtx(8192), '8k ctx');
});
