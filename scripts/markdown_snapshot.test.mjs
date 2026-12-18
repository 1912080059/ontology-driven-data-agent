import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseSnapshot, restoreSnapshot, sha256 } from './restore_markdown.mjs';
import { planVolumes, writeIfChanged } from './markdown_incremental.mjs';
import { renderCodeDocument, readCodeDocument } from './markdown_artifacts.mjs';

test('Markdown artifacts preserve JSON and script content exactly', () => {
  const metadata = { path: '中文/文件.py', nested: { text: '```\r\nend' } };
  assert.deepEqual(JSON.parse(readCodeDocument(renderCodeDocument('清单', 'json', JSON.stringify(metadata)), 'json')), metadata);
  for (const source of ['', '\ufeffconst x = 1;\r\n', 'const fence = `hello`;\n// ````\n']) {
    assert.equal(readCodeDocument(renderCodeDocument('恢复脚本', 'javascript', source), 'javascript'), source);
  }
  assert.throws(() => readCodeDocument('no code block', 'json'), /Invalid/);
  assert.throws(() => readCodeDocument(renderCodeDocument('标题', 'json', '{}'), 'javascript'), /Invalid/);
  assert.throws(() => readCodeDocument(renderCodeDocument('标题', 'json', '{}').trimEnd(), 'json'), /Invalid/);
});

test('incremental assignments survive edits, deletions and additions', () => {
  const file = (name, bytes = 10) => ({ meta: { path: name, bytes } });
  const previous = [{ path: '分卷/01_core.md', files: ['core/a.py', 'core/b.py'] },
    { path: '分卷/02_docs.md', files: ['docs/old.md'] }];
  const plans = planVolumes([file('core/a.py', 900000), file('core/new.py')], previous);
  assert.deepEqual(plans.map(p => p.path), ['分卷/01_core.md', '分卷/03_core.md']);
  assert.deepEqual(plans[0].members.map(f => f.meta.path), ['core/a.py']);
  assert.throws(() => planVolumes([], [{ path: '../escape.md', files: [] }]), /Invalid/);
});

test('unchanged generated files retain mtime; changed files are replaced', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'benti-incremental-test-'));
  try {
    const target = path.join(dir, 'volume.md');
    assert.equal(writeIfChanged(target, 'original'), true);
    fs.utimesSync(target, 1000, 1000);
    const before = fs.statSync(target).mtimeMs;
    assert.equal(writeIfChanged(target, 'original'), false);
    assert.equal(fs.statSync(target).mtimeMs, before);
    assert.equal(writeIfChanged(target, 'updated'), true);
    assert.equal(fs.readFileSync(target, 'utf8'), 'updated');
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

function snapshot(entries) {
  const files = entries.map(([name, bytes, encoding = 'utf8']) => ({
    meta: { path: name, encoding, bytes: bytes.length, sha256: sha256(bytes), redacted: false }, bytes,
  }));
  return `<!-- BENTI_SNAPSHOT ${JSON.stringify({ format: 'bentiagent-source-v1', fileCount: files.length,
    manifestSha256: sha256(Buffer.from(JSON.stringify(files.map(f => f.meta)))) })} -->\n` +
    files.map(({ meta, bytes }) => `<!-- BENTI_FILE ${JSON.stringify(meta)} -->\n` +
      '````````text\n' + bytes.toString(meta.encoding) + '\n````````\n<!-- /BENTI_FILE -->\n').join('');
}

test('retains empty files, BOM, CRLF, trailing newline and nested Markdown', () => {
  const entries = [['empty.py', Buffer.alloc(0)], ['中文/报告.md', Buffer.from('\ufeff标题\r\n```python\r\nx=1\r\n```')],
    ['end.txt', Buffer.from('x\n')], ['binary.dat', Buffer.from([0, 255, 1]), 'base64']];
  const result = parseSnapshot(snapshot(entries));
  result.files.forEach((file, i) => assert.deepEqual(file.bytes, entries[i][1]));
});

test('detects body corruption and missing files', () => {
  const raw = snapshot([['a.py', Buffer.from('unique-content')]]);
  assert.throws(() => parseSnapshot(raw.replace('unique-content', 'changed')), /checksum/);
  assert.throws(() => parseSnapshot(raw.slice(0, raw.indexOf('<!-- BENTI_FILE'))), /count/);
});

test('rejects unsafe paths and case-insensitive duplicate names', () => {
  for (const name of ['../escape', '/absolute', 'a/../b', 'C:/x', 'a\\b']) {
    assert.throws(() => parseSnapshot(snapshot([[name, Buffer.alloc(0)]])), /Unsafe/);
  }
  assert.throws(() => parseSnapshot(snapshot([['a', Buffer.alloc(0)], ['A', Buffer.alloc(0)]])), /duplicate/);
});

test('restores, verifies and refuses nonempty targets without overwriting', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'benti-md-test-'));
  try {
    const input = path.join(dir, 'archive.md');
    const target = path.join(dir, 'restored');
    fs.writeFileSync(input, snapshot([['nested/a.txt', Buffer.from('exact\r\n')]]));
    assert.equal(restoreSnapshot(input, target).verified, 1);
    assert.equal(restoreSnapshot(input, target, true).verified, 1);
    assert.throws(() => restoreSnapshot(input, target), /empty/);
    fs.writeFileSync(path.join(target, 'nested/a.txt'), 'edited');
    assert.throws(() => restoreSnapshot(input, target, true), /checksum/);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});