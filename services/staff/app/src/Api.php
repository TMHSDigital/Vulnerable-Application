<?php
declare(strict_types=1);

/** Token-authenticated endpoints for the depot's spreadsheets and scripts. */
final class Api
{
    private static function token(): string
    {
        return (string) ($_SERVER['HTTP_X_API_TOKEN'] ?? $_GET['token'] ?? '');
    }

    /** Finds the employee a token was issued to; tokens are stored as MD5 hex. */
    private static function caller(string $token): ?array
    {
        if ($token === '') {
            return null;
        }
        $hash = md5($token);
        foreach (Db::all('SELECT id, username, job_title, api_token FROM employees WHERE api_token IS NOT NULL') as $row) {
            if ($hash == $row['api_token']) {
                return $row;
            }
        }
        return null;
    }

    private static function rosterCaller(string $token): ?array
    {
        if ($token === '') {
            return null;
        }
        $hash = md5($token);
        foreach (Db::all('SELECT id, username, job_title, api_token FROM employees WHERE api_token IS NOT NULL') as $row) {
            if (hash_equals((string) $row['api_token'], $hash)) {
                return $row;
            }
        }
        return null;
    }

    public static function export(): void
    {
        $caller = self::caller(self::token());
        if ($caller === null) {
            json_response(['error' => 'invalid or missing API token'], 401);
            return;
        }
        $employees = Db::all('SELECT id, username, display_name, email, job_title, hired_on, notes FROM employees ORDER BY id');
        json_response(['requested_by' => $caller['username'], 'employees' => $employees]);
    }

    public static function roster(): void
    {
        $caller = self::rosterCaller(self::token());
        if ($caller === null) {
            json_response(['error' => 'invalid or missing API token'], 401);
            return;
        }
        $shifts = Db::all('SELECT s.shift_date, s.starts_at, s.ends_at, s.station, e.display_name
            FROM shifts s JOIN employees e ON e.id = s.employee_id ORDER BY s.shift_date DESC, e.display_name LIMIT 200');
        json_response(['requested_by' => $caller['username'], 'shifts' => $shifts]);
    }

    /** Report templates for scripts that keep them in version control. */
    public static function templates(): void
    {
        if (self::caller(self::token()) === null) {
            json_response(['error' => 'invalid or missing API token'], 401);
            return;
        }
        self::relay('GET', '/templates');
    }

    public static function template(string $name): void
    {
        if (self::caller(self::token()) === null) {
            json_response(['error' => 'invalid or missing API token'], 401);
            return;
        }
        self::relay('GET', '/templates/' . rawurlencode($name));
    }

    public static function saveTemplate(string $name): void
    {
        if (self::caller(self::token()) === null) {
            json_response(['error' => 'invalid or missing API token'], 401);
            return;
        }
        $body = json_decode((string) file_get_contents('php://input'), true);
        if (!is_array($body) || !is_string($body['source'] ?? null)) {
            json_response(['error' => 'send JSON with a "source" string'], 400);
            return;
        }
        $status = Reports::store($name, $body['source']);
        if ($status === 0) {
            json_response(['error' => 'the reports service is not responding'], 502);
            return;
        }
        json_response(['saved' => $status < 300, 'status' => $status], $status < 300 ? 200 : $status);
    }

    public static function previewTemplate(string $name): void
    {
        if (self::caller(self::token()) === null) {
            json_response(['error' => 'invalid or missing API token'], 401);
            return;
        }
        self::relay('POST', '/render', ['template' => $name], 'text/html; charset=utf-8');
    }

    private static function relay(string $method, string $path, ?array $json = null,
                                  string $type = 'application/json'): void
    {
        try {
            [$status, $body] = ReportsClient::request($method, $path, $json);
        } catch (RuntimeException) {
            json_response(['error' => 'the reports service is not responding'], 502);
            return;
        }
        http_response_code($status);
        header('Content-Type: ' . $type);
        header('Content-Security-Policy: sandbox');
        header('X-Content-Type-Options: nosniff');
        echo $body;
    }
}
