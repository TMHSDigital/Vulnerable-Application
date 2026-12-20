<h1>Documents</h1>
<p class="muted">Delivery notes, rotas and scans shared with the depot team. Report inputs (count sheets,
price lists) go to the reports team's exchange folder and are not published on the site.</p>
<form method="post" action="/documents" enctype="multipart/form-data" class="stack narrow">
  <?= csrf_field() ?>
  <label>File (up to 4 MB) <input type="file" name="document"></label>
  <label>Folder
    <select name="folder">
      <option value="">Shared documents</option>
      <option value="reports">Report inputs</option>
    </select>
  </label>
  <button>Upload</button>
</form>
<h2>Shared documents</h2>
<table>
  <tr><th>Name</th><th>Size</th><th>Uploaded</th></tr>
  <?php foreach ($files as $f): ?>
  <tr><td><a href="/files/<?= e(rawurlencode($f['name'])) ?>"><?= e($f['name']) ?></a></td>
      <td><?= number_format($f['size'] / 1024, 1) ?> KB</td><td><?= e(date('Y-m-d H:i', $f['modified'])) ?></td></tr>
  <?php endforeach; ?>
</table>
<h2>Report inputs</h2>
<table>
  <tr><th>Name</th><th>Size</th><th>Updated</th></tr>
  <?php foreach ($inputs as $f): ?>
  <tr><td><?= e($f['name']) ?></td>
      <td><?= number_format($f['size'] / 1024, 1) ?> KB</td><td><?= e(date('Y-m-d H:i', $f['modified'])) ?></td></tr>
  <?php endforeach; ?>
</table>
