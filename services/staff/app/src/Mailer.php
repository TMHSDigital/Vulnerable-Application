<?php
declare(strict_types=1);

/** Plain SMTP to the depot mail relay; failures are logged, never shown. */
final class Mailer
{
    public static function send(string $to, string $subject, string $text): void
    {
        $host = Config::get('mail', 'host', 'mail.northgate.internal');
        $port = (int) Config::get('mail', 'port', '1025');
        $from = Config::get('mail', 'from', 'staff@northgate.test');
        $fp = @stream_socket_client("tcp://{$host}:{$port}", $errno, $error, 3);
        if ($fp === false) {
            error_log("staff portal: mail relay unavailable: {$error}");
            return;
        }
        stream_set_timeout($fp, 3);
        $ok = static function (string $step, string $reply): bool {
            if ($reply === '' || !in_array($reply[0], ['2', '3'], true)) {
                error_log("staff portal: mail relay refused {$step}: " . trim($reply));
                return false;
            }
            return true;
        };
        $say = static function (string $line) use ($fp): string {
            fwrite($fp, $line . "\r\n");
            return (string) fgets($fp, 512);
        };
        $subject = str_replace(["\r", "\n"], ' ', $subject);
        $body = preg_replace('/^\./m', '..', str_replace("\n", "\r\n", $text));
        $steps = [
            'HELO' => 'HELO staff.northgate.test',
            'MAIL FROM' => "MAIL FROM:<{$from}>",
            'RCPT TO' => "RCPT TO:<{$to}>",
            'DATA' => 'DATA',
            'message' => "From: Northgate Staff Portal <{$from}>\r\nTo: <{$to}>\r\nSubject: {$subject}\r\n"
                . "Content-Type: text/plain; charset=UTF-8\r\n\r\n{$body}\r\n.",
        ];
        if ($ok('greeting', (string) fgets($fp, 512))) {
            foreach ($steps as $step => $line) {
                if (!$ok($step, $say($line))) {
                    break;
                }
            }
        }
        $say('QUIT');
        fclose($fp);
    }
}
