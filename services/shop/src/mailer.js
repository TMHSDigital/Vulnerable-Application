'use strict';
const nodemailer = require('nodemailer');
const config = require('./config');

const transport = nodemailer.createTransport({
  host: config.smtp.host,
  port: config.smtp.port,
  secure: false,
  ignoreTLS: true,
});

async function send({ to, subject, text, html }) {
  return transport.sendMail({ from: config.smtp.from, to, subject, text, html });
}

module.exports = { send };
