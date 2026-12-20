'use strict';
const crypto = require('crypto');
const jwt = require('jsonwebtoken');
const config = require('./config');
const db = require('./db');

const COOKIE = 'ns_session';

const { publicKey, privateKey } = crypto.generateKeyPairSync('rsa', { modulusLength: 2048 });
const keys = {
  kid: crypto.randomBytes(6).toString('hex'),
  privatePem: privateKey.export({ type: 'pkcs8', format: 'pem' }),
  publicPem: publicKey.export({ type: 'spki', format: 'pem' }),
  jwk: publicKey.export({ format: 'jwk' }),
};

function sessionName(username) {
  return String(username).normalize('NFKC');
}

function issue(res, claims) {
  const token = jwt.sign(claims, keys.privatePem, {
    algorithm: 'RS256',
    expiresIn: `${config.sessionMinutes}m`,
    issuer: 'northgate-shop',
    keyid: keys.kid,
  });
  res.cookie(COOKIE, token, { httpOnly: true, sameSite: 'lax', path: '/' });
  return token;
}

function clear(res) {
  res.clearCookie(COOKIE, { path: '/' });
}

async function loadAccount(claims) {
  if (!claims || !Number.isInteger(claims.uid) || typeof claims.sub !== 'string') return null;
  // The account comes from the signed-in row; its role is looked up by name on every
  // request so that a revoked role takes effect immediately.
  const row = await db.one(
    `SELECT u.id, u.username, u.email, u.customer_id, c.full_name, c.loyalty_tier,
            coalesce((SELECT r.role FROM users r WHERE r.username = $2), u.role) AS role
       FROM users u LEFT JOIN customers c ON c.id = u.customer_id
      WHERE u.id = $1`,
    [claims.uid, claims.sub],
  );
  if (!row) return null;
  return { ...row, sid: claims.sid || null };
}

// Browser sessions: the signed cookie set at sign-in.
async function session(req, res, next) {
  const token = req.cookies && req.cookies[COOKIE];
  req.user = null;
  if (token) {
    try {
      const claims = jwt.verify(token, keys.publicPem, { algorithms: ['RS256'], issuer: 'northgate-shop' });
      req.user = await loadAccount(claims);
    } catch (err) {
      clear(res);
    }
  }
  res.locals.user = req.user;
  next();
}

function bearer(req) {
  const header = req.get('authorization') || '';
  if (header.toLowerCase().startsWith('bearer ')) return header.slice(7).trim();
  return req.cookies && req.cookies[COOKIE];
}

// API clients: browser session cookie or a bearer token (partner integrations).
async function apiAuth(req, res, next) {
  const token = bearer(req);
  req.user = null;
  if (token) {
    try {
      const decoded = jwt.decode(token, { complete: true });
      const claims = jwt.verify(token, keys.publicPem, { algorithms: config.apiTokenAlgorithms });
      req.user = await loadAccount(claims);
      if (req.user) req.user.tokenAlg = decoded.header.alg;
    } catch (err) {
      return res.status(401).json({ error: 'invalid token' });
    }
  }
  next();
}

function requireLogin(req, res, next) {
  if (req.user) return next();
  return res.redirect(`/login?next=${encodeURIComponent(req.originalUrl)}`);
}

function requireApiUser(req, res, next) {
  if (req.user) return next();
  return res.status(401).json({ error: 'authentication required' });
}

function requireAdmin(req, res, next) {
  if (req.user && req.user.role === 'admin') return next();
  return res.redirect('/admin/login');
}

function requireApiAdmin(req, res, next) {
  if (req.user && req.user.role === 'admin') return next();
  return res.status(403).json({ error: 'admin only' });
}

module.exports = {
  COOKIE, keys, sessionName, issue, clear, session, apiAuth,
  requireLogin, requireApiUser, requireAdmin, requireApiAdmin,
};
