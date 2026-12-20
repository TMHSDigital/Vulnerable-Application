<h1>Review queue</h1>
<p class="muted">New product reviews from the web shop. Publish the ones that follow the guidelines.</p>
<?php if (!$reviews): ?><p>Nothing waiting.</p><?php endif; ?>
<?php foreach ($reviews as $r): ?>
<article class="review" data-review="<?= (int) $r['id'] ?>">
  <h3><?= e($r['title']) ?> <span class="stars"><?= str_repeat('★', (int) $r['rating']) ?></span></h3>
  <p class="muted"><?= e($r['customer']) ?> on <?= e($r['product']) ?>, <?= e(substr((string) $r['created_at'], 0, 10)) ?></p>
  <div class="review-body"><?= $r['body_html'] ?? '<p>' . e($r['body']) . '</p>' ?></div>
  <p>
    <button type="button" data-review-action="publish" data-review-id="<?= (int) $r['id'] ?>">Publish</button>
    <button type="button" data-review-action="hide" data-review-id="<?= (int) $r['id'] ?>">Hide</button>
  </p>
</article>
<?php endforeach; ?>
