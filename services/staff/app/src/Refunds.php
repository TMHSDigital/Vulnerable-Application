<?php
declare(strict_types=1);

final class Refunds
{
    private const DESK_MAILBOX = 'support@northgate.test';

    public static function index(): void
    {
        $user = require_login();
        $refunds = Db::all("SELECT r.id, r.order_id, r.amount_cents, r.reason, r.status, r.created_at,
                e.display_name AS requested_by
            FROM refunds r LEFT JOIN employees e ON e.id = r.requested_by
            ORDER BY (r.status = 'pending') DESC, r.created_at DESC, r.id DESC LIMIT 100");
        View::render('refunds', ['title' => 'Refunds', 'refunds' => $refunds, 'canDecide' => Auth::isDesk($user)]);
    }

    public static function create(int $id): void
    {
        $user = require_login();
        $order = Db::one('SELECT id, total_cents FROM orders WHERE id = ?', [$id]);
        if ($order === null) {
            not_found();
            return;
        }
        $requested = is_array($_POST['qty'] ?? null) ? $_POST['qty'] : [];
        $reason = trim((string) ($_POST['reason'] ?? ''));
        $picked = [];
        $amount = 0;
        foreach (Orders::lines($id) as $line) {
            $qty = (int) ($requested[$line['id']] ?? 0);
            if ($qty === 0) {
                continue;
            }
            if ($qty > (int) $line['qty']) {
                Session::flash("Only {$line['qty']} of {$line['name']} were ordered.", 'error');
                redirect("/orders/{$id}");
            }
            $picked[] = [(int) $line['id'], $qty, $qty * (int) $line['unit_price_cents']];
            $amount += $qty * (int) $line['unit_price_cents'];
        }
        if ($picked === [] || $amount <= 0 || $reason === '' || mb_strlen($reason) > 200) {
            Session::flash('Choose the items to refund and give a short reason.', 'error');
            redirect("/orders/{$id}");
        }

        $db = Db::staff();
        $db->beginTransaction();
        $stmt = $db->prepare("INSERT INTO refunds (order_id, amount_cents, reason, status, requested_by, created_at)
            VALUES (?, ?, ?, 'pending', ?, now()) RETURNING id");
        $stmt->execute([$id, $amount, $reason, (int) $user['id']]);
        $refundId = (int) $stmt->fetchColumn();
        $line = $db->prepare('INSERT INTO refund_lines (refund_id, order_line_id, qty, amount_cents) VALUES (?, ?, ?, ?)');
        foreach ($picked as [$lineId, $qty, $lineAmount]) {
            $line->execute([$refundId, $lineId, $qty, $lineAmount]);
        }
        self::log($refundId, (int) $user['id'], 'requested');
        $db->commit();

        Mailer::send(self::DESK_MAILBOX, "Refund #{$refundId} needs a decision",
            "{$user['display_name']} requested a refund of " . money($amount) . " on order #{$id}.\n"
            . "Reason: {$reason}\n\nApprove: " . site_url("/refunds/{$refundId}/approve")
            . "\nReject: " . site_url("/refunds/{$refundId}/reject") . "\n");
        Session::flash("Refund #{$refundId} for " . money($amount) . ' was sent for approval.');
        redirect("/orders/{$id}");
    }

    public static function approve(int $id): void
    {
        self::decide($id, 'approved');
    }

    public static function reject(int $id): void
    {
        self::decide($id, 'rejected');
    }

    private static function decide(int $id, string $status): void
    {
        $user = require_login();
        if (!Auth::isDesk($user)) {
            forbidden('Only the support lead and the store manager can decide refunds.');
            return;
        }
        $db = Db::staff();
        $db->beginTransaction();
        $changed = Db::run("UPDATE refunds SET status = ? WHERE id = ? AND status = 'pending'", [$status, $id]);
        if ($changed === 1) {
            self::log($id, (int) $user['id'], $status);
        }
        $db->commit();
        Session::flash($changed === 1 ? "Refund #{$id} {$status}." : "Refund #{$id} was already decided.");
        redirect('/refunds');
    }

    private static function log(int $refundId, int $employeeId, string $action): void
    {
        Db::run('INSERT INTO refund_events (refund_id, employee_id, action, client_ip, request_meta, device, created_at)
            VALUES (?, ?, ?, ?, ?::jsonb, ?, now())',
            [$refundId, $employeeId, $action, client_ip(), json_encode(request_meta(), JSON_UNESCAPED_SLASHES),
                device_id()]);
    }
}
