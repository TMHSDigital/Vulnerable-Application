<?php
declare(strict_types=1);

require __DIR__ . '/../src/bootstrap.php';

// Machine endpoints are never meant to be viewed as pages.
if (str_starts_with(rawurldecode(parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH) ?: '/'), '/api/')) {
    header('Content-Security-Policy: sandbox');
    header('X-Content-Type-Options: nosniff');
}

$router = require __DIR__ . '/../src/routes.php';
$router->dispatch($_SERVER['REQUEST_METHOD'] ?? 'GET', $_SERVER['REQUEST_URI'] ?? '/');
