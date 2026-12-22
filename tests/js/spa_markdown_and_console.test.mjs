import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const appJsPath = path.resolve(__dirname, '../../src/llmctl/static/app.js');
const mdJsPath = path.resolve(__dirname, '../../src/llmctl/static/js/markdown_renderer.js');
const centralJsPath = path.resolve(__dirname, '../../src/llmctl/static/js/central_console.js');
const appJsSrc = fs.readFileSync(appJsPath, 'utf8');
const mdJsSrc = fs.readFileSync(mdJsPath, 'utf8');
const centralJsSrc = fs.readFileSync(centralJsPath, 'utf8');

function extractFunction(src, name) {
  const start = src.indexOf(`function ${name}(`);
  assert.notEqual(start, -1, `Function ${name} not found`);
  const braceStart = src.indexOf('{', start);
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

const sandbox = {
  ICONS: {
    copy: '<svg></svg>',
    eye: '',
    wrench: '',
    spark: '',
    code: '',
    audio: '',
    layers: '',
  },
};
vm.createContext(sandbox);
for (const fn of [
  'escHtml',
  'safeRawUrl',
  'safeUrl',
  'renderInline',
  'isMdBlockStart',
  'renderListBlock',
  'renderMarkdown',
]) {
  vm.runInContext(extractFunction(mdJsSrc, fn), sandbox);
}
vm.runInContext(extractFunction(appJsSrc, 'capChipsHtml'), sandbox);
vm.runInContext(extractFunction(centralJsSrc, 'fmtBytesShort'), sandbox);

test('renderMarkdown renders headings, blockquotes, hr, and paragraphs', () => {
  const html = sandbox.renderMarkdown('# Title\n\n> Quote line\n\n---\n\nHello **world**');
  assert.ok(html.includes('<h1>Title</h1>'), html);
  assert.ok(html.includes('<blockquote>Quote line</blockquote>'), html);
  assert.ok(html.includes('<hr />'), html);
  assert.ok(html.includes('<p>Hello <strong>world</strong></p>'), html);
});

test('renderMarkdown escapes HTML inside fenced code blocks and language tags', () => {
  const html = sandbox.renderMarkdown('```js<script>\nconst x = "<img onerror=1>";\n```');
  assert.ok(!html.includes('<script>'), html);
  assert.ok(!html.includes('<img onerror=1>'), html);
  assert.ok(html.includes('&lt;img onerror=1&gt;'), html);
  assert.ok(html.includes('class="code-block"'), html);
});

test('renderMarkdown renders GFM tables and lists cleanly', () => {
  const md = [
    '| Key | Value |',
    '| --- | --- |',
    '| A | [link](https://example.com) |',
    '',
    '- first item',
    '- second item',
  ].join('\n');
  const html = sandbox.renderMarkdown(md);
  assert.ok(html.includes('<table><thead><tr><th>Key</th><th>Value</th></tr></thead>'), html);
  assert.ok(html.includes('href="https://example.com"'), html);
  assert.ok(html.includes('<ul>') && html.includes('<li>first item</li>'), html);
});

test('capChipsHtml escapes hybrid node names and renders capability badges', () => {
  const hybrid = sandbox.capChipsHtml({ is_hybrid_node: true, node_name: '<svg onload=1>' });
  assert.ok(!hybrid.includes('<svg onload=1>'), hybrid);
  assert.ok(hybrid.includes('&lt;svg onload=1&gt;'), hybrid);

  const local = sandbox.capChipsHtml({
    vision: true,
    tools: true,
    thinking: false,
    code: true,
    quant: 'Q4_K_M',
  });
  assert.ok(local.includes('Code') && local.includes('Q4_K_M'), local);
});

test('central_console fmtBytesShort formats B, KB, MB, and GB accurately', () => {
  assert.equal(sandbox.fmtBytesShort(0), '0 B');
  assert.equal(sandbox.fmtBytesShort(512), '512 B');
  assert.equal(sandbox.fmtBytesShort(2048), '2.0 KB');
  assert.equal(sandbox.fmtBytesShort(5 * 1024 * 1024), '5.0 MB');
  assert.equal(sandbox.fmtBytesShort(2 * 1024 * 1024 * 1024), '2.00 GB');
});
