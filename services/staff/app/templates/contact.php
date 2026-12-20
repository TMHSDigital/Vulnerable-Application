<section class="panel narrow">
  <h1>Contact the depot</h1>
  <?php if ($sent): ?>
  <p class="flash info">Thank you. The customer desk reads every message and will get back to you.</p>
  <?php else: ?>
  <p class="muted">Questions about an order, trade accounts or deliveries. We usually reply within one working day.</p>
  <?php if ($error): ?><p class="flash error"><?= e($error) ?></p><?php endif; ?>
  <form method="post" action="/contact" class="stack">
    <?= csrf_field() ?>
    <label>Your name <input name="name" value="<?= e($form['name'] ?? '') ?>" maxlength="80" required></label>
    <label>Email <input name="email" type="email" value="<?= e($form['email'] ?? '') ?>" maxlength="120" required></label>
    <label>Subject <input name="subject" value="<?= e($form['subject'] ?? '') ?>" maxlength="120" required></label>
    <label>Message <textarea name="message" rows="6" maxlength="4000" required><?= e($form['message'] ?? '') ?></textarea></label>
    <button type="submit">Send</button>
  </form>
  <?php endif; ?>
</section>
