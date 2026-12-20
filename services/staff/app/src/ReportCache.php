<?php
declare(strict_types=1);

/** Keeps rendered report previews for a short while; the file is written when the request ends. */
final class ReportCache
{
    private string $body = '';
    private bool $dirty = false;

    public function __construct(private string $file)
    {
    }

    public static function for(string $key): self
    {
        $dir = sys_get_temp_dir() . '/report-cache';
        if (!is_dir($dir)) {
            @mkdir($dir, 0700, true);
        }
        return new self($dir . '/' . sha1($key) . '.html');
    }

    public function get(int $maxAge): ?string
    {
        if (is_file($this->file) && filemtime($this->file) >= time() - $maxAge) {
            $body = file_get_contents($this->file);
            return $body === false ? null : $body;
        }
        return null;
    }

    public function put(string $body): void
    {
        $this->body = $body;
        $this->dirty = true;
    }

    public function __destruct()
    {
        if ($this->dirty) {
            @file_put_contents($this->file, $this->body, LOCK_EX);
        }
    }

    public function forget(): void
    {
        $this->dirty = false;
        if (is_file($this->file)) {
            @unlink($this->file);
        }
    }

    /** Drops every cached preview. */
    public static function clear(): void
    {
        foreach (glob(sys_get_temp_dir() . '/report-cache/*.html') ?: [] as $file) {
            @unlink($file);
        }
    }
}
