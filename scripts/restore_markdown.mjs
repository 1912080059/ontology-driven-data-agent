/** Lossless, dependency-free reader for bentiagent-source-v1 Markdown snapshots. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

export const sha256 = bytes => crypto.createHash('sha256').update(bytes).digest('hex');

export function parseSnapshot(markdown) {
  const files = [];
  const seen = new Set();
  const start = /^<!-- BENTI_FILE (.+) -->\r?$/gm;
  let match;
  while ((match = start.exec(markdown))) {
    const meta = JSON.parse(match[1]);
    if (typeof meta.path !== 'string' || !meta.path || meta.path.includes('\\') ||
        meta.path.split('/').some(s => !s || s === '.' || s === '..' || /[:\x00-\x1f]/.test(s)) ||
        meta.path.startsWith('/') || seen.has(meta.path.toLowerCase())) {
      throw new Error('Unsafe or duplicate snapshot path');
    }
    const afterHeader = markdown.indexOf('\n', start.lastIndex) + 1;
    const fenceEnd = markdown.indexOf('\n', afterHeader);
    const opening = markdown.slice(afterHeader, fenceEnd).replace(/\r$/, '');
    const fence = opening.match(/^(`{3,})([a-z0-9_-]*)$/)?.[1];
    if (!fence) throw new Error(`Missing fence: ${meta.path}`);
    const marker = `\n${fence}\n<!-- /BENTI_FILE -->`;
    const end = markdown.indexOf(marker, fenceEnd + 1);
    if (end < 0) throw new Error(`Unclosed file: ${meta.path}`);
    const content = markdown.slice(fenceEnd + 1, end);
    if (!['utf8', 'base64'].includes(meta.encoding)) throw new Error('Unsupported encoding');
    const bytes = Buffer.from(content, meta.encoding);
    if (bytes.length !== meta.bytes || sha256(bytes) !== meta.sha256) {
      throw new Error(`Content checksum mismatch: ${meta.path}; do not normalize line endings`);
    }
    seen.add(meta.path.toLowerCase());
    files.push({ meta, bytes });
    start.lastIndex = end + marker.length;
  }
  const header = markdown.match(/^<!-- BENTI_SNAPSHOT (.+) -->\r?$/m);
  if (!header) throw new Error('Not a supported snapshot');
  const snapshot = JSON.parse(header[1]);
  if (snapshot.format !== 'bentiagent-source-v1' || snapshot.fileCount !== files.length) {
    throw new Error('Snapshot file count/format mismatch');
  }
  const digest = sha256(Buffer.from(JSON.stringify(files.map(f => f.meta))));
  if (digest !== snapshot.manifestSha256) throw new Error('Manifest checksum mismatch');
  return { snapshot, files };
}

export function restoreSnapshot(input, target, verifyOnly = false) {
  const { files, snapshot } = parseSnapshot(fs.readFileSync(input, 'utf8'));
  const destination = path.resolve(target);
  // Never merge into a live checkout or follow pre-existing symlinks.
  if (!verifyOnly && fs.existsSync(destination) &&
      (fs.lstatSync(destination).isSymbolicLink() || !fs.statSync(destination).isDirectory() ||
       fs.readdirSync(destination).length)) throw new Error('Restore target must be a new or empty directory');
  let ancestor = destination;
  for (;;) {
    if (fs.existsSync(ancestor) && fs.lstatSync(ancestor).isSymbolicLink()) throw new Error('Symlink target forbidden');
    const parent = path.dirname(ancestor);
    if (parent === ancestor) break;
    ancestor = parent;
  }
  // All input checks finish before the first write.
  for (const { meta, bytes } of files) {
    const output = path.join(destination, ...meta.path.split('/'));
    if (!verifyOnly) {
      fs.mkdirSync(path.dirname(output), { recursive: true });
      fs.writeFileSync(output, bytes, { flag: 'wx' });
    }
    if (sha256(fs.readFileSync(output)) !== meta.sha256) throw new Error(`Restored checksum mismatch: ${meta.path}`);
  }
  return { verified: files.length, manifestSha256: snapshot.manifestSha256 };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const [input, target, flag] = process.argv.slice(2);
    if (!input || !target || (flag && flag !== '--verify')) {
      throw new Error('Usage: node restore_markdown.mjs <snapshot.md> <new-directory> [--verify]');
    }
    console.log(JSON.stringify(restoreSnapshot(input, target, flag === '--verify'), null, 2));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}