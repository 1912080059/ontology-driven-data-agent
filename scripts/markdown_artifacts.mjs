/** Markdown-only packaging for machine-readable metadata and standalone code. */
export function renderCodeDocument(title, language, content) {
  const longest = Math.max(2, ...(content.match(/`+/g) || []).map(s => s.length));
  const fence = '`'.repeat(longest + 1);
  return `# ${title}\n\n${fence}${language}\n${content}\n${fence}\n`;
}

export function readCodeDocument(markdown, language) {
  const opening = /^(`{3,})([a-z0-9_-]+)\r?\n/gm;
  const match = opening.exec(markdown);
  if (!match || match[2] !== language) throw new Error('Invalid Markdown artifact code block');
  const end = markdown.indexOf(`\n${match[1]}\n`, opening.lastIndex);
  if (end < 0 || markdown.slice(end + match[1].length + 2).trim()) {
    throw new Error('Invalid Markdown artifact closing fence');
  }
  return markdown.slice(opening.lastIndex, end);
}