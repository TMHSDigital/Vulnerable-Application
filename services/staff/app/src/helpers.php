<?php
declare(strict_types=1);

function e(?string $value): string
{
    return htmlspecialchars((string) $value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

function money(int|string|null $cents): string
{
    return '£' . number_format(((int) $cents) / 100, 2);
}

function redirect(string $to, int $status = 303): never
{
    header('Location: ' . $to, true, $status);
    exit;
}

function not_found(): void
{
    http_response_code(404);
    View::render('error', ['title' => 'Page not found', 'message' => 'There is nothing at this address.']);
}

function forbidden(string $message): void
{
    http_response_code(403);
    View::render('error', ['title' => 'Not permitted', 'message' => $message]);
}

function require_login(): array
{
    $user = Auth::user();
    if ($user === null) {
        redirect('/login');
    }
    return $user;
}

function csrf_field(): string
{
    return '<input type="hidden" name="_token" value="' . e(Session::token()) . '">';
}

function json_response(array $data, int $status = 200): void
{
    http_response_code($status);
    header('Content-Type: application/json');
    echo json_encode($data, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES);
}

/** A long-lived id for this browser, recorded with refund decisions. */
function device_id(): string
{
    $id = (string) ($_COOKIE['ng_device'] ?? '');
    if (!preg_match('/^[0-9a-f]{24}$/', $id)) {
        $id = bin2hex(random_bytes(12));
        setcookie('ng_device', $id, ['expires' => time() + 86400 * 365, 'path' => '/', 'httponly' => true,
            'samesite' => 'Lax']);
        $_COOKIE['ng_device'] = $id;
    }
    return $id;
}

function client_ip(): string
{
    return (string) ($_SERVER['HTTP_X_REAL_IP'] ?? $_SERVER['REMOTE_ADDR'] ?? '');
}

/** Request headers kept with refund decisions, minus credentials. */
function request_meta(): array
{
    $meta = [];
    foreach ($_SERVER as $key => $value) {
        if (str_starts_with($key, 'HTTP_') && !in_array($key, ['HTTP_COOKIE', 'HTTP_AUTHORIZATION'], true)) {
            $meta[strtolower(str_replace('_', '-', substr($key, 5)))] = (string) $value;
        }
    }
    return $meta;
}

/** Escapes text and turns web addresses into links. */
function linkify(string $text): string
{
    return nl2br(preg_replace('~https?://[^\s<>"]+~', '<a href="$0" rel="nofollow noopener" target="_blank">$0</a>', e($text)));
}

function site_url(string $path): string
{
    return 'http://staff.northgate.test' . $path;
}
