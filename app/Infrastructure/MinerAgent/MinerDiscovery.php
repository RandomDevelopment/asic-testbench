<?php

namespace App\Infrastructure\MinerAgent;

use App\Domain\DestinationDenied;
use App\Domain\DestinationPolicy;
use App\Domain\DestinationPurpose;
use App\Domain\DiscoveryScope;
use App\Domain\StockFirmwareDetection;
use App\Infrastructure\ApplianceNetwork;
use Closure;
use RuntimeException;

final class MinerDiscovery
{
    public const int MINIMUM_PREFIX = 22;

    public const int MAX_ADDRESSES = 1 << (32 - self::MINIMUM_PREFIX);

    private const array PATHS = ['vnish' => '/api/v1/info', 'stock' => '/cgi-bin/get_system_info.cgi'];

    /** @return list<string> */
    public static function targets(DiscoveryScope $range, ApplianceNetwork $network): array
    {
        if ($range->count > self::MAX_ADDRESSES) {
            throw new RuntimeException('range_too_large');
        }
        $link = $network->connectedSubnet($range);
        if ($link === null) {
            throw new RuntimeException('network_not_connected');
        }
        $excluded = [...array_keys($network->links), ...$network->gateways];
        if ($link->count >= 4) {
            $excluded = [...$excluded, ...array_values($link->bounds())];
        }

        return array_values(array_diff(array_map($range->addressAt(...), range(0, $range->count - 1)), $excluded));
    }

    /** @return list<array<string, string|null>> */
    public function scan(DiscoveryScope $range, Closure $log): array
    {
        $network = ApplianceNetwork::read();
        if ($network === null) {
            throw new RuntimeException('network_status_unavailable');
        }
        $targets = self::targets($range, $network);
        if (ApplianceNetwork::overlapsContainer($range)) {
            throw new RuntimeException('container_subnet_overlap');
        }
        $deadline = self::clock() + 18000;
        $miners = [];
        $admitted = 0;
        $networkFailures = 0;
        foreach (array_chunk($targets, 64) as $addresses) {
            $networks = VnishBenchConfig::networks();
            $denied = VnishBenchConfig::deniedNetworks();
            if ($networks === [] || $denied === []) {
                throw new RuntimeException('admission_unconfigured');
            }
            $policy = new DestinationPolicy([['purpose' => DestinationPurpose::MinerRead, 'host' => null, 'networks' => $networks,
                'scheme' => 'http', 'port' => 80, 'timeout_ms' => 1200, 'max_response_bytes' => 16384]], $denied);
            $miners += $this->probe($addresses, $policy, $deadline, $log, $admitted, $networkFailures);
        }
        if ($admitted === 0) {
            throw new RuntimeException('no_admitted_addresses');
        }
        if ($networkFailures === $admitted * count(self::PATHS)) {
            throw new RuntimeException('network_unreachable');
        }

        return array_values($miners);
    }

