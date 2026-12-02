<?php

namespace App\Application;

use App\Infrastructure\DhcpNetwork;
use Illuminate\Http\Request;

class ApplianceAddress
{
    private const int MAX_BYTES = 8192;

    public static function isUsableIpv4(string $host): bool
    {
        return DhcpNetwork::isUsableIpv4($host);
    }

    /**
     * Normalize an HTTP/HTTPS IPv4 root URL, stripping default ports and rejecting credentials or paths.
     */
    public static function normalizeUrl(string $raw): ?string
    {
        if (preg_match('/^(https?):\/\/([0-9.]+)(?::([0-9]{1,5}))?\/?$/i', trim($raw), $matches) !== 1) {
            return null;
        }

        $scheme = strtolower($matches[1]);
        $host = $matches[2];
        if (! self::isUsableIpv4($host)) {
            return null;
        }

        $portSuffix = '';
        if (isset($matches[3])) {
            if (ltrim($matches[3], '0') !== $matches[3]) {
                return null;
            }
            $port = (int) $matches[3];
            if ($port < 1 || $port > 65535) {
                return null;
            }
            $defaultPort = $scheme === 'https' ? 443 : 80;
            if ($port !== $defaultPort) {
                $portSuffix = ':'.$port;
            }
        }

        return $scheme.'://'.$host.$portSuffix.'/';
    }

    /**
     * Resolve the current reachable web URL from host address state, DHCP leases, or the active request.
     *
     * @return array{url: ?string, display: string, urls: list<string>}
     */
    public function resolve(?Request $request = null): array
    {
        $path = (string) config('appliance.address_file', '');
        if ($path !== '' && @lstat($path) !== false) {
            $urls = $this->readPublishedUrls($path);
            $selected = $this->selectUrl($urls, $request);

            return [
                'url' => $selected,
                'display' => $selected ?? 'No usable IPv4 address available.',
                'urls' => $urls,
            ];
        }

        $leased = app(DhcpNetwork::class)->addresses((string) config('discovery.dhcp_lease_directory'));
        if ($leased !== []) {
            $port = $this->configuredPort();
            $urls = array_values(array_filter(array_map(
                fn (string $ip): ?string => self::normalizeUrl('http://'.$ip.($port === 80 ? '' : ':'.$port).'/'),
                $leased,
            )));
            $selected = $this->selectUrl($urls, $request);

            return [
                'url' => $selected,
                'display' => $selected ?? 'No usable IPv4 address available.',
                'urls' => $urls,
            ];
        }

        $requestHostUrl = $request !== null ? self::normalizeUrl($request->getSchemeAndHttpHost()) : null;
        if ($requestHostUrl !== null) {
            return [
                'url' => $requestHostUrl,
                'display' => $requestHostUrl,
                'urls' => [$requestHostUrl],
            ];
        }

        $fallback = $request?->getSchemeAndHttpHost();

        return [
            'url' => null,
            'display' => is_string($fallback) && $fallback !== '' ? $fallback : 'No usable IPv4 address available.',
            'urls' => [],
        ];
    }

    /** @return list<string> */
    private function readPublishedUrls(string $path): array
    {
        $meta = @lstat($path);
        if ($meta === false || ($meta['mode'] & 0170000) !== 0100000 || $meta['size'] > self::MAX_BYTES) {
            return [];
        }
        $stream = @fopen($path, 'rb');
        if ($stream === false) {
            return [];
        }
        try {
            if (! flock($stream, LOCK_SH)) {
                return [];
            }
            $handleMeta = fstat($stream);
            if ($handleMeta === false || $handleMeta['dev'] !== $meta['dev'] || $handleMeta['ino'] !== $meta['ino']
                || ($handleMeta['mode'] & 0170000) !== 0100000) {
                return [];
            }
            $raw = stream_get_contents($stream, self::MAX_BYTES + 1);
            if (! is_string($raw) || strlen($raw) > self::MAX_BYTES) {
                return [];
            }
            $decoded = json_decode($raw, true);
            if (! is_array($decoded) || ! is_array($decoded['urls'] ?? null)) {
                return [];
            }

            $urls = [];
            foreach ($decoded['urls'] as $entry) {
                if (! is_string($entry)) {
                    continue;
                }
                $normalized = self::normalizeUrl($entry);
                if ($normalized !== null && ! in_array($normalized, $urls, true)) {
                    $urls[] = $normalized;
                }
            }

            return $urls;
        } finally {
            fclose($stream);
        }
    }

    /** @param list<string> $urls */
    private function selectUrl(array $urls, ?Request $request): ?string
    {
        if ($urls === []) {
            return null;
        }

        if ($request !== null) {
            $requestUrl = self::normalizeUrl($request->getSchemeAndHttpHost());
            if ($requestUrl !== null) {
                if (in_array($requestUrl, $urls, true)) {
                    return $requestUrl;
                }
                if ($request->isSecure()) {
                    $parts = parse_url($requestUrl);
                    $host = is_array($parts) ? ($parts['host'] ?? null) : null;
                    $port = is_array($parts) ? ($parts['port'] ?? null) : null;
                    if (is_string($host)) {
                        $httpCandidate = 'http://'.$host.(is_int($port) ? ':'.$port : '').'/';
                        if (in_array($httpCandidate, $urls, true) || in_array('http://'.$host.'/', $urls, true)) {
                            return $requestUrl;
                        }
                    }
                }
            }
        }

        return $urls[0];
    }

    private function configuredPort(): int
    {
        $port = (int) config('appliance.http_port', 80);

        return ($port >= 1 && $port <= 65535) ? $port : 80;
    }
}
