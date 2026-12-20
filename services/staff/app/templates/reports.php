<h1>Reports</h1>
<h2>Templates</h2>
<table>
  <tr><th>Template</th><th>Description</th><th></th></tr>
  <?php foreach ($templates as $t): if (!is_array($t) || !isset($t['name'])) { continue; } ?>
  <tr><td><?= e((string) $t['name']) ?></td><td><?= e((string) ($t['title'] ?? '')) ?></td>
      <td><a href="/reports/<?= e(rawurlencode((string) $t['name'])) ?>">Preview</a>
          · <a href="/reports/<?= e(rawurlencode((string) $t['name'])) ?>/edit">Edit</a></td></tr>
  <?php endforeach; ?>
</table>
<h2>Shared reports</h2>
<?php if (!$shared): ?>
<p class="muted">Nothing has been shared yet.</p>
<?php else: ?>
<table>
  <tr><th>Report</th><th>Owner</th><th>Created</th></tr>
  <?php foreach ($shared as $s): if (!is_array($s) || !isset($s['share'])) { continue; } ?>
  <tr><td><a href="/reports/shared/<?= e(rawurlencode(basename((string) $s['share']))) ?>"><?= e((string) ($s['title'] ?? '')) ?></a></td>
      <td><?= e((string) ($s['owner'] ?? '')) ?></td><td><?= e((string) ($s['created_at'] ?? '')) ?></td></tr>
  <?php endforeach; ?>
</table>
<?php endif; ?>
<h2>Exports</h2>
<p><a href="/reports/customers.csv">Customer list (CSV)</a></p>
