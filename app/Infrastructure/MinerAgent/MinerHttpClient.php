<?php

namespace App\Infrastructure\MinerAgent;

use App\Domain\CanonicalJson;
use App\Domain\DestinationAdmission;
use App\Domain\DestinationPurpose;
use Closure;
use RuntimeException;

final class MinerHttpClient
{
    public function __construct(private Closure $log, private ?Closure $transport = null) {}

    /** @param array<string,mixed>|null $body
     * @param  array{string,string}|null  $digest
     * @return array<string,mixed>
     */
    public function request(string $address, int $deadline, string $endpoint, ?array $body = null, ?string $token = null, bool $write = false, int $port = 80, ?array $digest = null): array
    {
        $method = $body === null ? 'GET' : 'POST';
        $started = self::clock();
        $path = str_starts_with($endpoint, '/') ? $endpoint : '/api/v1/'.$endpoint;
        $operation = ['method' => $method, 'endpoint' => $path];
        ($this->log)('request', $operation);
        $status = 0;
        $bytes = 0;
        try {
            $purpose = $write ? DestinationPurpose::MinerMutation : DestinationPurpose::MinerRead;
            $admission = self::admission($address, $path, $purpose, $started, $deadline, $port);
            if ($this->transport !== null) {
                return ($this->transport)($endpoint, $body, $token, $admission, $digest);
            }
            $headers = $token === null ? [] : ['Authorization: Bearer '.$token];
            if ($body !== null) {
                $headers[] = 'Content-Type: application/json';
            }
            ['status' => $status, 'body' => $response] = VnishHttp::exchange(
                $admission, $path, self::clock(...), 1000, $body === null ? null : json_encode((object) $body, JSON_THROW_ON_ERROR), $headers, digest: $digest,
            );
            $bytes = strlen($response);
            if ($status === 0) {
                throw new RuntimeException('miner_unavailable');
            }
            $challenge = $status === 401 && $endpoint === 'auth-check';
            if (! $challenge && ($status === 401 || $status === 403)) {
                throw new RuntimeException('auth_failed');
            }
            if (! $challenge && ($status < 200 || $status >= 300)) {
                throw new RuntimeException('miner_request_rejected');
            }
            if ($write && $response === '') {
                return [];
            }
            try {
                $result = CanonicalJson::decode($response);
            } catch (\JsonException) {
                throw new RuntimeException('miner_response_invalid');
            }
            if (! is_array($result)) {
                throw new RuntimeException('miner_response_invalid');
            }

            return $result;
        } finally {
            ($this->log)('response', $operation + ['http_status' => $status, 'bytes' => $bytes, 'elapsed_ms' => self::clock() - $started]);
        }
    }

    public static function admission(string $address, string $path, DestinationPurpose $purpose, int $now, int $deadline, int $port = 80, string $scheme = 'http'): DestinationAdmission
    {
        return VnishBenchConfig::admit($address, $scheme.'://'.$address.':'.$port.$path, $purpose, $scheme, $port,
            $now, $deadline, 3500, $scheme === 'ws' ? 131072 : 262144);
    }

    public static function clock(): int
    {
        return intdiv(hrtime(true), 1000000);
    }
}
