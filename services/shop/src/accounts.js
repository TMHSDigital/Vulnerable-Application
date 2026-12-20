'use strict';
const crypto = require('crypto');
const db = require('./db');
const passwords = require('./passwords');
const config = require('./config');

// API property -> customers column
const FIELDS = {
  id: 'id',
  email: 'email',
  fullName: 'full_name',
  phone: 'phone',
  city: 'city',
  loyaltyTier: 'loyalty_tier',
  storeCredit: 'store_credit_cents',
  profileNote: 'profile_note',
  joinedAt: 'joined_at',
};
const READ_ONLY = new Set(['id', 'email', 'joinedAt', 'storeCredit']);

function toAccount(row) {
  const account = {};
  for (const [prop, column] of Object.entries(FIELDS)) {
    if (row[column] !== undefined && row[column] !== null) account[prop] = row[column];
  }
  account.username = row.username;
  account.loyaltyTier = row.loyalty_tier || 'bronze';
  if (row.role === 'staff') account.isStaff = true;
  return account;
}

async function findByLogin(login) {
  const name = String(login || '').trim();
  return db.one(
    'SELECT id, customer_id, username, email, password_hash, role FROM users WHERE username = $1 OR lower(email) = lower($1)',
    [name.toLowerCase()],
  );
}

async function profile(user) {
  const row = await db.one(
    `SELECT c.*, u.username, u.role FROM users u LEFT JOIN customers c ON c.id = u.customer_id WHERE u.id = $1`,
    [user.id],
  );
  return row ? toAccount(row) : null;
}

async function update(user, changes) {
  const sets = [];
  const values = [];
  for (const [prop, value] of Object.entries(changes || {})) {
    if (!FIELDS[prop] || READ_ONLY.has(prop)) continue;
    values.push(value === '' ? null : value);
    sets.push(`${FIELDS[prop]} = $${values.length}`);
  }
  if (!sets.length || !user.customer_id) return profile(user);
  values.push(user.customer_id);
  await db.query(`UPDATE customers SET ${sets.join(', ')} WHERE id = $${values.length}`, values);
  return profile(user);
}

function giftCode() {
  const part = () => crypto.randomBytes(2).toString('hex').toUpperCase();
  return `GC-${part()}-${part()}`;
}

async function register({ username, email, fullName, password }) {
  return db.tx(async (client) => {
    const { rows: [customer] } = await client.query(
      `INSERT INTO customers (email, full_name, city, loyalty_tier, joined_at)
       VALUES ($1, $2, NULL, 'bronze', now()) RETURNING id`,
      [email, fullName],
    );
    const { rows: [user] } = await client.query(
      `INSERT INTO users (customer_id, username, email, password_hash, role, created_at)
       VALUES ($1, $2, $3, $4, 'customer', now()) RETURNING id, username`,
      [customer.id, username, email, passwords.hash(password)],
    );
    await client.query(
      `INSERT INTO gift_cards (code, initial_cents, balance_cents, issued_at, customer_id)
       VALUES ($1, $2, $2, now(), $3)`,
      [giftCode(), config.welcomeCardCents, customer.id],
    );
    return user;
  });
}

async function setPassword(userId, password) {
  await db.query('UPDATE users SET password_hash = $1 WHERE id = $2', [passwords.hash(password), userId]);
}

module.exports = { FIELDS, toAccount, findByLogin, profile, update, register, setPassword };
