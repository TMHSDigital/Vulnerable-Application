'use strict';
const crypto = require('crypto');
const express = require('express');
const db = require('../db');
const accounts = require('../accounts');
const passwords = require('../passwords');
const auth = require('../auth');
const audit = require('../audit');

const router = express.Router();

router.get('/login', (req, res) => {
  res.render('admin/login', { error: null });
});

router.post('/login', async (req, res, next) => {
  try {
    const user = await accounts.findByLogin(req.body.username);
    if (!user || user.role !== 'admin' || !passwords.verify(req.body.password, user.password_hash)) {
      return res.status(401).render('admin/login', { error: 'Sign-in failed.' });
    }
    // Sessions from the owner's managed device carry the console reference used to correlate them in the
    // audit log; any other sign-in gets a fresh one.
    const device = String((req.cookies && req.cookies.ng_device) || '');
    const ref = device ? await db.one(
      `SELECT c.ref FROM session_refs c
        WHERE c.subject = $1 AND c.scope = 'admin-console'
          AND EXISTS (SELECT 1 FROM session_refs d WHERE d.subject = $1 AND d.scope = 'admin-device'
                        AND d.ref = encode(sha256(convert_to($2, 'UTF8')), 'hex'))
        ORDER BY c.id LIMIT 1`, [user.username, device]) : null;
    const sid = ref ? ref.ref : `ns1.${crypto.randomBytes(12).toString('hex')}`;
    auth.issue(res, { uid: user.id, sub: auth.sessionName(user.username), role: user.role, sid });
    return res.redirect(303, '/admin');
  } catch (err) {
    return next(err);
  }
});

router.post('/logout', (req, res) => {
  auth.clear(res);
  res.redirect(303, '/admin/login');
});

router.use(auth.requireAdmin);

router.get('/', async (req, res, next) => {
  try {
    const notes = await db.all('SELECT id, title, body, posted_at FROM admin_notes ORDER BY posted_at DESC, id DESC');
    const stats = await db.one(
      `SELECT count(*)::int AS orders,
              count(*) FILTER (WHERE status = 'processing')::int AS open,
              coalesce(sum(total_cents) FILTER (WHERE status <> 'cancelled'), 0)::bigint AS revenue
         FROM orders`);
    const customers = await db.one('SELECT count(*)::int AS n FROM customers');
    res.render('admin/dashboard', { notes, stats, customers: customers.n });
  } catch (err) {
    next(err);
  }
});

router.get('/orders', async (req, res, next) => {
  try {
    const rows = await db.all(
      `SELECT o.id, o.status, o.total_cents, o.placed_at, c.full_name
         FROM orders o JOIN customers c ON c.id = o.customer_id ORDER BY o.id DESC LIMIT 50`);
    res.render('admin/orders', { orders: rows, notice: req.query.notice || null });
  } catch (err) {
    next(err);
  }
});

const STATUSES = ['processing', 'shipped', 'delivered', 'cancelled'];

router.post('/orders/:id/status', async (req, res, next) => {
  try {
    const status = String(req.body.status || '');
    if (!STATUSES.includes(status)) return res.redirect(303, '/admin/orders?notice=Unknown+status');
    const row = await db.one('UPDATE orders SET status = $1 WHERE id = $2 RETURNING id', [status, req.params.id]);
    if (row) await audit.record(req, 'console', 'order.status', `order:${row.id}`, status);
    return res.redirect(303, `/admin/orders?notice=${encodeURIComponent(row ? `Order ${row.id} updated.` : 'No such order.')}`);
  } catch (err) {
    return next(err);
  }
});

module.exports = router;
