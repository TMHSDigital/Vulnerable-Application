'use strict';
const http = require('http');
const config = require('./config');
const db = require('./db');

class CheckoutError extends Error {
  constructor(message, status = 400) {
    super(message);
    this.status = status;
  }
}

// Reserves stock with the inventory service; it confirms each line and the price charged.
function reserve(rawBody, customerId) {
  const url = new URL('/v1/orders', config.inventoryUrl);
  return new Promise((resolve, reject) => {
    const req = http.request(url, {
      method: 'POST',
      timeout: 5000,
      headers: {
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(rawBody),
        'X-Customer-Id': String(customerId),
      },
    }, (res) => {
      let text = '';
      res.setEncoding('utf8');
      res.on('data', (c) => { text += c; });
      res.on('end', () => {
        if (res.statusCode >= 300) return reject(new CheckoutError('Some items could not be reserved.', 409));
        try {
          resolve(JSON.parse(text));
        } catch (err) {
          reject(new CheckoutError('Inventory answered with an unreadable reservation.', 502));
        }
      });
    });
    req.on('timeout', () => req.destroy(new CheckoutError('Inventory did not answer in time.', 504)));
    req.on('error', reject);
    req.end(rawBody);
  });
}

async function catalogue(ids) {
  const rows = await db.all('SELECT id, name, price_cents, stock FROM products WHERE id = ANY($1::int[])', [ids]);
  return new Map(rows.map((r) => [r.id, r]));
}

function validateLines(lines, products) {
  if (!Array.isArray(lines) || lines.length === 0 || lines.length > 50) {
    throw new CheckoutError('Your basket is empty.');
  }
  for (const line of lines) {
    const product = products.get(Number(line.product_id));
    if (!product) throw new CheckoutError('One of the items is no longer sold.');
    if (!Number.isInteger(line.qty) || line.qty < 1 || line.qty > 99) throw new CheckoutError('Check the quantities.');
    if (line.unit_price !== product.price_cents) {
      throw new CheckoutError('Prices have changed since you opened the basket. Please refresh.', 409);
    }
  }
}

async function couponsFor(codes) {
  const out = [];
  for (const code of codes) {
    const coupon = await db.one(
      'SELECT id, code, percent_off FROM coupons WHERE upper(code) = upper($1) AND active',
      [code],
    );
    if (coupon) out.push(coupon);
  }
  return out;
}

async function place({ user, body, rawBody, coupons }) {
  if (!user.customer_id) throw new CheckoutError('This account cannot place orders.', 403);
  const ids = (Array.isArray(body.lines) ? body.lines : []).map((l) => Number(l && l.product_id));
  const products = await catalogue(ids.filter(Number.isInteger));
  validateLines(body.lines, products);

  const reservation = await reserve(rawBody, user.customer_id);
  const confirmed = Array.isArray(reservation.lines) ? reservation.lines : [];
  if (confirmed.length !== body.lines.length) throw new CheckoutError('Some items could not be reserved.', 409);

  const subtotal = confirmed.reduce((sum, l) => sum + l.qty * l.unit_price, 0);
  const applied = await couponsFor(coupons);
  const discounts = applied.map((c) => ({ ...c, cents: Math.floor((subtotal * c.percent_off) / 100) }));
  const discount = Math.min(subtotal, discounts.reduce((s, d) => s + d.cents, 0));

  return db.tx(async (client) => {
    const { rows: [customer] } = await client.query(
      'SELECT store_credit_cents, city FROM customers WHERE id = $1 FOR UPDATE', [user.customer_id]);
    const due = subtotal - discount;
    const credit = body.use_credit ? Math.min(customer.store_credit_cents, due) : 0;
    const note = typeof body.note === 'string' ? body.note.slice(0, 500) : null;
    const { rows: [order] } = await client.query(
      `INSERT INTO orders (customer_id, status, shipping_city, coupon_code, discount_cents, total_cents, note, placed_at)
       VALUES ($1, 'processing', $2, $3, $4, $5, $6, now()) RETURNING id, total_cents`,
      [user.customer_id, customer.city, discounts.map((d) => d.code).join(',') || null, discount, due - credit, note],
    );
    for (const l of confirmed) {
      await client.query(
        'INSERT INTO order_lines (order_id, product_id, qty, unit_price_cents) VALUES ($1, $2, $3, $4)',
        [order.id, l.product_id, l.qty, l.unit_price],
      );
    }
    for (const d of discounts) {
      await client.query(
        'INSERT INTO order_coupons (order_id, coupon_id, code, discount_cents) VALUES ($1, $2, $3, $4)',
        [order.id, d.id, d.code, d.cents],
      );
    }
    if (credit > 0) {
      await client.query('UPDATE customers SET store_credit_cents = store_credit_cents - $1 WHERE id = $2',
        [credit, user.customer_id]);
    }
    return { id: order.id, total_cents: order.total_cents, reservation: reservation.reservation, discount_cents: discount };
  });
}

async function find(id) {
  const order = await db.one(
    `SELECT o.id, o.customer_id, o.status, o.shipping_city, o.coupon_code, o.discount_cents,
            o.total_cents, o.note, o.placed_at, c.full_name AS customer_name
       FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.id = $1`,
    [id],
  );
  if (!order) return null;
  order.lines = await db.all(
    `SELECT l.product_id, p.name, l.qty, l.unit_price_cents
       FROM order_lines l JOIN products p ON p.id = l.product_id WHERE l.order_id = $1 ORDER BY l.id`,
    [id],
  );
  return order;
}

async function forCustomer(customerId) {
  return db.all(
    `SELECT id, status, total_cents, placed_at FROM orders WHERE customer_id = $1 ORDER BY placed_at DESC, id DESC`,
    [customerId],
  );
}

module.exports = { place, find, forCustomer, CheckoutError };
