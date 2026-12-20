<h1>Staff directory</h1>
<table>
  <tr><th>Name</th><th>Role</th><th>Username</th><th>Email</th><th>Started</th></tr>
  <?php foreach ($people as $p): ?>
  <tr><td><?= e($p['display_name']) ?></td><td><?= e($p['job_title']) ?></td><td><?= e($p['username']) ?></td>
      <td><?= e($p['email']) ?></td><td><?= e($p['hired_on']) ?></td></tr>
  <?php endforeach; ?>
</table>
