'use strict';
const db = require('./db');
const { deepMerge } = require('./lib/merge');

const GUEST_COOKIE = 'cart';

function empty() {
  return { items: {}, coupons: [] };
}

function normalise(cart) {
  const out = empty();
  if (cart && typeof cart === 'object') {
    for (const [id, qty] of Object.entries(cart.items || {})) {
      const n = Number.parseInt(qty, 10);
      if (/^\d+$/.test(id) && n > 0) out.items[id] = Math.min(n, 99);
    }
    if (Array.isArray(cart.coupons)) out.coupons = cart.coupons.filter((c) => typeof c === 'string');
  }
  return out;
}

async function loadSaved(customerId) {
  const row = await db.one('SELECT data FROM carts WHERE customer_id = $1', [customerId]);
  return row ? row.data : empty();
}

async function save(customerId, cart) {
  await db.query(
    `INSERT INTO carts (customer_id, data, updated_at) VALUES ($1, $2, now())
     ON CONFLICT (customer_id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()`,
    [customerId, JSON.stringify(normalise(cart))],
  );
}

// The cart of the current visitor: saved with the account, or kept in a cookie for guests.
async function current(req) {
  if (req.user && req.user.customer_id) return normalise(await loadSaved(req.user.customer_id));
  return normalise(req.cookies[GUEST_COOKIE]);
}

async function store(req, res, cart) {
  if (req.user && req.user.customer_id) return save(req.user.customer_id, cart);
  res.cookie(GUEST_COOKIE, normalise(cart), { httpOnly: true, sameSite: 'lax', path: '/' });
  return undefined;
}

// After sign-in, anything added as a guest is carried over to the account's cart.
async function adoptGuestCart(req, res, customerId) {
  const guest = req.cookies[GUEST_COOKIE];
  if (!customerId || !guest || typeof guest !== 'object') return;
  const saved = await loadSaved(customerId);
  await save(customerId, deepMerge(saved, guest));
  res.clearCookie(GUEST_COOKIE, { path: '/' });
}

async function clear(customerId) {
  await db.query('DELETE FROM carts WHERE customer_id = $1', [customerId]);
}

module.exports = { empty, normalise, current, store, adoptGuestCart, clear, GUEST_COOKIE };
