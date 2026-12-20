<h1>Orders</h1>
<form method="get" action="/orders" class="search">
  <input name="q" value="<?= e($q) ?>" placeholder="Order number or customer name">
  <button>Search</button>
</form>
<table>
  <tr><th>Order</th><th>Customer</th><th>City</th><th>Status</th><th>Total</th><th>Placed</th></tr>
  <?php foreach ($orders as $o): ?>
  <tr>
    <td><a href="/orders/<?= (int) $o['id'] ?>">#<?= (int) $o['id'] ?></a></td>
    <td><?= e($o['full_name']) ?></td><td><?= e($o['shipping_city']) ?></td><td><?= e($o['status']) ?></td>
    <td><?= money($o['total_cents']) ?></td><td><?= e(substr((string) $o['placed_at'], 0, 10)) ?></td>
  </tr>
  <?php endforeach; ?>
</table>
<p class="pager">
  <?php if ($page > 1): ?><a href="/orders?<?= e(http_build_query(['q' => $q, 'page' => $page - 1])) ?>">Newer</a><?php endif; ?>
  <?php if ($more): ?><a href="/orders?<?= e(http_build_query(['q' => $q, 'page' => $page + 1])) ?>">Older</a><?php endif; ?>
</p>
