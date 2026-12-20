<h1>Preview: <?= e($name) ?></h1>
<p><a href="/reports/<?= e(rawurlencode($name)) ?>/edit">Edit this template</a>
  · Period:
  <?php foreach ($periods as $p): ?>
  <a href="/reports/<?= e(rawurlencode($name)) ?>?days=<?= (int) $p ?>"<?= $days === $p ? ' class="current"' : '' ?>>last <?= (int) $p ?> days</a>
  <?php endforeach; ?>
</p>
<iframe class="preview" sandbox srcdoc="<?= e($html) ?>"></iframe>
