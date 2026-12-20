'use strict';
const express = require('express');
const format = require('pg-format');
const db = require('../db');
const markdown = require('../lib/markdown');
const { escapeText } = require('../lib/html');
const { requireLogin } = require('../auth');

const router = express.Router();
const PAGE_SIZE = 24;

router.get('/', async (req, res, next) => {
  try {
    const featured = await db.catalogue.all(
      'SELECT id, name, category, price_cents FROM products WHERE stock > 0 ORDER BY stock DESC, id LIMIT 8');
    const categories = await db.catalogue.all('SELECT category, count(*)::int AS n FROM products GROUP BY category ORDER BY category');
    res.render('home', { featured, categories });
  } catch (err) {
    next(err);
  }
});

router.get('/products', async (req, res, next) => {
  try {
    const page = Math.max(1, Number.parseInt(req.query.page, 10) || 1);
    const category = typeof req.query.category === 'string' && req.query.category ? req.query.category : null;
    const where = category ? format('WHERE category = %L', category) : '';
    const products = await db.catalogue.all(format(
      'SELECT id, sku, name, category, price_cents, stock FROM products %s ORDER BY name LIMIT %s OFFSET %s',
      where, PAGE_SIZE, (page - 1) * PAGE_SIZE,
    ));
    const categories = await db.catalogue.all('SELECT DISTINCT category FROM products ORDER BY category');
    res.render('products', { products, categories, category, page, pageSize: PAGE_SIZE });
  } catch (err) {
    next(err);
  }
});

router.get('/products/:id', async (req, res, next) => {
  try {
    const product = await db.one('SELECT * FROM products WHERE id = $1', [req.params.id]);
    if (!product) return next();
    const reviews = await db.all(
      `SELECT r.rating, r.title, r.body, r.body_html, r.created_at, c.full_name
         FROM reviews r JOIN customers c ON c.id = r.customer_id
        WHERE r.product_id = $1 AND r.status = 'published' ORDER BY r.created_at DESC LIMIT 20`,
      [product.id],
    );
    const posted = req.query.posted === '1';
    return res.render('product', { product, reviews, posted, escapeText });
  } catch (err) {
    return next(err);
  }
});

router.post('/products/:id/reviews', requireLogin, async (req, res, next) => {
  try {
    const product = await db.one('SELECT id FROM products WHERE id = $1', [req.params.id]);
    if (!product) return next();
    if (!req.user.customer_id) return res.redirect(`/products/${product.id}`);
    const rating = Math.min(5, Math.max(1, Number.parseInt(req.body.rating, 10) || 5));
    const title = String(req.body.title || '').trim().slice(0, 120) || 'Review';
    const body = String(req.body.body || '').slice(0, 4000);
    await db.query(
      `INSERT INTO reviews (product_id, customer_id, rating, title, body, body_html, status, created_at)
       VALUES ($1, $2, $3, $4, $5, $6, 'pending', now())`,
      [product.id, req.user.customer_id, rating, title, body, markdown.render(body)],
    );
    return res.redirect(303, `/products/${product.id}?posted=1`);
  } catch (err) {
    return next(err);
  }
});

router.get('/search', async (req, res, next) => {
  const q = typeof req.query.q === 'string' ? req.query.q.trim() : '';
  try {
    let results = [];
    let message = null;
    if (q) {
      results = await db.catalogue.all(
        `SELECT id, name, category, price_cents FROM products
          WHERE name ILIKE '%${q}%' OR description ILIKE '%${q}%' ORDER BY name LIMIT 50`,
      );
      if (!results.length) message = `No results for <strong>${q}</strong>. Try a shorter search term.`;
    }
    res.render('search', { q, results, message });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
