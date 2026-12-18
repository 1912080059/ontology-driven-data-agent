/** Export the actual working tree (including untracked source/docs), not Git HEAD. */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { parseSnapshot, restoreSnapshot, sha256 } from './restore_markdown.mjs';
import { planVolumes, writeIfChanged } from './markdown_incremental.mjs';
import { renderCodeDocument, readCodeDocument } from './markdown_artifacts.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const output = path.join(root, 'reproduction');
const started = performance.now();
const incremental = process.argv.includes('--incremental');
if (process.argv.slice(2).some(arg => arg !== '--incremental')) throw new Error('Usage: node scripts/export_markdown.mjs [--incremental]');
const previousPath = path.join(output, '文件清单.md');
const legacyPath = path.join(output, '文件清单.json');
const previous = fs.existsSync(previousPath)
  ? JSON.parse(readCodeDocument(fs.readFileSync(previousPath, 'utf8'), 'json'))
  : fs.existsSync(legacyPath) ? JSON.parse(fs.readFileSync(legacyPath, 'utf8')) : null;
const ignoredDirs = new Set(['.git', '.venv', 'venv', 'node_modules', '__pycache__', '.pytest_cache',
  '.mypy_cache', '.ruff_cache', '.idea', '.uploads', 'logs', 'htmlcov', 'reproduction']);
const excluded = [];
const files = [];
const redactions = [];
const secrets = new Set();
// Read local credential values solely to remove accidental copies from included text.
// Never write the local .env, its hashes, values or non-secret settings to the bundle.
const envFile = path.join(root, '.env');
if (fs.existsSync(envFile)) {
  for (const line of fs.readFileSync(envFile, 'utf8').split(/\r?\n/)) {
    const match = line.match(/^\s*([A-Z_0-9]+)\s*=\s*(.*?)\s*$/);
    if (!match || !/(?:KEY|PASSWORD|SECRET|TOKEN)/.test(match[1])) continue;
    const value = match[2].replace(/^['"]|['"]$/g, '');
    if (value.length >= 8 && !/^(?:demo-key|sk-your-api-key-here|your[-_]|test[-_]|\$\{)/i.test(value)) secrets.add(value);
  }
}

function sanitize(text, relative) {
  let result = text;
  let count = 0;
  for (const value of secrets) {
    const parts = result.split(value);
    count += parts.length - 1;
    result = parts.join('REDACTED_CONFIGURE_LOCALLY');
  }
  result = result.replace(/\bsk-[a-zA-Z0-9_-]{20,}\b/g, value => {
    if (/your|example|placeholder|test|redacted/i.test(value)) return value;
    count++;
    return 'REDACTED_CONFIGURE_LOCALLY';
  });
  if (/-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----/.test(result)) {
    throw new Error(`Private key material detected; review before exporting: ${relative}`);
  }
  if (count) redactions.push({ path: relative, occurrences: count, replacement: 'REDACTED_CONFIGURE_LOCALLY' });
  return result;
}

function exclusion(relative, dir) {
  const base = path.posix.basename(relative);
  if (dir && ignoredDirs.has(base)) return '依赖、缓存、运行数据或本次导出目录';
  if (dir && ['frontend/dist', 'frontend/coverage'].includes(relative)) return '可重新构建的前端产物';
  if (/^\.env(?:\.|$)/.test(base) && !base.endsWith('.example')) return '本地环境与凭据';
  // Archived experiment stdout is evidence, not a live application log.
  if (!dir && /^(?:benchmark\/reports|docs\/verification)\//.test(relative) && base.endsWith('.log')) return null;
  if (/\.(?:pyc|pyo|tsbuildinfo|log)$/.test(base) || /^(?:\.coverage(?:\..*)?|coverage\.xml|\.DS_Store|Thumbs\.db)$/.test(base)) return '缓存或运行产物';
  return null;
}

function walk(directory, prefix = '') {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true }).sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : 0)) {
    const relative = prefix ? `${prefix}/${entry.name}` : entry.name;
    const full = path.join(directory, entry.name);
    if (entry.isSymbolicLink()) throw new Error(`Review symlink before export: ${relative}`);
    const reason = exclusion(relative, entry.isDirectory());
    if (reason) { excluded.push({ path: relative, reason }); continue; }
    if (entry.isDirectory()) { walk(full, relative); continue; }
    if (!entry.isFile()) throw new Error(`Unsupported file: ${relative}`);
    const original = fs.readFileSync(full);
    const decoded = original.toString('utf8');
    const isText = !original.includes(0) && Buffer.from(decoded).equals(original);
    const content = isText ? sanitize(decoded, relative) : original.toString('base64');
    const bytes = isText ? Buffer.from(content) : original;
    files.push({ meta: { path: relative, encoding: isText ? 'utf8' : 'base64', bytes: bytes.length,
      sha256: sha256(bytes), redacted: !bytes.equals(original) }, content });
  }
}

