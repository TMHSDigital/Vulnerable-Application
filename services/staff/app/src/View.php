<?php
declare(strict_types=1);

final class View
{
    public const FOOTER = 'Training environment by TMHSDigital/Vulnerable-Application. Intentionally vulnerable. Never expose to a network.';

    public static function render(string $template, array $vars = []): void
    {
        if (!array_key_exists('user', $vars)) {
            $vars['user'] = Auth::user();
        }
        $vars['flash'] = Session::takeFlash();
        extract($vars, EXTR_SKIP);
        ob_start();
        require APP_ROOT . '/templates/' . $template . '.php';
        $content = ob_get_clean();
        require APP_ROOT . '/templates/layout.php';
    }
}
