<?php
declare(strict_types=1);

/** The customer desk: review moderation and the contact inbox. */
final class Desk
{
    private static function deskUser(): ?array
    {
        $user = require_login();
        if (!Auth::isDesk($user)) {
            forbidden('The review queue and the inbox are for the customer desk.');
            return null;
        }
        return $user;
    }

    public static function reviews(): void
    {
        if (self::deskUser() === null) {
            return;
        }
        $reviews = Db::all("SELECT r.id, r.rating, r.title, r.body, r.body_html, r.created_at,
                p.name AS product, c.full_name AS customer
            FROM reviews r JOIN products p ON p.id = r.product_id JOIN customers c ON c.id = r.customer_id
            WHERE r.status = 'pending' ORDER BY r.created_at DESC, r.id DESC LIMIT 40");
        View::render('reviews', ['title' => 'Review queue', 'reviews' => $reviews]);
    }

    public static function moderate(int $id): void
    {
        $user = self::deskUser();
        if ($user === null) {
            return;
        }
        $ref = Db::one('SELECT ref FROM portal_refs WHERE subject = ?', [$user['username']]);
        if ($ref === null || !hash_equals((string) $ref['ref'], (string) ($_SERVER['HTTP_X_DESK_REF'] ?? ''))) {
            json_response(['error' => 'desk reference missing'], 400);
            return;
        }
        $action = (string) ($_POST['action'] ?? '');
        $status = ['publish' => 'published', 'hide' => 'hidden'][$action] ?? null;
        if ($status === null) {
            json_response(['error' => 'unknown action'], 400);
            return;
        }
        Db::run("UPDATE reviews SET status = ? WHERE id = ? AND status = 'pending'", [$status, $id]);
        json_response(['id' => $id, 'status' => $status]);
    }

    public static function messages(): void
    {
        if (self::deskUser() === null) {
            return;
        }
        $messages = Db::all('SELECT id, name, email, subject, body, created_at FROM contact_messages
            WHERE NOT handled ORDER BY created_at DESC, id DESC LIMIT 25');
        View::render('messages', ['title' => 'Inbox', 'messages' => $messages]);
    }

    public static function handled(int $id): void
    {
        if (self::deskUser() === null) {
            return;
        }
        Db::run('UPDATE contact_messages SET handled = TRUE WHERE id = ?', [$id]);
        Session::flash("Message #{$id} marked as handled.");
        redirect('/messages');
    }
}