const languages = { '.py': 'python', '.mjs': 'javascript', '.js': 'javascript', '.ts': 'typescript',
  '.tsx': 'tsx', '.json': 'json', '.jsonl': 'jsonl', '.md': 'markdown', '.yaml': 'yaml',
  '.yml': 'yaml', '.ps1': 'powershell', '.css': 'css', '.html': 'html', '.xml': 'xml', '.sh': 'bash' };
function render(selected, title) {
  const manifest = selected.map(f => f.meta);
  const header = { format: 'bentiagent-source-v1', fileCount: selected.length,
    manifestSha256: sha256(Buffer.from(JSON.stringify(manifest))) };
  const parts = [`# ${title}\n\n这是文件快照，不是摘要。保持 UTF-8、原始换行、空文件及末尾换行；不要让模型改写。\n\n`,
    `<!-- BENTI_SNAPSHOT ${JSON.stringify(header)} -->\n\n`];
  for (const file of selected) {
    const longest = Math.max(2, ...(file.content.match(/`+/g) || []).map(s => s.length));
    const fence = '`'.repeat(longest + 1);
    const language = file.meta.encoding === 'base64' ? 'base64' : (languages[path.extname(file.meta.path)] || 'text');
    parts.push(`## ${file.meta.path}\n\n<!-- BENTI_FILE ${JSON.stringify(file.meta)} -->\n${fence}${language}\n`,
      file.content, `\n${fence}\n<!-- /BENTI_FILE -->\n\n`);
  }
  return parts.join('');
}

walk(root);
fs.mkdirSync(path.join(output, '分卷'), { recursive: true });
const fullPath = path.join(output, '全部项目内容.md');
const fullChanged = writeIfChanged(fullPath, render(files, '全部项目内容（源码、文档、数据、历史报告）'));
const volumes = [];
const changedVolumes = [];
const oldMeta = new Map((previous?.files || []).map(meta => [meta.path, meta]));
const oldVolumes = new Map((previous?.volumes || []).map(volume => [volume.path, volume]));
for (const plan of planVolumes(files, incremental ? previous?.volumes : [])) {
  const name = plan.path;
  const destination = path.join(output, name);
  const before = oldVolumes.get(name);
  const unchanged = incremental && before && fs.existsSync(destination) &&
    JSON.stringify(before.files) === JSON.stringify(plan.members.map(f => f.meta.path)) &&
    plan.members.every(f => JSON.stringify(oldMeta.get(f.meta.path)) === JSON.stringify(f.meta));
  let validExisting = false;
  if (unchanged) {
    try {
      const parsedVolume = parseSnapshot(fs.readFileSync(destination, 'utf8'));
      validExisting = JSON.stringify(parsedVolume.files.map(f => f.meta)) === JSON.stringify(plan.members.map(f => f.meta));
    } catch { /* Repair damaged generated volumes from source. */ }
  }
  if (!validExisting) {
    const group = name.replace(/^分卷\/\d+_/, '').replace(/\.md$/, '');
    if (writeIfChanged(destination, render(plan.members, `项目快照：${group}`))) changedVolumes.push(name);
  }
  volumes.push({ path: name, files: plan.members.map(f => f.meta.path), bytes: fs.statSync(destination).size });
}
// Ship only Markdown; the recipient saves the code block as an executable locally.
const extractor = fs.readFileSync(path.join(root, 'scripts/restore_markdown.mjs'), 'utf8');
const extractorPath = path.join(output, '恢复脚本.md');
writeIfChanged(extractorPath, renderCodeDocument('恢复脚本：将完整 javascript 代码块另存为 restore_markdown.mjs', 'javascript', extractor));
if (readCodeDocument(fs.readFileSync(extractorPath, 'utf8'), 'javascript') !== extractor) throw new Error('Extractor packaging mismatch');
writeIfChanged(path.join(output, '复现教程.md'), fs.readFileSync(path.join(root, 'docs/复现教程.md')));
const manifest = files.map(f => f.meta);
let commit = null;
try { commit = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim(); } catch { /* No git required. */ }
const summary = { format: 'bentiagent-source-v1', snapshotBasis: 'current-working-tree-not-HEAD', referenceCommit: commit,
  generatedAt: new Date().toISOString(), nodeVersion: process.version, fileCount: files.length,
  totalFileBytes: manifest.reduce((sum, f) => sum + f.bytes, 0), manifestSha256: sha256(Buffer.from(JSON.stringify(manifest))),
  archiveSha256: sha256(fs.readFileSync(fullPath)), redactions, exclusions: excluded, volumes, files: manifest };
fs.writeFileSync(previousPath, renderCodeDocument('文件清单', 'json', JSON.stringify(summary, null, 2)));
if (JSON.stringify(JSON.parse(readCodeDocument(fs.readFileSync(previousPath, 'utf8'), 'json'))) !== JSON.stringify(summary)) throw new Error('Manifest packaging mismatch');
// Validate BOTH forms against the actual bytes, then perform a real temporary restore.
const parsed = parseSnapshot(fs.readFileSync(fullPath, 'utf8'));
const volumeFiles = volumes.flatMap(v => parseSnapshot(fs.readFileSync(path.join(output, v.path), 'utf8')).files);
if (volumeFiles.length !== files.length || new Set(volumeFiles.map(f => f.meta.path)).size !== files.length) throw new Error('Incomplete/duplicate volumes');
for (const item of [...parsed.files, ...volumeFiles]) {
  const original = fs.readFileSync(path.join(root, item.meta.path));
  if (!item.meta.redacted && !original.equals(item.bytes)) throw new Error(`Source round-trip mismatch: ${item.meta.path}`);
}
let verified = { verified: parsed.files.length, manifestSha256: parsed.snapshot.manifestSha256 };
if (!incremental) {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'bentiagent-md-'));
  try { verified = restoreSnapshot(fullPath, path.join(temp, 'project')); } finally { fs.rmSync(temp, { recursive: true, force: true }); }
}
// Remove only obsolete artifacts named in the old manifest, never arbitrary user files.
const currentNames = new Set(volumes.map(v => v.path));
const removedVolumes = [];
for (const old of previous?.volumes || []) {
  if (!currentNames.has(old.path) && /^分卷\/\d+_[^/\\]+\.md$/.test(old.path)) {
    fs.rmSync(path.join(output, old.path), { force: true });
    removedVolumes.push(old.path);
  }
}
fs.writeFileSync(path.join(output, '导出校验.md'), renderCodeDocument('导出校验', 'json', JSON.stringify({ ...verified, archiveSha256: summary.archiveSha256,
  volumeCount: volumes.length, volumeFilesVerified: volumeFiles.length, unredactedSourceByteEquality: true,
  temporaryRestorePassed: incremental ? null : true, businessTestsRerun: false, redactedFiles: redactions.length,
  mode: incremental ? 'incremental' : 'full', changedVolumes, removedVolumes, fullChanged }, null, 2)));
JSON.parse(readCodeDocument(fs.readFileSync(path.join(output, '导出校验.md'), 'utf8'), 'json'));
// Preserve an existing manually supplied ZIP losslessly, without treating it as the current snapshot.
const zipPath = path.join(output, '分卷.zip');
const zipMarkdownPath = path.join(output, '分卷.zip.md');
if (fs.existsSync(zipPath)) {
  const bytes = fs.readFileSync(zipPath);
  const wrapped = render([{ meta: { path: '分卷.zip', encoding: 'base64', bytes: bytes.length,
    sha256: sha256(bytes), redacted: false }, content: bytes.toString('base64') }],
  '历史 ZIP 原件（Base64 保留，不代表本次同步后的分卷；当前内容以文件清单为准）');
  if (fs.existsSync(zipMarkdownPath) && fs.readFileSync(zipMarkdownPath, 'utf8') !== wrapped) throw new Error('Existing ZIP Markdown differs; review before replacement');
  writeIfChanged(zipMarkdownPath, wrapped);
  if (!parseSnapshot(fs.readFileSync(zipMarkdownPath, 'utf8')).files[0].bytes.equals(bytes)) throw new Error('ZIP packaging mismatch');
  fs.rmSync(zipPath);
}
// Only retire known generated legacy artifacts after their Markdown replacements validate.
for (const name of ['文件清单.json', '导出校验.json', 'restore_markdown.mjs']) fs.rmSync(path.join(output, name), { force: true });
const link = value => value.replaceAll(' ', '%20');
fs.writeFileSync(path.join(output, 'README.md'), `# 项目 Markdown 复现交付\n\n` +
  `- [复现教程](abcca11c4b864b3becb5829017fb7a4b)：先读边界和恢复步骤。\n- [全部项目内容](b19598bdcb00a2de4d544cfa5dd70543)：${files.length} 个完整文件，${summary.totalFileBytes} 原始文件字节。\n` +
  `- [恢复脚本](a83c0ef75413b2002135fca0c0b19fc0)：完整代码块另存为 restore_markdown.mjs 后运行；Node.js 内置模块，无第三方依赖。\n- [文件清单](b4df83ecd83bb48345deea3e67527cce)：JSON 代码块保存路径、字节数、SHA-256、脱敏和排除项。\n` +
  `- [导出校验](960232060a27469d13c1c2a36d464d68)：全量解析与分卷核对；仅全量模式额外执行临时目录恢复。\n\n` +
  (fs.existsSync(zipMarkdownPath) ? `- [历史 ZIP 原件](6ba5b6e2765aee956a4a60e1eae0709e)：旧 ZIP 的无损 Base64 封装，不随增量更新；不要当作当前分卷使用。\n\n` : '') +
  `本交付目录仅使用 Markdown 文件；源码在快照中保留原始路径、扩展名和字节，恢复时仍生成正常可运行的项目。\n\n` +
  `日常同步：在项目根目录运行 node scripts/export_markdown.mjs --incremental。保留既有分卷编号，只重写变化分卷，完整版同步更新；未变化内容不重写。\n\n` +
  `## 分卷阅读\n\n按目录分组，约 700 KB 软上限；单文件不切断，大数据文件可单独超限。分卷是完整版的替代阅读形式，不要重复恢复。\n\n` +
  volumes.map(v => `- [${v.path}](${link(v.path)})：${v.files.length} 个文件，${v.bytes} 字节`).join('\n') +
  `\n\n## 边界\n\n导出当前工作区，包括未提交/未跟踪但实际存在的源码；不是 Git HEAD。保留历史文档报告，不将旧报告改成新测试结果。\n` +
  `排除本地凭据、Git 历史、依赖、构建/缓存、上传和日志；外部数据库/Redis/模型权重不在本地文件快照中。脱敏文件 ${redactions.length} 个。\n` +
  `凭据扫描仅覆盖本地 .env 中可识别的密钥/密码及常见 sk- 形式，不是完整安全或隐私审计；对外分享前需人工确认业务数据、内网地址和历史报告可分享。\n`);
console.log(JSON.stringify({ output, files: files.length, volumes: volumes.length, bytes: summary.totalFileBytes,
  redactedFiles: redactions.length, verification: verified, archiveSha256: summary.archiveSha256,
  incremental, changedVolumes, removedVolumes, fullChanged, elapsedMs: Math.round(performance.now() - started) }, null, 2));