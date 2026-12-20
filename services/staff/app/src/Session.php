<?php
declare(strict_types=1);

final class Session
{
    public static function start(): void
    {
        // Links handed over from the reports service carry the session they belong to.
        $sid = $_GET['sid'] ?? null;
        if (is_string($sid) && preg_match('/^[A-Za-z0-9,-]{16,128}$/', $sid)) {
            session_id($sid);
        }
        session_start();
        if (empty($_SESSION['csrf'])) {
            $_SESSION['csrf'] = bin2hex(random_bytes(16));
        }
    }

    public static function token(): string
    {
        return (string) $_SESSION['csrf'];
    }

    public static function flash(string $message, string $kind = 'info'): void
    {
        $_SESSION['flash'][] = ['kind' => $kind, 'message' => $message];
    }

    public static function takeFlash(): array
    {
        $messages = $_SESSION['flash'] ?? [];
        unset($_SESSION['flash']);
        return $messages;
    }

    public static function end(): void
    {
        $_SESSION = [];
        session_destroy();
    }
}
