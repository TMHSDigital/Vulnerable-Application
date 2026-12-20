<h1>Front counter</h1>
<p class="muted">Shared terminal. Please sign out when you leave the counter.</p>
<section class="notices">
<?php foreach ($notices as $n): ?>
  <article class="notice">
    <h3><?= e($n['title']) ?></h3>
    <p><?= e($n['body']) ?></p>
    <p class="muted"><?= e(substr((string) $n['posted_at'], 0, 10)) ?></p>
  </article>
<?php endforeach; ?>
</section>
