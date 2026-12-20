<h1>Inbox</h1>
<p class="muted">Messages sent through the contact form.</p>
<?php if (!$messages): ?><p>No unanswered messages.</p><?php endif; ?>
<?php foreach ($messages as $m): ?>
<article class="message">
  <h3><?= e($m['subject']) ?></h3>
  <p class="muted">From <?= e($m['name']) ?> &lt;<?= e($m['email']) ?>&gt;, <?= e(substr((string) $m['created_at'], 0, 16)) ?></p>
  <div class="message-body"><?= linkify((string) $m['body']) ?></div>
  <form method="post" action="/messages/<?= (int) $m['id'] ?>/handled" class="inline"><?= csrf_field() ?><button>Mark handled</button></form>
</article>
<?php endforeach; ?>
