<?php
declare(strict_types=1);

final class Orders
{
    private const PER_PAGE = 30;

    public static function index(): void
    {
        require_login();
        $q = trim((string) ($_GET['q'] ?? ''));
        $page = max(1, (int) ($_GET['page'] ?? 1));
        $where = '';
        $params = [];
        if (ctype_digit($q)) {
            $where = 'WHERE o.id = ?';
            $params[] = (int) $q;
        } elseif ($q !== '') {
            $where = 'WHERE c.full_name ILIKE ?';
            $params[] = '%' . addcslashes($q, '%_\\') . '%';
        }
        $orders = Db::all("SELECT o.id, o.status, o.total_cents, o.placed_at, o.shipping_city, c.full_name
            FROM orders o JOIN customers c ON c.id = o.customer_id {$where}
            ORDER BY o.placed_at DESC, o.id DESC LIMIT " . self::PER_PAGE . ' OFFSET ' . (($page - 1) * self::PER_PAGE), $params);
        View::render('orders', ['title' => 'Orders', 'orders' => $orders, 'q' => $q, 'page' => $page,
            'more' => count($orders) === self::PER_PAGE]);
    }

    public static function show(int $id): void
    {
        require_login();
        $order = Db::one('SELECT o.id, o.customer_id, o.status, o.shipping_city, o.coupon_code, o.discount_cents,
            o.total_cents, o.placed_at, c.full_name, c.email FROM orders o JOIN customers c ON c.id = o.customer_id
            WHERE o.id = ?', [$id]);
        if ($order === null) {
            not_found();
            return;
        }
        $lines = self::lines($id);
        $refunds = Db::all('SELECT r.id, r.amount_cents, r.reason, r.status, r.created_at, e.display_name AS requested_by
            FROM refunds r LEFT JOIN employees e ON e.id = r.requested_by WHERE r.order_id = ? ORDER BY r.id', [$id]);
        View::render('order', ['title' => "Order #{$id}", 'order' => $order, 'lines' => $lines,
            'refunds' => $refunds, 'card' => self::cardOnFile((int) $order['customer_id'])]);
    }

    public static function lines(int $orderId): array
    {
        return Db::all('SELECT l.id, l.qty, l.unit_price_cents, p.sku, p.name FROM order_lines l
            JOIN products p ON p.id = l.product_id WHERE l.order_id = ? ORDER BY l.id', [$orderId]);
    }

    private static function cardOnFile(int $customerId): ?array
    {
        try {
            $stmt = Db::cards()->prepare('SELECT brand, last4, expires FROM payment_tokens
                WHERE customer_id = ? ORDER BY created_at DESC LIMIT 1');
            $stmt->execute([$customerId]);
            $row = $stmt->fetch();
            return $row === false ? null : $row;
        } catch (PDOException $e) {
            error_log('staff portal: card lookup failed: ' . $e->getMessage());
            return null;
        }
    }
}
