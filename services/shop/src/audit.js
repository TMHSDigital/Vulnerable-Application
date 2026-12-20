'use strict';
const db = require('./db');

function clientIp(req) {
  const forwarded = String(req.get('x-forwarded-for') || '').split(',')[0].trim();
  return forwarded || req.socket.remoteAddress || null;
}

// Every administrative change is written to admin_audit.
async function record(req, channel, action, target, detail) {
  const user = req.user || {};
  await db.query(
    `INSERT INTO admin_audit (username, sid, channel, token_alg, action, target, detail, client_ip, user_agent, created_at)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, now())`,
    [user.username || null, user.sid || null, channel, user.tokenAlg || 'RS256', action, target,
      detail == null ? null : String(detail).slice(0, 500), clientIp(req), String(req.get('user-agent') || '').slice(0, 300)],
  );
}

module.exports = { record };
