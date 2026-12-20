<h1>Shift report</h1>
<form method="get" action="/shifts" class="search">
  <select name="period">
    <?php foreach ($periods as $p): ?><option value="<?= e($p) ?>" <?= $p === $period ? 'selected' : '' ?>><?= e($p) ?></option><?php endforeach; ?>
  </select>
  <?php if (Auth::isManager($user)): ?><input name="employee" value="<?= e($name) ?>" placeholder="Display name"><?php endif; ?>
  <button>Show</button>
</form>
<p>Shifts for <strong><?= e($name) ?></strong> in <?= e($period) ?>.</p>
<?php if ($error): ?><p class="flash error"><?= e($error) ?></p><?php endif; ?>
<table class="shifts">
  <tr><th>Date</th><th>From</th><th>To</th><th>Station</th></tr>
  <?php foreach ($rows as $r): ?>
  <tr><td><?= e((string) $r['shift_date']) ?></td><td><?= e((string) $r['starts_at']) ?></td>
      <td><?= e((string) $r['ends_at']) ?></td><td><?= e((string) $r['station']) ?></td></tr>
  <?php endforeach; ?>
</table>
<p><?= count($rows) ?> shifts, <?= (int) $hours ?> hours.
<?php if ($pay): ?> Pay preview: <?= money($pay['gross_cents']) ?> gross, <?= money($pay['net_cents']) ?> net.<?php endif; ?></p>
