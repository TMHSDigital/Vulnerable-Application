'use strict';
const express = require('express');
const jwt = require('jsonwebtoken');
const db = require('../db');
const accounts = require('../accounts');
const carts = require('../carts');
const orders = require('../orders');
const giftcards = require('../giftcards');
const passwords = require('../passwords');
const auth = require('../auth');
const config = require('../config');
const audit = require('../audit');

const router = express.Router();
const wrap = (fn) => (req, res, next) => fn(req, res, next).catch(next);

router.use((req, res, next) => {
  res.set('Cache-Control', 'no-store');
  next();
});

router.get('/products', wrap(async (req, res) => {
  const rows = await db.all('SELECT id, sku, name, category, price_cents, stock FROM products ORDER BY id');
  res.set('Cache-Control', 'public, max-age=30').json({ products: rows });
}));

router.get('/products/:id(\\d+)', wrap(async (req, res) => {
  const row = await db.one('SELECT id, sku, name, category, description, price_cents, stock FROM products WHERE id = $1',
    [req.params.id]);
  if (!row) return res.status(404).json({ error: 'not found' });
  return res.json(row);
}));

router.post('/login', wrap(async (req, res) => {
  const user = await accounts.findByLogin(req.body && req.body.username);
  if (!user || !passwords.verify(req.body.password, user.password_hash)) {
    return res.status(401).json({ error: 'invalid credentials' });
  }
  if (user.role === 'admin') return res.status(403).json({ error: 'use the administration console' });
  const token = jwt.sign({ uid: user.id, sub: auth.sessionName(user.username), role: user.role }, auth.keys.privatePem, {
    algorithm: 'RS256', expiresIn: `${config.sessionMinutes}m`, issuer: 'northgate-shop', keyid: auth.keys.kid,
  });
  return res.json({ token, token_type: 'Bearer', expires_in: config.sessionMinutes * 60 });
}));

// Internal account notes stay on the account page; the API representation leaves them out.
function publicProfile(account) {
  if (!account) return account;
  const { profileNote, ...rest } = account; // eslint-disable-line no-unused-vars
  return rest;
}

router.get('/me', auth.requireApiUser, wrap(async (req, res) => {
  res.json(publicProfile(await accounts.profile(req.user)));
}));

router.put('/me', auth.requireApiUser, wrap(async (req, res) => {
  if (!req.body || typeof req.body !== 'object') return res.status(400).json({ error: 'expected a JSON object' });
  return res.json(publicProfile(await accounts.update(req.user, req.body)));
}));

router.get('/orders', auth.requireApiUser, wrap(async (req, res) => {
  res.json({ orders: req.user.customer_id ? await orders.forCustomer(req.user.customer_id) : [] });
}));

router.get('/orders/:id(\\d+)', auth.requireApiUser, wrap(async (req, res) => {
  const order = await orders.find(req.params.id);
  if (!order) return res.status(404).json({ error: 'order not found' });
  return res.json(order);
}));

router.post('/checkout', auth.requireApiUser, wrap(async (req, res) => {
  const body = req.body || {};
  const cart = req.user.customer_id ? await carts.current(req) : carts.empty();
  try {
    const order = await orders.place({ user: req.user, body, rawBody: req.rawBody || '{}', coupons: cart.coupons });
    await carts.clear(req.user.customer_id);
    return res.status(201).json(order);
  } catch (err) {
    if (err instanceof orders.CheckoutError) return res.status(err.status).json({ error: err.message });
    throw err;
  }
}));

router.post('/giftcards/redeem', auth.requireApiUser, wrap(async (req, res) => {
  if (!req.user.customer_id) return res.status(403).json({ error: 'customers only' });
  try {
    const amount = await giftcards.redeem(req.user.customer_id, req.body && req.body.code);
    return res.json({ added_cents: amount });
  } catch (err) {
    if (err instanceof giftcards.GiftCardError) return res.status(400).json({ error: err.message });
    throw err;
  }
}));

router.get('/admin/orders', auth.requireApiAdmin, wrap(async (req, res) => {
  const status = typeof req.query.status === 'string' ? req.query.status : null;
  const rows = await db.all(
    `SELECT id, customer_id, status, total_cents, placed_at FROM orders
      WHERE ($1::text IS NULL OR status = $1) ORDER BY id DESC LIMIT 100`,
    [status],
  );
  res.json({ orders: rows });
}));

const STATUSES = ['processing', 'shipped', 'delivered', 'cancelled'];

router.patch('/admin/orders/:id(\\d+)', auth.requireApiAdmin, wrap(async (req, res) => {
  const status = req.body && req.body.status;
  if (!STATUSES.includes(status)) return res.status(400).json({ error: `status must be one of ${STATUSES.join(', ')}` });
  const row = await db.one('UPDATE orders SET status = $1 WHERE id = $2 RETURNING id, status', [status, req.params.id]);
  if (!row) return res.status(404).json({ error: 'order not found' });
  await audit.record(req, 'api', 'order.status', `order:${row.id}`, status);
  return res.json(row);
}));

router.use((req, res) => res.status(404).json({ error: 'not found' }));

module.exports = router;
