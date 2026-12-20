<?php
declare(strict_types=1);

/** Connections to the Northgate database, one per account the portal uses. */
final class Db
{
    private static array $connections = [];

    /** Day-to-day portal work. */
    public static function staff(): PDO
    {
        return self::connect('staff', Config::env('DB_USER'), Config::env('DB_PASSWORD'));
    }

    /** Shift and pay reports. */
    public static function rota(): PDO
    {
        return self::connect('rota', Config::env('DB_ROTA_USER'), Config::env('DB_ROTA_PASSWORD'));
    }

    /** Card-on-file summaries shown with refunds. */
    public static function cards(): PDO
    {
        return self::connect('cards', Config::env('DB_OWNER_USER'), Config::env('DB_OWNER_PASSWORD'));
    }

    private static function connect(string $name, string $user, string $password): PDO
    {
        if (!isset(self::$connections[$name])) {
            $dsn = sprintf('pgsql:host=%s;port=%s;dbname=%s;connect_timeout=5',
                Config::env('DB_HOST', 'ns-db'), Config::env('DB_PORT', '5432'), Config::env('DB_NAME', 'northgate'));
            self::$connections[$name] = new PDO($dsn, $user, $password, [
                PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
                PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
            ]);
        }
        return self::$connections[$name];
    }

    public static function one(string $sql, array $params = []): ?array
    {
        $stmt = self::staff()->prepare($sql);
        $stmt->execute($params);
        $row = $stmt->fetch();
        return $row === false ? null : $row;
    }

    public static function all(string $sql, array $params = []): array
    {
        $stmt = self::staff()->prepare($sql);
        $stmt->execute($params);
        return $stmt->fetchAll();
    }

    public static function run(string $sql, array $params = []): int
    {
        $stmt = self::staff()->prepare($sql);
        $stmt->execute($params);
        return $stmt->rowCount();
    }
}
