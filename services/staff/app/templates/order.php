<h1>Order #<?= (int) $order['id'] ?></h1>
<dl class="facts">
  <dt>Customer</dt><dd><?= e($order['full_name']) ?> (<?= e($order['email']) ?>)</dd>
  <dt>Status</dt><dd><?= e($order['status']) ?></dd>
  <dt>Ship to</dt><dd><?= e($order['shipping_city']) ?></dd>
  <dt>Placed</dt><dd><?= e(substr((string) $order['placed_at'], 0, 16)) ?></dd>
  <?php if ($order['coupon_code']): ?><dt>Coupon</dt><dd><?= e($order['coupon_code']) ?> (−<?= money($order['discount_cents']) ?>)</dd><?php endif; ?>
  <dt>Total</dt><dd class="order-total"><?= money($order['total_cents']) ?></dd>
  <dt>Card on file</dt><dd><?= $card ? e(ucfirst($card['brand']) . ' ending ' . $card['last4'] . ', expires ' . $card['expires']) : 'none' ?></dd>
</dl>

<h2>Items and refund request</h2>
<form method="post" action="/orders/<?= (int) $order['id'] ?>/refunds" class="refund-form">
  <?= csrf_field() ?>
  <table>
    <tr><th>SKU</th><th>Item</th><th>Qty</th><th>Unit price</th><th>Refund qty</th></tr>
    <?php foreach ($lines as $l): ?>
    <tr>
      <td><?= e($l['sku']) ?></td><td><?= e($l['name']) ?></td><td><?= (int) $l['qty'] ?></td>
      <td><?= money($l['unit_price_cents']) ?></td>
      <td><input type="number" name="qty[<?= (int) $l['id'] ?>]" value="0" min="0" max="<?= (int) $l['qty'] ?>"></td>
    </tr>
    <?php endforeach; ?>
  </table>
  <label>Reason <input name="reason" maxlength="200" placeholder="Damaged on arrival"></label>
  <button>Request refund</button>
</form>

<h2>Refunds on this order</h2>
<?php if (!$refunds): ?><p class="muted">No refunds yet.</p><?php else: ?>
<table>
  <tr><th>#</th><th>Amount</th><th>Reason</th><th>Status</th><th>Requested by</th><th>Date</th></tr>
  <?php foreach ($refunds as $r): ?>
  <tr><td><?= (int) $r['id'] ?></td><td><?= money($r['amount_cents']) ?></td><td><?= e($r['reason']) ?></td>
      <td><?= e($r['status']) ?></td><td><?= e($r['requested_by']) ?></td><td><?= e(substr((string) $r['created_at'], 0, 10)) ?></td></tr>
  <?php endforeach; ?>
</table>
<?php endif; ?>
