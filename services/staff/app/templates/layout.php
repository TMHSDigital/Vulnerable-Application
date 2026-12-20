<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title><?= e($title ?? 'Staff portal') ?> · Northgate Staff Portal</title>
<link rel="stylesheet" href="/assets/style.css">
<?php if ($user !== null): ?>
<meta name="csrf-token" content="<?= e(Session::token()) ?>">
<?php endif; ?>
</head>
<body>
<header class="topbar">
  <a class="brand" href="/">Northgate Supply Co. <span>Staff portal</span></a>
  <?php if ($user !== null): ?>
  <nav>
    <a href="/dashboard">Dashboard</a>
    <a href="/orders">Orders</a>
    <a href="/refunds">Refunds</a>
    <a href="/inventory">Inventory</a>
    <a href="/directory">Directory</a>
    <a href="/shifts">Shifts</a>
    <a href="/documents">Documents</a>
    <?php if (Auth::isDesk($user)): ?>
    <a href="/reviews">Reviews</a>
    <a href="/messages">Inbox</a>
    <?php endif; ?>
    <a href="/reports">Reports</a>
    <a href="/help">Help</a>
  </nav>
  <div class="who">
    <a href="/profile"><?= e($user['display_name']) ?></a>
    <form method="post" action="/logout" class="inline"><?= csrf_field() ?><button class="link">Sign out</button></form>
  </div>
  <?php else: ?>
  <nav><a href="/help">Help</a><a href="/contact">Contact the depot</a></nav>
  <?php endif; ?>
</header>
<main>
<?php foreach ($flash as $note): ?>
  <p class="flash <?= e($note['kind']) ?>"><?= e($note['message']) ?></p>
<?php endforeach; ?>
<?= $content ?>
</main>
<footer class="site-footer"><?= e(View::FOOTER) ?></footer>
<script src="/assets/app.js"></script>
</body>
</html>
