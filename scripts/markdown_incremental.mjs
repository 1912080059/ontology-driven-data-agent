import fs from 'node:fs';
import path from 'node:path';

export function writeIfChanged(filename, content) {
  const bytes = Buffer.isBuffer(content) ? content : Buffer.from(content);
  if (fs.existsSync(filename) && fs.readFileSync(filename).equals(bytes)) return false;
  fs.mkdirSync(path.dirname(filename), { recursive: true });
  fs.writeFileSync(filename, bytes);
  return true;
}

// Preserve old assignments; additions get new volumes, removals never renumber survivors.
export function planVolumes(files, previous = []) {
  const remaining = new Map(files.map(file => [file.meta.path, file]));
  const plans = [];
  let index = 0;
  const seen = new Set();
  for (const volume of previous) {
    if (!/^分卷\/\d+_[^/\\]+\.md$/.test(volume.path) || seen.has(volume.path)) {
      throw new Error('Invalid previous volume path');
    }
    seen.add(volume.path);
    index = Math.max(index, Number(volume.path.match(/\/(\d+)_/)[1]));
    const members = [];
    for (const name of volume.files) {
      if (remaining.has(name)) { members.push(remaining.get(name)); remaining.delete(name); }
    }
    if (members.length) plans.push({ path: volume.path, members });
  }
  const groups = new Map();
  for (const file of remaining.values()) {
    const group = file.meta.path.includes('/') ? file.meta.path.split('/')[0] : 'root';
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(file);
  }
  for (const [group, members] of groups) {
    let batch = [], size = 0;
    const flush = () => {
      if (batch.length) plans.push({ path: `分卷/${String(++index).padStart(2, '0')}_${group}.md`, members: batch });
      batch = []; size = 0;
    };
    for (const member of members) {
      if (size && size + member.meta.bytes > 700000) flush();
      batch.push(member); size += member.meta.bytes;
    }
    flush();
  }
  return plans;
}