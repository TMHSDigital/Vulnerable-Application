<h1>Edit template: <?= e($name) ?></h1>
<form method="post" action="/reports/<?= e(rawurlencode($name)) ?>/edit" class="stack">
  <?= csrf_field() ?>
  <textarea name="source" rows="16" class="code"><?= e($source) ?></textarea>
  <button>Save template</button>
</form>
<p><a href="/reports/<?= e(rawurlencode($name)) ?>">Preview</a></p>
