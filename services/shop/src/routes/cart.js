'use strict';
const express = require('express');
const db = require('../db');
const carts = require('../carts');
const { requireLogin } = require('../auth');

const router = express.Router();

async function describe(cart) {
  const ids = Object.keys(cart.items).map(Number);
  const products = ids.length
    ? await db.all('SELECT id, name, price_cents, stock FROM products WHERE id = ANY($1::int[])', [ids]) : [];
  const lines = products.map((p) => ({ ...p, qty: cart.items[p.id], total: p.price_cents * cart.items[p.id] }));
  const subtotal = lines.reduce((s, l) => s + l.total, 0);
  const coupons = [];
  for (const code of cart.coupons) {
    const c = await db.one('SELECT code, percent_off FROM coupons WHERE upper(code) = upper($1) AND active', [code]);
    if (c) coupons.push({ entered: code, percent: c.percent_off, cents: Math.floor((subtotal * c.percent_off) / 100) });
  }
  const discount = Math.min(subtotal, coupons.reduce((s, c) => s + c.cents, 0));
  return { lines, subtotal, coupons, discount, total: subtotal - discount };
}

router.get('/cart', async (req, res, next) => {
  try {
    res.set('Cache-Control', 'private, no-store');
    const summary = await describe(await carts.current(req));
    res.render('cart', { ...summary, notice: req.query.notice || null });
  } catch (err) {
    next(err);
  }
});

router.post('/cart/items', async (req, res, next) => {
  try {
    const id = Number.parseInt(req.body.product_id, 10);
    const qty = Math.max(1, Math.min(99, Number.parseInt(req.body.qty, 10) || 1));
    const product = Number.isInteger(id) ? await db.one('SELECT id FROM products WHERE id = $1', [id]) : null;
    if (!product) return res.redirect(303, '/cart');
    const cart = await carts.current(req);
    cart.items[product.id] = Math.min(99, (cart.items[product.id] || 0) + qty);
    await carts.store(req, res, cart);
    return res.redirect(303, '/cart');
  } catch (err) {
    return next(err);
  }
});

router.post('/cart/items/:id/remove', async (req, res, next) => {
  try {
    const cart = await carts.current(req);
    delete cart.items[req.params.id];
    await carts.store(req, res, cart);
    res.redirect(303, '/cart');
  } catch (err) {
    next(err);
  }
});

router.post('/cart/coupons', async (req, res, next) => {
  try {
    const code = String(req.body.code || '').trim();
    const cart = await carts.current(req);
    const coupon = code
      ? await db.one('SELECT code FROM coupons WHERE upper(code) = upper($1) AND active', [code]) : null;
    let notice;
    if (!coupon) notice = 'That code is not valid.';
    else if (cart.coupons.includes(code)) notice = 'That code is already applied.';
    else {
      cart.coupons.push(code);
      await carts.store(req, res, cart);
      notice = `Code ${coupon.code} applied.`;
    }
    res.redirect(303, `/cart?notice=${encodeURIComponent(notice)}`);
  } catch (err) {
    next(err);
  }
});

router.post('/cart/coupons/clear', async (req, res, next) => {
  try {
    const cart = await carts.current(req);
    cart.coupons = [];
    await carts.store(req, res, cart);
    res.redirect(303, '/cart');
  } catch (err) {
    next(err);
  }
});

router.get('/checkout', requireLogin, async (req, res, next) => {
  try {
    const summary = await describe(await carts.current(req));
    const credit = req.user.customer_id
      ? (await db.one('SELECT store_credit_cents FROM customers WHERE id = $1', [req.user.customer_id])).store_credit_cents : 0;
    res.render('checkout', { ...summary, credit });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
