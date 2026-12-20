'use strict';
const crypto = require('crypto');
const express = require('express');
const db = require('../db');
const accounts = require('../accounts');
const carts = require('../carts');
const mailer = require('../mailer');
const passwords = require('../passwords');
const auth = require('../auth');
const { siteUrl, safeNext } = require('../lib/urls');

const router = express.Router();
const USERNAME = /^[^\s<>"'&]{3,32}$/u;

router.get('/login', (req, res) => {
  res.render('login', { next: req.query.next || '', error: null, username: '' });
});

router.post('/login', async (req, res, next) => {
  try {
    const user = await accounts.findByLogin(req.body.username);
    if (!user || !passwords.verify(req.body.password, user.password_hash)) {
      return res.status(401).render('login', {
        next: req.body.next || '', error: 'That username and password do not match.', username: req.body.username || '',
      });
    }
    if (user.role === 'admin') {
      return res.status(403).render('login', {
        next: '', error: 'Administrators sign in through the shop administration page.', username: '',
      });
    }
    await carts.adoptGuestCart(req, res, user.customer_id);
    auth.issue(res, { uid: user.id, sub: auth.sessionName(user.username), role: user.role });
    return res.redirect(303, safeNext(req.body.next || req.query.next));
  } catch (err) {
    return next(err);
  }
});

router.post('/logout', (req, res) => {
  auth.clear(res);
  res.redirect(303, '/');
});
router.get('/logout', (req, res) => {
  auth.clear(res);
  res.redirect('/');
});

router.get('/register', (req, res) => {
  res.render('register', { error: null, form: {} });
});

router.post('/register', async (req, res, next) => {
  const form = {
    username: String(req.body.username || '').trim().toLowerCase(),
    email: String(req.body.email || '').trim().toLowerCase(),
    fullName: String(req.body.full_name || '').trim(),
    password: String(req.body.password || ''),
  };
  const fail = (error) => res.status(400).render('register', { error, form });
  try {
    if (!USERNAME.test(form.username)) return fail('Usernames are 3 to 32 characters, without spaces.');
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email)) return fail('Please enter a valid email address.');
    if (!form.fullName) return fail('Please tell us your name.');
    if (form.password.length < 8) return fail('Passwords need at least 8 characters.');
    if (await db.one('SELECT 1 FROM users WHERE username = $1', [form.username])) return fail('That username is taken.');
    if (await db.one('SELECT 1 FROM customers WHERE email = $1', [form.email])) {
      return fail('An account with that email already exists.');
    }
    const user = await accounts.register(form);
    const created = await accounts.findByLogin(user.username);
    await carts.adoptGuestCart(req, res, created.customer_id);
    auth.issue(res, { uid: user.id, sub: auth.sessionName(user.username), role: 'customer' });
    return res.redirect(303, '/account?welcome=1');
  } catch (err) {
    return next(err);
  }
});

router.get('/reset', (req, res) => {
  res.render('reset_request', { sent: null, error: null, email: '' });
});

router.post('/reset', async (req, res, next) => {
  const email = String(req.body.email || '').trim().toLowerCase();
  try {
    const user = await db.one('SELECT id, email, username, role FROM users WHERE lower(email) = $1', [email]);
    if (!user) {
      return res.status(404).render('reset_request', {
        sent: null, email, error: 'We could not find an account with that email address.',
      });
    }
    if (user.role === 'admin') {
      // Console accounts are managed by the store owner, not by email.
      return res.status(403).render('reset_request', {
        sent: null, email, error: 'This account cannot be reset online. Please contact the store owner.',
      });
    }
    const token = crypto.randomBytes(20).toString('hex');
    await db.query(
      `INSERT INTO password_resets (user_id, token, expires_at, created_at)
       VALUES ($1, $2, now() + interval '30 minutes', now())`,
      [user.id, token],
    );
    const link = `${siteUrl(req)}/reset/${token}`;
    await mailer.send({
      to: user.email,
      subject: 'Reset your Northgate password',
      text: `Hello ${user.username},\n\nSomeone asked to reset the password for your Northgate Supply Co. account.\n`
        + `Open this link within 30 minutes to choose a new one:\n\n${link}\n\nIf this was not you, ignore this email.\n`,
      html: `<p>Hello ${user.username},</p><p>Someone asked to reset the password for your Northgate Supply Co. account.</p>`
        + `<p><a href="${link}">Choose a new password</a> (valid for 30 minutes).</p><p>If this was not you, ignore this email.</p>`,
    });
    return res.render('reset_request', { sent: user.email, email: '', error: null });
  } catch (err) {
    return next(err);
  }
});

async function findReset(token) {
  return db.one(
    `SELECT r.id, r.user_id FROM password_resets r JOIN users u ON u.id = r.user_id
      WHERE r.token = $1 AND r.used_at IS NULL AND r.expires_at > now() AND u.role <> 'admin'`,
    [String(token)],
  );
}

router.get('/reset/:token', async (req, res, next) => {
  try {
    const reset = await findReset(req.params.token);
    res.set('Cache-Control', 'no-store');
    res.status(reset ? 200 : 404).render('reset_form', { token: req.params.token, valid: Boolean(reset), error: null });
  } catch (err) {
    next(err);
  }
});

router.post('/reset/:token', async (req, res, next) => {
  try {
    const reset = await findReset(req.params.token);
    if (!reset) return res.status(404).render('reset_form', { token: req.params.token, valid: false, error: null });
    const password = String(req.body.password || '');
    if (password.length < 8) {
      return res.status(400).render('reset_form', {
        token: req.params.token, valid: true, error: 'Passwords need at least 8 characters.',
      });
    }
    await accounts.setPassword(reset.user_id, password);
    await db.query('UPDATE password_resets SET used_at = now() WHERE id = $1', [reset.id]);
    return res.redirect(303, '/login?reset=1');
  } catch (err) {
    return next(err);
  }
});

module.exports = router;
