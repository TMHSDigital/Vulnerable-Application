<?php
declare(strict_types=1);

final class Router
{
    private array $routes = [];

    public function get(string $pattern, callable $handler): void
    {
        $this->map(['GET'], $pattern, $handler);
    }

    public function post(string $pattern, callable $handler): void
    {
        $this->map(['POST'], $pattern, $handler);
    }

    public function map(array $methods, string $pattern, callable $handler): void
    {
        $regex = '#^' . preg_replace(['#\{id\}#', '#\{(\w+)\}#'], ['(?P<id>[0-9]+)', '(?P<$1>[A-Za-z0-9_-]+)'], $pattern) . '$#';
        $this->routes[] = [$methods, $regex, $handler];
    }

    public function dispatch(string $method, string $uri): void
    {
        $path = rawurldecode(parse_url($uri, PHP_URL_PATH) ?: '/');
        if ($path !== '/') {
            $path = rtrim($path, '/');
        }
        if ($method === 'POST' && !hash_equals(Session::token(), (string) ($_POST['_token'] ?? ''))) {
            http_response_code(403);
            View::render('error', ['title' => 'Form expired', 'message' => 'Please go back, reload the page and try again.']);
            return;
        }
        $allowed = false;
        foreach ($this->routes as [$methods, $regex, $handler]) {
            if (!preg_match($regex, $path, $m)) {
                continue;
            }
            if (!in_array($method, $methods, true)) {
                $allowed = true;
                continue;
            }
            $args = array_filter($m, 'is_string', ARRAY_FILTER_USE_KEY);
            if (isset($args['id'])) {
                $args['id'] = (int) $args['id'];
            }
            $handler(...$args);
            return;
        }
        if ($allowed) {
            http_response_code(405);
            View::render('error', ['title' => 'Not allowed', 'message' => 'That action is not available here.']);
            return;
        }
        not_found();
    }
}
