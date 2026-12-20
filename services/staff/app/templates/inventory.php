<h1>Inventory</h1>
<form method="get" action="/inventory" class="search">
  <input name="q" value="<?= e($q) ?>" placeholder="Product name or SKU">
  <button>Search</button>
</form>
<table>
  <tr><th>SKU</th><th>Product</th><th>Department</th><th>Price</th><th>Stock</th><th>Supplier</th></tr>
  <?php foreach ($products as $p): ?>
  <tr class="<?= (int) $p['stock'] < 25 ? 'low' : '' ?>">
    <td><?= e($p['sku']) ?></td><td><?= e($p['name']) ?></td><td><?= e($p['category']) ?></td>
    <td><?= money($p['price_cents']) ?></td><td><?= (int) $p['stock'] ?></td><td><?= e($p['supplier']) ?></td>
  </tr>
  <?php endforeach; ?>
</table>
