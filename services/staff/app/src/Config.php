<?php
declare(strict_types=1);

final class Config
{
    private static array $values = [];

    public static function load(string $file): void
    {
        $parsed = is_readable($file) ? parse_ini_file($file, true, INI_SCANNER_RAW) : false;
        self::$values = is_array($parsed) ? $parsed : [];
    }

    public static function get(string $section, string $key, string $default = ''): string
    {
        return (string) (self::$values[$section][$key] ?? $default);
    }

    public static function env(string $name, string $default = ''): string
    {
        $value = getenv($name);
        return $value === false || $value === '' ? $default : $value;
    }
}
