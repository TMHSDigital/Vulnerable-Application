'use strict';
const http = require('http');
const https = require('https');

const WEB_PORTS = new Set(['80', '443', '8080']);
const MAX_BYTES = 64 * 1024;

function checkUrl(raw) {
  let url;
  try {
    url = new URL(raw);
  } catch (err) {
    throw new Error('That does not look like a web address.');
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new Error('Only http and https links can be saved.');
  }
  const host = url.hostname.toLowerCase();
  if (host === 'localhost' || host.startsWith('127.')) {
    throw new Error('That address is not allowed.');
  }
  const port = url.port || (url.protocol === 'https:' ? '443' : '80');
  if (!WEB_PORTS.has(port)) {
    throw new Error('Only standard web ports are supported.');
  }
  return url;
}

function fetchPage(url) {
  const lib = url.protocol === 'https:' ? https : http;
  return new Promise((resolve, reject) => {
    const req = lib.get(url, { timeout: 4000, headers: { 'User-Agent': 'NorthgateLinkPreview/1.2' } }, (res) => {
      const chunks = [];
      let size = 0;
      res.on('data', (chunk) => {
        size += chunk.length;
        if (size <= MAX_BYTES) chunks.push(chunk);
        else res.destroy();
      });
      const done = () => resolve({
        status: res.statusCode,
        type: String(res.headers['content-type'] || ''),
        body: Buffer.concat(chunks).toString('utf8'),
      });
      res.on('end', done);
      res.on('close', done);
    });
    req.on('timeout', () => req.destroy(new Error('The page took too long to answer.')));
    req.on('error', reject);
  });
}

function textOf(html) {
  return html.replace(/<script[\s\S]*?<\/script>/gi, ' ').replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
}

// Fetches a page and returns {title, summary, status} for the wishlist card.
async function preview(raw) {
  const url = checkUrl(raw);
  const page = await fetchPage(url);
  let title = url.hostname;
  let summary;
  if (page.type.includes('html')) {
    const t = page.body.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
    if (t) title = t[1].trim();
    const d = page.body.match(/<meta[^>]+name=["']description["'][^>]+content=["']([^"']*)["']/i);
    summary = d ? d[1] : textOf(page.body);
  } else {
    summary = page.body.trim();
  }
  return { url: url.href, title: title.slice(0, 200), summary: summary.slice(0, 1000), status: page.status };
}

module.exports = { preview, checkUrl };
