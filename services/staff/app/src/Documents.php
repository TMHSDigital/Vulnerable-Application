<?php
declare(strict_types=1);

/** Shared documents: delivery notes, rotas and scans, served from /files/; report inputs go to the reports team. */
final class Documents
{
    private const DIR = SITE_ROOT . '/files';
    private const FOLDERS = ['' => self::DIR, 'reports' => SHARED_ROOT];

    private static function listing(string $dir): array
    {
        $files = [];
        foreach (scandir($dir) ?: [] as $name) {
            if ($name[0] !== '.' && is_file($dir . '/' . $name)) {
                $files[] = ['name' => $name, 'size' => filesize($dir . '/' . $name),
                    'modified' => filemtime($dir . '/' . $name)];
            }
        }
        usort($files, static fn ($a, $b) => $b['modified'] <=> $a['modified']);
        return $files;
    }

    public static function index(): void
    {
        require_login();
        View::render('documents', ['title' => 'Documents', 'files' => self::listing(self::DIR),
            'inputs' => self::listing(SHARED_ROOT)]);
    }

    public static function upload(): void
    {
        require_login();
        $file = $_FILES['document'] ?? null;
        if (!is_array($file) || ($file['error'] ?? UPLOAD_ERR_NO_FILE) !== UPLOAD_ERR_OK) {
            Session::flash('Choose a file to upload (up to 4 MB).', 'error');
            redirect('/documents');
        }
        $name = basename((string) $file['name']);
        if (strtolower(pathinfo($name, PATHINFO_EXTENSION)) === 'php') {
            Session::flash('PHP files cannot be uploaded.', 'error');
            redirect('/documents');
        }
        if (!preg_match('/^[A-Za-z0-9][A-Za-z0-9 ._-]{0,99}$/', $name)) {
            Session::flash('File names may use letters, digits, spaces, dots, dashes and underscores.', 'error');
            redirect('/documents');
        }
        $dir = self::FOLDERS[(string) ($_POST['folder'] ?? '')] ?? self::DIR;
        if (!move_uploaded_file($file['tmp_name'], $dir . '/' . $name)) {
            Session::flash('The file could not be saved.', 'error');
            redirect('/documents');
        }
        Session::flash("Uploaded {$name}.");
        redirect('/documents');
    }
}
