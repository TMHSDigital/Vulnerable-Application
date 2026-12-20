<?php
declare(strict_types=1);

/** Talks to the internal reports service. */
final class ReportsClient
{
    public static function base(): string
    {
        return rtrim(Config::env('REPORTS_URL', Config::get('reports', 'url', 'http://reports.northgate.internal:5000')), '/');
    }

    /** @return array{0:int,1:string} status and body; throws RuntimeException when the service cannot be reached */
    public static function request(string $method, string $path, ?array $json = null): array
    {
        $headers = ['Accept: application/json, text/html'];
        $content = '';
        if ($json !== null) {
            $content = json_encode($json, JSON_THROW_ON_ERROR);
            $headers[] = 'Content-Type: application/json';
        }
        $context = stream_context_create(['http' => [
            'method' => $method, 'header' => implode("\r\n", $headers), 'content' => $content,
            'timeout' => 4, 'ignore_errors' => true, 'follow_location' => 0,
        ]]);
        $body = @file_get_contents(self::base() . $path, false, $context);
        $status = 0;
        foreach ($http_response_header ?? [] as $line) {
            if (preg_match('#^HTTP/\S+\s+(\d{3})#', $line, $m)) {
                $status = (int) $m[1];
            }
        }
        if ($body === false || $status === 0) {
            throw new RuntimeException('reports service unavailable');
        }
        return [$status, $body];
    }
}
