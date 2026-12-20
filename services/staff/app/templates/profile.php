<h1>Your profile</h1>
<dl class="facts">
  <dt>Username</dt><dd><?= e($me['username']) ?></dd>
  <dt>Role</dt><dd><?= e($me['job_title']) ?></dd>
  <dt>Email</dt><dd><?= e($me['email']) ?></dd>
</dl>
<form method="post" action="/profile" class="stack narrow">
  <?= csrf_field() ?>
  <label>Display name <input name="display_name" value="<?= e($me['display_name']) ?>" maxlength="120" required></label>
  <button>Save</button>
</form>
<h2>Photo</h2>
<form method="post" action="/profile/photo" enctype="multipart/form-data" class="stack narrow">
  <?= csrf_field() ?>
  <label>Image (PNG, JPEG or GIF, up to 2 MB) <input type="file" name="photo" accept="image/png,image/jpeg,image/gif"></label>
  <button>Upload photo</button>
</form>
