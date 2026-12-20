<?php
declare(strict_types=1);

/** Report templates live in the reports service; the portal lists, previews and edits them. */
final class Reports
{
    private const PREVIEW_SECONDS = 120;
    private const PERIODS = [7, 30, 90];
    /** Pieces every report includes; changing one changes every preview. */
    private const PARTS = ['header', 'footer'];

    private static function unavailable(): void
    {
        http_response_code(502);
        View::render('error', ['title' => 'Reports are unavailable',
            'message' => 'The reports service is not responding right now. Please try again later.']);
    }

    /** @return array{0:int,1:string}|null */
    private static function call(string $method, string $path, ?array $json = null): ?array
    {
        try {
            return ReportsClient::request($method, $path, $json);
        } catch (RuntimeException) {
            return null;
        }
    }

    private static function previewKey(string $name, ?int $days): string
    {
        return 'preview:' . $name . ':' . ($days ?? '');
    }

    public static function index(): void
    {
        require_login();
        $templates = self::call('GET', '/templates');
        $list = $templates !== null && $templates[0] === 200 ? json_decode($templates[1], true) : null;
        if (!is_array($list)) {
            self::unavailable();
            return;
        }
        $shared = self::call('GET', '/saved');
        $sharedList = $shared !== null && $shared[0] === 200 ? json_decode($shared[1], true) : null;
        View::render('reports', ['title' => 'Reports', 'templates' => $list,
            'shared' => is_array($sharedList) ? $sharedList : []]);
    }

    public static function preview(string $name): void
    {
        require_login();
        $days = filter_var($_GET['days'] ?? null, FILTER_VALIDATE_INT);
        $days = in_array($days, self::PERIODS, true) ? $days : null;
        $cache = ReportCache::for(self::previewKey($name, $days));
        $html = $cache->get(self::PREVIEW_SECONDS);
        if ($html === null) {
            $request = ['template' => $name];
            if ($days !== null) {
                $request['params'] = ['days' => $days];
            }
            $response = self::call('POST', '/render', $request);
            if ($response === null) {
                self::unavailable();
                return;
            }
            [$status, $html] = $response;
            if ($status === 404 || $status === 400) {
                not_found();
                return;
            }
            if ($status !== 200) {
                self::unavailable();
                return;
            }
            $cache->put($html);
        }
        View::render('report_preview', ['title' => 'Preview: ' . $name, 'name' => $name, 'html' => $html,
            'days' => $days, 'periods' => self::PERIODS]);
    }

    public static function edit(string $name): void
    {
        require_login();
        $response = self::call('GET', '/templates/' . rawurlencode($name));
        if ($response === null) {
            self::unavailable();
            return;
        }
        $template = $response[0] === 200 ? json_decode($response[1], true) : null;
        if (!is_array($template)) {
            $response[0] === 404 ? not_found() : self::unavailable();
            return;
        }
        View::render('report_edit', ['title' => 'Edit template: ' . $name, 'name' => $name,
            'source' => (string) ($template['source'] ?? '')]);
    }

    public static function save(string $name): void
    {
        require_login();
        $status = self::store($name, (string) ($_POST['source'] ?? ''));
        if ($status === 0) {
            self::unavailable();
            return;
        }
        Session::flash($status < 300 ? 'Template saved.' : "The reports service refused the change ({$status}).",
            $status < 300 ? 'info' : 'error');
        redirect('/reports/' . rawurlencode($name) . '/edit');
    }

    /** Saves a template and drops its cached preview; returns the reports service status (0 if unreachable). */
    public static function store(string $name, string $source): int
    {
        $response = self::call('POST', '/templates', ['name' => $name, 'source' => $source]);
        if ($response === null) {
            return 0;
        }
        if ($response[0] < 300) {
            if (in_array($name, self::PARTS, true)) {
                ReportCache::clear();
            } else {
                foreach ([null, ...self::PERIODS] as $days) {
                    ReportCache::for(self::previewKey($name, $days))->forget();
                }
            }
        }
        return $response[0];
    }

    public static function shared(string $token): void
    {
        require_login();
        $response = self::call('GET', '/share/' . rawurlencode($token));
        if ($response === null) {
            self::unavailable();
            return;
        }
        [$status, $html] = $response;
        if ($status === 400) {
            http_response_code(400);
            View::render('error', ['title' => 'Damaged link',
                'message' => 'This share link is damaged. Ask the sender for a new one.']);
            return;
        }
        if ($status !== 200) {
            not_found();
            return;
        }
        View::render('report_shared', ['title' => 'Shared report', 'html' => $html]);
    }

    public static function customers(): void
    {
        require_login();
        $response = self::call('GET', '/exports/customers.csv');
        if ($response === null || $response[0] !== 200) {
            self::unavailable();
            return;
        }
        header('Content-Type: text/csv; charset=utf-8');
        header('Content-Disposition: attachment; filename="customers.csv"');
        header('Content-Security-Policy: sandbox');
        header('X-Content-Type-Options: nosniff');
        echo $response[1];
    }
}
