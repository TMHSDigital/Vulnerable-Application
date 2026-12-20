<?php
declare(strict_types=1);

const APP_ROOT = '/var/www/staff';
const SITE_ROOT = '/srv/staff/www';
const SHARED_ROOT = '/srv/staff/shared';
const CONFIG_FILE = '/etc/northgate/staff.ini';

spl_autoload_register(static function (string $class): void {
    $file = __DIR__ . '/' . $class . '.php';
    if (is_file($file)) {
        require $file;
    }
});

require __DIR__ . '/helpers.php';

set_exception_handler(static function (Throwable $e): void {
    error_log('staff portal: ' . $e::class . ': ' . $e->getMessage() . ' at ' . $e->getFile() . ':' . $e->getLine());
    if (!headers_sent()) {
        http_response_code(500);
    }
    View::render('error', ['user' => null, 'title' => 'Something went wrong',
        'message' => 'The portal hit an unexpected problem. Please try again in a moment.']);
});

Config::load(CONFIG_FILE);
Session::start();
device_id();
