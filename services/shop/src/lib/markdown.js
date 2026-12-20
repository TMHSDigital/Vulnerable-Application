'use strict';
const { escapeText, escapeAttr } = require('./html');

// A small Markdown subset for customer reviews: paragraphs, line breaks,
// **bold**, *italic*, `code` and [links](https://example.com "optional title").
const LINK = /\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)(?:\s+"(.*?)")?\)/g;

function inline(text) {
  return text
    .replace(LINK, (m, label, href, title) => {
      const t = title ? ` title="${title}"` : '';
      return `<a href="${escapeAttr(href)}"${t} rel="nofollow noopener">${label}</a>`;
    })
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*\n]+)\*/g, '<em>$1</em>')
    .replace(/`([^`\n]+)`/g, '<code>$1</code>');
}

function render(source) {
  const text = escapeText(String(source || '').replace(/\r\n?/g, '\n'));
  return text
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => `<p>${inline(p).replace(/\n/g, '<br>')}</p>`)
    .join('\n');
}

module.exports = { render };
