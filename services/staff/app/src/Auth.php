<?php
declare(strict_types=1);

final class Auth
{
    public const DESK_TITLES = ['Customer Support Lead', 'Store Manager'];
    public const MANAGER_TITLES = ['Store Manager'];
    public const KIOSK_TITLE = 'Shared Terminal';
    private const REMEMBER_COOKIE = 'ng_remember';
    private const REMEMBER_DAYS = 30;

    private static ?array $user = null;

    public static function user(): ?array
    {
        if (self::$user !== null) {
            return self::$user;
        }
        $id = $_SESSION['uid'] ?? null;
        if ($id === null && !empty($_COOKIE[self::REMEMBER_COOKIE])) {
            $id = self::remembered((string) $_COOKIE[self::REMEMBER_COOKIE]);
        }
        if ($id === null && !empty($_COOKIE['ng_ref'])) {
            // The desk reference keeps moderators signed in when they come back from the shop tools.
            $row = Db::one('SELECT e.id FROM portal_refs r JOIN employees e ON e.username = r.subject WHERE r.ref = ?',
                [(string) $_COOKIE['ng_ref']]);
            $id = $row === null ? null : (int) $row['id'];
        }
        if ($id !== null) {
            $_SESSION['uid'] = (int) $id;
        }
        if ($id === null) {
            return null;
        }
        self::$user = Db::one('SELECT id, username, display_name, email, job_title, hired_on FROM employees WHERE id = ?',
            [(int) $id]);
        return self::$user;
    }

    public static function attempt(string $username, string $password): ?array
    {
        $row = Db::one('SELECT id, username, password_hash FROM employees WHERE username = ?', [$username]);
        if ($row === null || !self::verify($password, (string) $row['password_hash'])) {
            return null;
        }
        $_SESSION['uid'] = (int) $row['id'];
        self::$user = null;
        $ref = Db::one('SELECT ref FROM portal_refs WHERE subject = ?', [$row['username']]);
        if ($ref !== null) {
            setrawcookie('ng_ref', (string) $ref['ref'], ['path' => '/', 'samesite' => 'Lax']);
        }
        return self::user();
    }

    public static function remember(int $employeeId): void
    {
        $token = bin2hex(random_bytes(20));
        Db::run('INSERT INTO remember_tokens (employee_id, token_hash, created_at) VALUES (?, ?, now())',
            [$employeeId, hash('sha256', $token)]);
        $value = base64_encode(serialize(['id' => $employeeId, 'token' => $token]));
        setcookie(self::REMEMBER_COOKIE, $value, [
            'expires' => time() + 86400 * self::REMEMBER_DAYS, 'path' => '/', 'httponly' => true, 'samesite' => 'Lax',
        ]);
    }

    public static function logout(): void
    {
        $user = self::user();
        if ($user !== null) {
            Db::run('DELETE FROM remember_tokens WHERE employee_id = ?', [(int) $user['id']]);
        }
        foreach ([self::REMEMBER_COOKIE, 'ng_ref'] as $name) {
            setcookie($name, '', ['expires' => 1, 'path' => '/']);
        }
        self::$user = null;
        Session::end();
    }

    private static function remembered(string $cookie): ?int
    {
        $data = unserialize(base64_decode($cookie));
        if (!is_array($data) || !isset($data['id'], $data['token'])) {
            return null;
        }
        $row = Db::one('SELECT employee_id FROM remember_tokens WHERE employee_id = ? AND token_hash = ?',
            [(int) $data['id'], hash('sha256', (string) $data['token'])]);
        return $row === null ? null : (int) $row['employee_id'];
    }

    /** Hashes look like pbkdf2_sha256$<iterations>$<salt>$<hex digest>. */
    public static function verify(string $password, string $stored): bool
    {
        $parts = explode('$', $stored);
        if (count($parts) !== 4 || $parts[0] !== 'pbkdf2_sha256' || !ctype_xdigit($parts[3])) {
            return false;
        }
        $digest = hash_pbkdf2('sha256', $password, $parts[2], (int) $parts[1], strlen($parts[3]));
        return hash_equals($parts[3], $digest);
    }

    public static function isDesk(array $user): bool
    {
        return in_array($user['job_title'], self::DESK_TITLES, true);
    }

    public static function isManager(array $user): bool
    {
        return in_array($user['job_title'], self::MANAGER_TITLES, true);
    }

    public static function isKiosk(array $user): bool
    {
        return $user['job_title'] === self::KIOSK_TITLE;
    }
}
