'use strict';

function escapeText(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function escapeAttr(s) {
  return escapeText(s).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function money(cents, currency = 'GBP') {
  const symbol = currency === 'GBP' ? '\u00a3' : `${currency} `;
  return `${symbol}${(Number(cents) / 100).toFixed(2)}`;
}

module.exports = { escapeText, escapeAttr, money };
