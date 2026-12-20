'use strict';
const express = require('express');
const db = require('../db');
const { keys } = require('../auth');

const router = express.Router();

router.get('/.well-known/jwks.json', (req, res) => {
  res.set('Cache-Control', 'public, max-age=30').json({
    keys: [{ kty: 'RSA', use: 'sig', alg: 'RS256', kid: keys.kid, n: keys.jwk.n, e: keys.jwk.e }],
  });
});

router.get('/keys/shop.pub', (req, res) => {
  res.set('Cache-Control', 'public, max-age=30').type('application/x-pem-file').send(keys.publicPem);
});

// Browsers post Content-Security-Policy violation reports here. The request headers are
// kept with each report to help tell real browsers from noise when triaging.
router.post('/csp-report', async (req, res) => {
  const report = (req.body && req.body['csp-report']) || {};
  if (report['document-uri'] || report['blocked-uri']) {
    await db.query(
      `INSERT INTO csp_reports (document_uri, blocked_uri, directive, user_agent, request_headers, received_at)
       VALUES ($1, $2, $3, $4, $5, now())`,
      [String(report['document-uri'] || '').slice(0, 500), String(report['blocked-uri'] || '').slice(0, 500),
        String(report['violated-directive'] || report['effective-directive'] || '').slice(0, 200),
        String(req.get('user-agent') || '').slice(0, 300), JSON.stringify(req.headers)],
    ).catch((err) => console.error('csp report not stored:', err.message));
  }
  res.status(204).end();
});

module.exports = router;
