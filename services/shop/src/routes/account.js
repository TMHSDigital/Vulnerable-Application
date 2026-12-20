'use strict';
const express = require('express');
const db = require('../db');
const accounts = require('../accounts');
const orders = require('../orders');
const giftcards = require('../giftcards');
const { preview } = require('../lib/preview');
const { requireLogin } = require('../auth');

const router = express.Router();
router.use(requireLogin);

router.get('/', async (req, res, next) => {
  try {
    const account = await accounts.profile(req.user);
    const history = req.user.customer_id ? await orders.forCustomer(req.user.customer_id) : [];
    const cards = req.user.customer_id ? await giftcards.forCustomer(req.user.customer_id) : [];
    res.render('account', {
      account, orders: history, cards, welcome: req.query.welcome === '1', notice: req.query.notice || null,
    });
  } catch (err) {
    next(err);
  }
});

router.post('/giftcard', async (req, res, next) => {
  if (!req.user.customer_id) return res.redirect('/account');
  try {
    const amount = await giftcards.redeem(req.user.customer_id, req.body.code);
    return res.redirect(303, `/account?notice=${encodeURIComponent(`Added ${res.locals.money(amount)} to your store credit.`)}`);
  } catch (err) {
    if (err instanceof giftcards.GiftCardError) return res.redirect(303, `/account?notice=${encodeURIComponent(err.message)}`);
    return next(err);
  }
});

router.get('/perks', async (req, res, next) => {
  try {
    const account = await accounts.profile(req.user);
    const tier = (account && account.loyaltyTier) || 'bronze';
    const tiers = ['bronze', 'silver', 'gold', 'platinum'];
    const unlocked = tiers.slice(0, tiers.indexOf(tier) + 1);
    const perks = await db.all('SELECT tier, title, detail FROM loyalty_perks WHERE tier = ANY($1) ORDER BY id', [unlocked]);
    const staffPerks = account && account.isStaff ? await db.all('SELECT title, code FROM staff_perks ORDER BY id') : [];
    res.render('perks', { account, tier, perks, staffPerks });
  } catch (err) {
    next(err);
  }
});

router.get('/reviews', async (req, res, next) => {
  try {
    const reviews = await db.all(
      `SELECT r.id, r.product_id, p.name AS product, r.rating, r.title, r.body_html, r.status, r.created_at
         FROM reviews r JOIN products p ON p.id = r.product_id
        WHERE r.customer_id = $1 ORDER BY r.id DESC LIMIT 50`,
      [req.user.customer_id || 0],
    );
    res.render('my_reviews', { reviews });
  } catch (err) {
    next(err);
  }
});

router.get('/wishlist', async (req, res, next) => {
  try {
    const items = await db.all(
      'SELECT id, url, title, summary, created_at FROM wishlist_items WHERE customer_id = $1 ORDER BY id DESC',
      [req.user.customer_id || 0],
    );
    res.render('wishlist', { items, error: null });
  } catch (err) {
    next(err);
  }
});

router.post('/wishlist', async (req, res, next) => {
  if (!req.user.customer_id) return res.redirect('/account');
  try {
    let card;
    try {
      card = await preview(String(req.body.url || '').trim());
    } catch (err) {
      const items = await db.all(
        'SELECT id, url, title, summary, created_at FROM wishlist_items WHERE customer_id = $1 ORDER BY id DESC',
        [req.user.customer_id],
      );
      return res.status(400).render('wishlist', { items, error: `We could not preview that link: ${err.message}` });
    }
    await db.query(
      `INSERT INTO wishlist_items (customer_id, url, title, summary, created_at) VALUES ($1, $2, $3, $4, now())`,
      [req.user.customer_id, card.url, card.title, `${card.status} \u00b7 ${card.summary}`],
    );
    return res.redirect(303, '/account/wishlist');
  } catch (err) {
    return next(err);
  }
});

router.post('/wishlist/:id/delete', async (req, res, next) => {
  try {
    await db.query('DELETE FROM wishlist_items WHERE id = $1 AND customer_id = $2', [req.params.id, req.user.customer_id || 0]);
    res.redirect(303, '/account/wishlist');
  } catch (err) {
    next(err);
  }
});

module.exports = router;
