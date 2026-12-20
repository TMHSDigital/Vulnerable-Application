<h1>Hello, <?= e($user['display_name']) ?></h1>
<section class="tiles">
  <a class="tile" href="/refunds"><strong><?= (int) $counts['refunds'] ?></strong> refunds waiting</a>
  <?php if (Auth::isDesk($user)): ?>
  <a class="tile" href="/reviews"><strong><?= (int) $counts['reviews'] ?></strong> reviews to moderate</a>
  <a class="tile" href="/messages"><strong><?= (int) $counts['messages'] ?></strong> unanswered messages</a>
  <?php endif; ?>
  <a class="tile" href="/inventory"><strong><?= (int) $counts['low_stock'] ?></strong> products low on stock</a>
</section>
<h2>Your recent shifts</h2>
<table>
  <tr><th>Date</th><th>From</th><th>To</th><th>Station</th></tr>
  <?php foreach ($shifts as $s): ?>
  <tr><td><?= e($s['shift_date']) ?></td><td><?= e($s['starts_at']) ?></td><td><?= e($s['ends_at']) ?></td><td><?= e($s['station']) ?></td></tr>
  <?php endforeach; ?>
</table>
