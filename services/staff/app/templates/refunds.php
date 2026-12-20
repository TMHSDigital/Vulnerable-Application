<h1>Refunds</h1>
<table>
  <tr><th>#</th><th>Order</th><th>Amount</th><th>Reason</th><th>Requested by</th><th>Date</th><th>Status</th></tr>
  <?php foreach ($refunds as $r): ?>
  <tr class="refund <?= e($r['status']) ?>">
    <td><?= (int) $r['id'] ?></td>
    <td><a href="/orders/<?= (int) $r['order_id'] ?>">#<?= (int) $r['order_id'] ?></a></td>
    <td><?= money($r['amount_cents']) ?></td><td><?= e($r['reason']) ?></td><td><?= e($r['requested_by']) ?></td>
    <td><?= e(substr((string) $r['created_at'], 0, 10)) ?></td>
    <td>
      <?= e($r['status']) ?>
      <?php if ($r['status'] === 'pending'): ?>
      <form method="post" action="/refunds/<?= (int) $r['id'] ?>/approve" class="inline"><?= csrf_field() ?><button <?= $canDecide ? '' : 'disabled' ?>>Approve</button></form>
      <form method="post" action="/refunds/<?= (int) $r['id'] ?>/reject" class="inline"><?= csrf_field() ?><button <?= $canDecide ? '' : 'disabled' ?>>Reject</button></form>
      <?php endif; ?>
    </td>
  </tr>
  <?php endforeach; ?>
</table>
