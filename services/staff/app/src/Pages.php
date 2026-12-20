<?php
declare(strict_types=1);

final class Pages
{
    private const PHOTO_DIR = SITE_ROOT . '/photos';
    private const PHOTO_TYPES = ['image/png' => 'png', 'image/jpeg' => 'jpg', 'image/gif' => 'gif'];

    public static function loginForm(): void
    {
        if (Auth::user() !== null) {
            redirect('/dashboard', 302);
        }
        View::render('login', ['title' => 'Sign in', 'username' => '', 'error' => null]);
    }

    public static function login(): void
    {
        $username = trim((string) ($_POST['username'] ?? ''));
        $user = Auth::attempt($username, (string) ($_POST['password'] ?? ''));
        if ($user === null) {
            http_response_code(401);
            View::render('login', ['title' => 'Sign in', 'username' => $username,
                'error' => 'That username and password do not match our records.']);
            return;
        }
        if (!empty($_POST['remember'])) {
            Auth::remember((int) $user['id']);
        }
        redirect('/dashboard');
    }

    public static function logout(): void
    {
        Auth::logout();
        redirect('/login');
    }

    public static function dashboard(): void
    {
        $user = require_login();
        if (Auth::isKiosk($user)) {
            $notices = Db::all('SELECT title, body, posted_at FROM kiosk_notices ORDER BY posted_at DESC, id DESC');
            View::render('kiosk', ['title' => 'Front counter', 'notices' => $notices]);
            return;
        }
        $counts = Db::one("SELECT
            (SELECT count(*) FROM refunds WHERE status = 'pending') AS refunds,
            (SELECT count(*) FROM reviews WHERE status = 'pending') AS reviews,
            (SELECT count(*) FROM contact_messages WHERE NOT handled) AS messages,
            (SELECT count(*) FROM products WHERE stock < 25) AS low_stock");
        $shifts = Db::all('SELECT shift_date, starts_at, ends_at, station FROM shifts
            WHERE employee_id = ? ORDER BY shift_date DESC LIMIT 5', [(int) $user['id']]);
        View::render('dashboard', ['title' => 'Dashboard', 'counts' => $counts, 'shifts' => $shifts]);
    }

    public static function inventory(): void
    {
        require_login();
        $q = trim((string) ($_GET['q'] ?? ''));
        $sql = 'SELECT sku, name, category, price_cents, stock, supplier FROM products';
        $params = [];
        if ($q !== '') {
            $sql .= ' WHERE name ILIKE ? OR sku ILIKE ?';
            $like = '%' . addcslashes($q, '%_\\') . '%';
            $params = [$like, $like];
        }
        $products = Db::all($sql . ' ORDER BY category, name LIMIT 200', $params);
        View::render('inventory', ['title' => 'Inventory', 'products' => $products, 'q' => $q]);
    }

    public static function directory(): void
    {
        require_login();
        $people = Db::all('SELECT username, display_name, job_title, email, hired_on FROM employees ORDER BY display_name');
        View::render('directory', ['title' => 'Staff directory', 'people' => $people]);
    }

    public static function profile(): void
    {
        $user = require_login();
        View::render('profile', ['title' => 'Your profile', 'me' => $user]);
    }

    public static function updateProfile(): void
    {
        $user = require_login();
        $name = trim((string) ($_POST['display_name'] ?? ''));
        if (mb_strlen($name) < 2 || mb_strlen($name) > 120) {
            Session::flash('Display names are 2 to 120 characters.', 'error');
            redirect('/profile');
        }
        Db::run('UPDATE employees SET display_name = ? WHERE id = ?', [$name, (int) $user['id']]);
        Session::flash('Your display name was updated.');
        redirect('/profile');
    }

    public static function uploadPhoto(): void
    {
        require_login();
        $file = $_FILES['photo'] ?? null;
        if (!is_array($file) || ($file['error'] ?? UPLOAD_ERR_NO_FILE) !== UPLOAD_ERR_OK || $file['size'] > 2 * 1024 * 1024) {
            Session::flash('Choose an image of up to 2 MB.', 'error');
            redirect('/profile');
        }
        $type = (new finfo(FILEINFO_MIME_TYPE))->file($file['tmp_name']);
        $ext = self::PHOTO_TYPES[$type] ?? null;
        if ($ext === null || @getimagesize($file['tmp_name']) === false) {
            Session::flash('Photos must be PNG, JPEG or GIF images.', 'error');
            redirect('/profile');
        }
        $name = bin2hex(random_bytes(16)) . '.' . $ext;
        if (!move_uploaded_file($file['tmp_name'], self::PHOTO_DIR . '/' . $name)) {
            Session::flash('The photo could not be saved.', 'error');
            redirect('/profile');
        }
        Session::flash('Photo saved: /photos/' . $name);
        redirect('/profile');
    }

    public static function help(): void
    {
        $page = (string) ($_GET['page'] ?? 'index.html');
        $page = str_replace('../', '', $page);
        $file = APP_ROOT . '/help/' . $page;
        if ($page === '' || !is_file($file)) {
            not_found();
            return;
        }
        $body = (string) file_get_contents($file);
        // Topic pages are HTML fragments; any other file is shown as plain text.
        if (dirname((string) realpath($file)) !== APP_ROOT . '/help') {
            $body = '<pre>' . e($body) . '</pre>';
        }
        View::render('help', ['title' => 'Help', 'body' => $body]);
    }

    public static function contactForm(): void
    {
        View::render('contact', ['title' => 'Contact the depot', 'sent' => isset($_GET['sent']), 'error' => null, 'form' => []]);
    }

    public static function contact(): void
    {
        $form = [];
        foreach (['name' => 80, 'email' => 120, 'subject' => 120, 'message' => 4000] as $field => $max) {
            $form[$field] = trim((string) ($_POST[$field] ?? ''));
            if ($form[$field] === '' || mb_strlen($form[$field]) > $max) {
                http_response_code(422);
                View::render('contact', ['title' => 'Contact the depot', 'sent' => false, 'form' => $form,
                    'error' => 'Please fill in every field (messages up to 4000 characters).']);
                return;
            }
        }
        if (!filter_var($form['email'], FILTER_VALIDATE_EMAIL)) {
            http_response_code(422);
            View::render('contact', ['title' => 'Contact the depot', 'sent' => false, 'form' => $form,
                'error' => 'Please enter a valid email address.']);
            return;
        }
        Db::run('INSERT INTO contact_messages (customer_id, name, email, subject, body, handled, created_at)
            VALUES (NULL, ?, ?, ?, ?, FALSE, now())', [$form['name'], $form['email'], $form['subject'], $form['message']]);
        Mailer::send('support@northgate.test', 'New message on the contact form',
            "A new message is waiting in the staff portal inbox:\n" . site_url('/messages') . "\n");
        redirect('/contact?sent=1');
    }
}
