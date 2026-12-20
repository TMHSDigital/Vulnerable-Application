<section class="panel narrow">
  <h1>Sign in</h1>
  <p class="muted">For Northgate Supply Co. staff. Customers can reach us through the <a href="/contact">contact form</a>.</p>
  <?php if ($error): ?><p class="flash error"><?= e($error) ?></p><?php endif; ?>
  <form method="post" action="/login" class="stack">
    <?= csrf_field() ?>
    <label>Username <input name="username" value="<?= e($username) ?>" autocomplete="username" required></label>
    <label>Password <input name="password" type="password" autocomplete="current-password" required></label>
    <label class="check"><input type="checkbox" name="remember" value="1"> Keep me signed in on this computer</label>
    <button type="submit">Sign in</button>
  </form>
</section>
