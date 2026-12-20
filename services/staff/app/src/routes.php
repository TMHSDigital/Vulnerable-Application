<?php
declare(strict_types=1);

$router = new Router();

$router->get('/', static fn () => redirect(Auth::user() ? '/dashboard' : '/login', 302));
$router->get('/healthz', static function (): void {
    header('Content-Type: text/plain');
    echo "ok\n";
});

$router->get('/login', [Pages::class, 'loginForm']);
$router->post('/login', [Pages::class, 'login']);
$router->map(['GET', 'POST'], '/logout', [Pages::class, 'logout']);
$router->get('/dashboard', [Pages::class, 'dashboard']);
$router->get('/inventory', [Pages::class, 'inventory']);
$router->get('/directory', [Pages::class, 'directory']);
$router->get('/profile', [Pages::class, 'profile']);
$router->post('/profile', [Pages::class, 'updateProfile']);
$router->post('/profile/photo', [Pages::class, 'uploadPhoto']);
$router->get('/help', [Pages::class, 'help']);
$router->get('/contact', [Pages::class, 'contactForm']);
$router->post('/contact', [Pages::class, 'contact']);

$router->get('/orders', [Orders::class, 'index']);
$router->get('/orders/{id}', [Orders::class, 'show']);
$router->post('/orders/{id}/refunds', [Refunds::class, 'create']);
$router->get('/refunds', [Refunds::class, 'index']);
// Decisions can also be made straight from the notification email.
$router->map(['GET', 'POST'], '/refunds/{id}/approve', [Refunds::class, 'approve']);
$router->map(['GET', 'POST'], '/refunds/{id}/reject', [Refunds::class, 'reject']);

$router->get('/reviews', [Desk::class, 'reviews']);
$router->post('/reviews/{id}', [Desk::class, 'moderate']);
$router->get('/messages', [Desk::class, 'messages']);
$router->post('/messages/{id}/handled', [Desk::class, 'handled']);

$router->get('/shifts', [Shifts::class, 'report']);
$router->get('/documents', [Documents::class, 'index']);
$router->post('/documents', [Documents::class, 'upload']);

$router->get('/reports', [Reports::class, 'index']);
$router->get('/reports/customers.csv', [Reports::class, 'customers']);
$router->get('/reports/shared/{token}', [Reports::class, 'shared']);
$router->get('/reports/{name}', [Reports::class, 'preview']);
$router->get('/reports/{name}/edit', [Reports::class, 'edit']);
$router->post('/reports/{name}/edit', [Reports::class, 'save']);

$router->get('/api/v1/export', [Api::class, 'export']);
$router->get('/api/v1/roster', [Api::class, 'roster']);
$router->get('/api/v1/templates', [Api::class, 'templates']);
$router->get('/api/v1/templates/{name}', [Api::class, 'template']);
$router->map(['PUT'], '/api/v1/templates/{name}', [Api::class, 'saveTemplate']);
$router->get('/api/v1/templates/{name}/preview', [Api::class, 'previewTemplate']);

return $router;