    /** @param list<string> $addresses
     * @return array<string, array<string, string|null>>
     */
    private function probe(array $addresses, DestinationPolicy $policy, int $deadline, Closure $log, int &$admitted, int &$networkFailures): array
    {
        $multi = curl_multi_init();
        $requests = [];
        $results = [];
        try {
            foreach ($addresses as $address) {
                $started = self::clock();
                if ($deadline - $started < 900) {
                    throw new RuntimeException('scan_timeout');
                }
                try {
                    $admission = $policy->admit(DestinationPurpose::MinerRead, 'http://'.$address.':80/', [$address], $started, $deadline);
                } catch (DestinationDenied) {
                    continue;
                }
                $admitted++;
                foreach (self::PATHS as $firmware => $path) {
                    [$handle, $finish] = VnishHttp::prepare($admission, $path, self::clock(...), 500, sampleMs: 750);
                    if (curl_multi_add_handle($multi, $handle) !== CURLM_OK) {
                        throw new RuntimeException('probe_failed');
                    }
                    $requests[spl_object_id($handle)] = [$address, $firmware, $finish, $started];
                    $log('request', ['address' => $address, 'endpoint' => $path, 'method' => 'GET']);
                }
            }
            do {
                if (self::clock() >= $deadline) {
                    throw new RuntimeException('scan_timeout');
                }
                if (curl_multi_exec($multi, $running) !== CURLM_OK) {
                    throw new RuntimeException('probe_failed');
                }
                while ($message = curl_multi_info_read($multi)) {
                    $handle = $message['handle'];
                    [$address, $firmware, $finish, $started] = $requests[spl_object_id($handle)];
                    try {
                        ['status' => $status, 'body' => $body] = $finish($message['result']);
                    } catch (DestinationDenied) {
                        $status = 0;
                        $body = '';
                    }
                    $errno = curl_getinfo($handle, CURLINFO_OS_ERRNO);
                    // Linux ENETDOWN, ENETUNREACH and ENETRESET. Per-host failures are not subnet failures.
                    if ($message['result'] === CURLE_COULDNT_CONNECT && in_array($errno, [100, 101, 102], true)) {
                        $networkFailures++;
                    }
                    $log('response', ['address' => $address, 'endpoint' => self::PATHS[$firmware], 'http_status' => $status, 'bytes' => strlen($body),
                        'transport_code' => $message['result'], 'os_error' => $errno, 'elapsed_ms' => self::clock() - $started]);
                    if ($status === 200 && ($miner = self::parse($address, $firmware, $body)) !== null) {
                        $results[$address][$firmware] = $miner;
                    }
                    curl_multi_remove_handle($multi, $handle);
                    unset($requests[spl_object_id($handle)]);
                }
                if ($running && curl_multi_select($multi, 0.1) === -1) {
                    throw new RuntimeException('probe_failed');
                }
            } while ($running);
        } finally {
            unset($multi);
        }

        return array_map(static fn (array $replies): array => $replies['vnish'] ?? $replies['stock'], $results);
    }

    /** @return array<string, string|null>|null */
    public static function parse(string $address, string $firmware, string $body): ?array
    {
        $data = json_decode($body, true, 12);
        if (! is_array($data)) {
            return null;
        }
        if ($firmware === 'vnish') {
            $network = $data['system']['network_status'] ?? [];
            $model = self::text($data['miner'] ?? null) ?? self::text($data['model'] ?? null);
            $version = self::text($data['fw_version'] ?? null);
            if (strtolower(self::text($data['fw_name'] ?? null) ?? '') !== 'vnish' || $model === null
                || $version === null || ! preg_match('/^\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.-]+)?$/D', $version)
                || (isset($network['ip']) && $network['ip'] !== $address)) {
                return null;
            }
            $firmware = strcasecmp(self::text($data['build_name'] ?? null) ?? '', 'MegaMiner') === 0 ? 'MegaMiner VNish' : 'VNish';
            $mac = self::mac($network['mac'] ?? null);
            $hostname = self::text($network['hostname'] ?? null);
        } elseif ($firmware === 'stock') {
            $model = self::text($data['minertype'] ?? null);
            $version = self::text($data['system_filesystem_version'] ?? null);
            $mac = self::mac($data['macaddr'] ?? null);
            $identity = StockFirmwareDetection::classify($body, 'bitmain-system-info');
            // Stock system-info replies can omit the manufacturer and firmware name.
            $productOnly = $identity['confidence'] === 'unknown' && $identity['warnings'] === []
                && $identity['fields']['make']['value'] === null && in_array('bitmain_product_version', $identity['signatures'], true);
            if ($model === null || ! preg_match('/^Antminer [A-Z0-9]/i', $model) || $mac === null
                || (isset($data['firmware']) && ! in_array(strtolower(self::text($data['firmware']) ?? ''), ['stock', 'bitmain', 'bitmain stock'], true))
                || $version === null || ($identity['family'] !== 'stock' && ! $productOnly)) {
                return null;
            }
            $firmware = 'Stock';
            $hostname = self::text($data['hostname'] ?? null);
        } else {
            return null;
        }

        return compact('address', 'mac', 'model', 'firmware', 'version', 'hostname');
    }

    private static function text(mixed $value): ?string
    {
        return is_string($value) && preg_match('/^[A-Za-z0-9][A-Za-z0-9 ._+\/:()\-]{0,79}$/D', $value) ? $value : null;
    }

    private static function mac(mixed $value): ?string
    {
        if (! is_string($value) || ! preg_match('/^(?:[a-f0-9]{2}:){5}[a-f0-9]{2}$/iD', $value)
            || $value === '00:00:00:00:00:00' || (hexdec(substr($value, 0, 2)) & 1) !== 0) {
            return null;
        }

        return strtoupper($value);
    }

    private static function clock(): int
    {
        return intdiv(hrtime(true), 1000000);
    }
}
