'use strict';
const db = require('./db');

class GiftCardError extends Error {}

// Moves the remaining balance of a gift card onto the customer's store credit.
async function redeem(customerId, code) {
  const card = await db.one('SELECT id, balance_cents FROM gift_cards WHERE code = $1', [String(code || '').trim().toUpperCase()]);
  if (!card) throw new GiftCardError('We could not find that gift card.');
  if (card.balance_cents <= 0) throw new GiftCardError('This gift card has already been used.');

  const amount = card.balance_cents;
  await db.query(
    'INSERT INTO gift_card_redemptions (gift_card_id, order_id, amount_cents, redeemed_at) VALUES ($1, NULL, $2, now())',
    [card.id, amount],
  );
  await db.query('UPDATE customers SET store_credit_cents = store_credit_cents + $1 WHERE id = $2', [amount, customerId]);
  await db.query('UPDATE gift_cards SET balance_cents = $1 WHERE id = $2', [card.balance_cents - amount, card.id]);
  return amount;
}

async function forCustomer(customerId) {
  return db.all('SELECT code, initial_cents, balance_cents FROM gift_cards WHERE customer_id = $1 ORDER BY id', [customerId]);
}

module.exports = { redeem, forCustomer, GiftCardError };
