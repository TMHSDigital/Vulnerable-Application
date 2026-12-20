'use strict';
const crypto = require('crypto');

const ITERATIONS = 10000;

function hash(password) {
  const salt = crypto.randomBytes(8).toString('hex');
  const digest = crypto.pbkdf2Sync(password, salt, ITERATIONS, 32, 'sha256').toString('hex');
  return `pbkdf2_sha256$${ITERATIONS}$${salt}$${digest}`;
}

function verify(password, stored) {
  const parts = String(stored || '').split('$');
  if (parts.length !== 4 || parts[0] !== 'pbkdf2_sha256') return false;
  const expected = Buffer.from(parts[3], 'hex');
  const actual = crypto.pbkdf2Sync(String(password), parts[2], Number(parts[1]), expected.length, 'sha256');
  return expected.length > 0 && crypto.timingSafeEqual(expected, actual);
}

module.exports = { hash, verify };
