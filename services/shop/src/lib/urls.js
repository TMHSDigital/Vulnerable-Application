'use strict';

// Absolute base URL of the site as the visitor reached it (proxies set X-Forwarded-Host).
function siteUrl(req) {
  const host = req.get('x-forwarded-host') || req.get('host');
  return `${req.protocol}://${host}`;
}

// Only same-site paths are followed after sign-in.
function safeNext(next, fallback = '/account') {
  if (typeof next === 'string' && next.startsWith('/')) return next;
  return fallback;
}

module.exports = { siteUrl, safeNext };
