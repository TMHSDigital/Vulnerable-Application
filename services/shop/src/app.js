'use strict';
const path = require('path');
const express = require('express');
const cookieParser = require('cookie-parser');
const config = require('./config');
const auth = require('./auth');
const { siteUrl } = require('./lib/urls');
const { money } = require('./lib/html');

const app = express();
app.set('view engine', 'ejs');
app.set('views', path.join(__dirname, '..', 'views'));
app.disable('x-powered-by');

app.use(express.json({
  limit: '100kb',
  type: ['application/json', 'application/csp-report'],
  verify: (req, res, buf) => { req.rawBody = buf.toString('utf8'); },
}));
app.use(express.urlencoded({ extended: false, limit: '100kb' }));
app.use(cookieParser());

app.get('/healthz', (req, res) => res.set('Cache-Control', 'no-store').send('ok'));
app.use('/static', express.static(path.join(__dirname, '..', 'public'), { maxAge: '30s', index: false }));
app.get('/favicon.ico', (req, res) => res.set('Cache-Control', 'public, max-age=30')
  .sendFile(path.join(__dirname, '..', 'public', 'favicon.ico')));

app.use((req, res, next) => {
  res.locals.assetBase = siteUrl(req);
  res.locals.money = (cents) => money(cents, config.currency);
  res.locals.path = req.path;
  res.locals.user = null;
  next();
});

app.use('/', require('./routes/wellknown'));
app.use('/api', auth.apiAuth, require('./routes/api'));

app.use(auth.session);
app.use((req, res, next) => {
  if (req.method === 'GET') {
    res.set('Cache-Control', req.user ? 'private, no-store' : 'public, max-age=30');
    res.set('Content-Security-Policy-Report-Only', "default-src 'self'; script-src 'self'; report-uri /csp-report");
  }
  next();
});
app.use('/', require('./routes/catalog'));
app.use('/', require('./routes/session'));
app.use('/account', require('./routes/account'));
app.use('/', require('./routes/cart'));
app.use('/admin', require('./routes/admin'));

app.use((req, res) => {
  res.status(404).set('Cache-Control', 'no-store').render('notfound');
});

// Error pages. Outside production they carry diagnostics for whoever is debugging.
app.use((err, req, res, next) => { // eslint-disable-line no-unused-vars
  const status = err.status || err.statusCode || 500;
  if (status >= 500) console.error(err);
  res.status(status).set('Cache-Control', 'no-store');
  const view = { status, message: status >= 500 ? 'Something went wrong on our side.' : err.message };
  if (app.get('env') !== 'production') {
    Object.assign(view, {
      message: err.message,
      stack: err.stack,
      details: {
        database: `postgres://${config.db.user}@${config.db.host}:${config.db.port}/${config.db.database}`,
        release: process.env.RELEASE_REF,
        node: process.version,
        url: req.originalUrl,
      },
    });
  }
  if (req.originalUrl.startsWith('/api/')) return res.json({ error: view.message, ...(view.stack ? { stack: view.stack, details: view.details } : {}) });
  return res.render('error', view);
});

module.exports = app;
