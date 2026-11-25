<?php

namespace App\Infrastructure\MinerAgent;

use App\Domain\CanonicalJson;
use App\Domain\DestinationPolicy;
use App\Domain\DestinationPurpose;

final class FirmwareIdentity
{
    public const PARSER = 'firmware-identity-read-1.0';

    /** @return array<string, array{observed_at: string, elapsed_ms: int, evidence: array<string, mixed>}> */
    public function read(string $address): array
    {
        S21Observation::admission($address, (int) floor(microtime(true) * 1000));
        $reads = [];
        foreach ([
            'vnish-info' => [80, '/api/v1/info', ['fw_name', 'fw_version', 'build_name', 'model', 'platform', 'distributor', 'firmware', 'firmware_family']],
            'bitmain-system-info' => [80, '/cgi-bin/get_system_info.cgi', ['fw_name', 'system_filesystem_version', 'minertype', 'platform', 'manufacturer', 'build_name', 'firmware', 'firmware_family']],
            'braiins' => [80, '/api/v1/version/', ['fw_name', 'firmware', 'firmware_version', 'firmware_family', 'build_name', 'distributor', 'model', 'control_board']],
            'luxos' => [8080, '/api', ['fw_name', 'firmware', 'firmware_version', 'firmware_family', 'build_name', 'distributor', 'model', 'control_board']],
        ] as $format => [$port, $path, $fields]) {
            $started = hrtime(true);
            $response = $this->fetch($address, $port, $path);
            $evidence = array_intersect_key($response, array_flip($fields));
            foreach ($evidence as &$value) {
                if ($value !== null && (! is_string($value) || strlen($value) > 120)) {
                    $value = false;
                }
            }
            unset($value);
            $reads[$format] = [
                'observed_at' => gmdate(DATE_ATOM),
                'elapsed_ms' => (int) ((hrtime(true) - $started) / 1000000),
                'evidence' => $evidence,
            ];
        }

        return $reads;
    }

    /** @return array<string, mixed> */
    private function fetch(string $address, int $port, string $path): array
    {
        $uri = "http://$address:$port$path";
        $now = (int) floor(microtime(true) * 1000);
        $admission = (new DestinationPolicy([[
            'purpose' => DestinationPurpose::MinerRead, 'host' => $address, 'networks' => [$address.'/32'],
            'scheme' => 'http', 'port' => $port, 'timeout_ms' => 1500, 'max_response_bytes' => 16384,
        ]]))->admit(DestinationPurpose::MinerRead, $uri, [$address], $now, $now + 1500);
        $body = '';
        $request = curl_init($uri);
        curl_setopt_array($request, [
            CURLOPT_PROXY => '',
            CURLOPT_FOLLOWLOCATION => false,
            CURLOPT_CONNECTTIMEOUT_MS => 750,
            CURLOPT_TIMEOUT_MS => 1500,
            CURLOPT_WRITEFUNCTION => static function (\CurlHandle $handle, string $chunk) use (&$body, $admission): int {
                if (strlen($body) + strlen($chunk) > $admission->maxResponseBytes) {
                    return 0;
                }
                $body .= $chunk;

                return strlen($chunk);
            },
        ]);
        if ($path === '/api') {
            curl_setopt($request, CURLOPT_HTTPHEADER, ['Content-Type: application/json']);
            curl_setopt($request, CURLOPT_POSTFIELDS, '{"command":"version"}');
        }
        if (curl_exec($request) === false) {
            return [];
        }
        $status = curl_getinfo($request, CURLINFO_RESPONSE_CODE);
        if ($status !== 200) {
            return [];
        }
        $now = (int) floor(microtime(true) * 1000);
        $admission->assertPeer(curl_getinfo($request, CURLINFO_PRIMARY_IP), curl_getinfo($request, CURLINFO_PRIMARY_PORT), $now);
        $admission->assertResponse($status, strlen($body), $now);
        try {
            $result = CanonicalJson::decode($body);
        } catch (\JsonException) {
            return [];
        }

        return is_array($result) ? $result : [];
    }
}
