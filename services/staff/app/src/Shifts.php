<?php
declare(strict_types=1);

final class Shifts
{
    private const PERIODS = ['2025-10', '2025-11', '2025-12'];

    public static function report(): void
    {
        $user = require_login();
        $period = in_array($_GET['period'] ?? '', self::PERIODS, true) ? $_GET['period'] : '2025-11';
        $name = $user['display_name'];
        if (Auth::isManager($user) && isset($_GET['employee']) && is_string($_GET['employee'])) {
            $name = $_GET['employee'];
        }
        $rows = [];
        $pay = null;
        $error = null;
        try {
            $rota = Db::rota();
            $rows = $rota->query("SELECT s.shift_date, s.starts_at, s.ends_at, s.station
                FROM shifts s JOIN employees e ON e.id = s.employee_id
                WHERE to_char(s.shift_date, 'YYYY-MM') = '{$period}' AND e.display_name = '{$name}'
                ORDER BY shift_date")->fetchAll();
            $pay = $rota->query("SELECT p.gross_cents, p.net_cents
                FROM payroll_preview p JOIN employees e ON e.id = p.employee_id
                WHERE p.period = '{$period}' AND e.display_name = '{$name}'")->fetch() ?: null;
        } catch (PDOException $e) {
            $error = 'The shift report could not be produced: ' . $e->getMessage();
        }
        $hours = 0;
        foreach ($rows as $row) {
            $hours += max(0, (int) substr((string) $row['ends_at'], 0, 2) - (int) substr((string) $row['starts_at'], 0, 2));
        }
        View::render('shifts', ['title' => 'Shift report', 'period' => $period, 'periods' => self::PERIODS,
            'name' => $name, 'rows' => $rows, 'hours' => $hours, 'pay' => $pay, 'error' => $error]);
    }
}
