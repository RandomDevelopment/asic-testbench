<?php

namespace App\Infrastructure\MinerAgent;

use App\Domain\CanonicalJson;
use App\Domain\DestinationPurpose;
use Closure;
use RuntimeException;

final class VnishBench
{
    private const WRITES = ['pools', 'sensors', 'restart', 'reboot', 'resume', 'pause'];

    private MinerHttpClient $http;

    public function __construct(private Closure $log, private ?Closure $transport = null)
    {
        $this->http = new MinerHttpClient($log, $transport);
    }

    /** @param array<string,mixed> $command
     * @return array<string,mixed>
     */
    public function execute(array $command, string $password): array
    {
        $address = $command['address'] ?? null;
        $operation = $command['operation'] ?? null;
        $deadline = $command['deadline_ms'] ?? null;
        $wallClock = (int) floor(microtime(true) * 1000);
        if (! is_string($address) || filter_var($address, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) === false ||
            ! is_int($deadline) || $deadline <= $wallClock || $deadline > $wallClock + 30000 ||
            ! in_array($operation, ['identify', 'sample', 'prepared', ...self::WRITES], true)) {
            throw new RuntimeException('invalid_command');
        }
        $deadline = MinerHttpClient::clock() + ($deadline - $wallClock);
        $identification = new MinerIdentification($this->http);
        if ($operation === 'identify') {
            return ['identity' => $identification->identify($address, $deadline, $password)];
        }

        $expected = $command['identity'] ?? null;
        if (! is_array($expected) || ($expected['address'] ?? null) !== $address) {
            throw new RuntimeException('identity_changed');
        }
        if ($operation !== 'sample' && (! is_int($command['mac_fence'] ?? null) || $command['mac_fence'] < 1 || ! is_int($command['slot_fence'] ?? null) ||
            $command['slot_fence'] < 1 || ! is_string($command['slot'] ?? null) || ! preg_match('/^[0-7][0-9A-HJKMNP-TV-Z]{25}$/D', $command['slot']) ||
            ! is_int($command['actor'] ?? null) || $command['actor'] < 1)) {
            throw new RuntimeException('invalid_fences');
        }
        $token = null;
        $unlock = function () use (&$token, $identification, $address, $deadline, $password): string {
            return $token ??= $identification->unlock($address, $deadline, $password);
        };
        $protected = [];
        $read = function (string $endpoint, ?string $bearer = null) use ($address, $deadline, $expected, &$protected, $unlock): array {
            $bearer ??= isset($protected[$endpoint]) ? $unlock() : null;
            try {
                return $this->http->request($address, $deadline, $endpoint, token: $bearer);
            } catch (RuntimeException $failure) {
                if ($bearer !== null || $failure->getMessage() !== 'auth_failed') {
                    throw $failure;
                }
                if ($endpoint === 'info') {
                    if (! MinerIdentification::isVnishChallenge($this->http->request($address, $deadline, 'auth-check'))) {
                        throw $failure;
                    }
                    $model = $this->http->request($address, $deadline, 'model');
                    if (! VnishReadback::matchesPublicModel($model, $expected)) {
                        throw new RuntimeException('identity_unverified');
                    }
                }

                $protected[$endpoint] = true;

                return $this->http->request($address, $deadline, $endpoint, token: $unlock());
            }
        };
        $info = $read('info');
        if (! MinerIdentification::benchVnish($info) || ! VnishReadback::matchesInfo($address, $info, $expected)) {
            throw new RuntimeException('identity_changed');
        }
        $identity = VnishReadback::identity($address, $info, $read('model'));
        if (CanonicalJson::encode($expected) !== CanonicalJson::encode($identity)) {
            throw new RuntimeException('identity_changed');
        }

        $pools = $this->pools($command['pools'] ?? [], $identity['mac'], $operation === 'pools' || $operation === 'prepared');
        $summary = function (bool $chips = false, ?string $token = null) use ($read, $info, $identity, $pools, $address, $deadline): array {
            $data = $read('summary', $token);
            $status = $read('status');
            if ($chips) {
                try {
                    $data['board_details'] = $read('boards');
                } catch (RuntimeException|\JsonException) {
                    // Some supported miners do not expose per-chip counts.
                }
            }

            $sample = VnishReadback::sample($data, $status, $info, $identity, $pools);
            if (($data['miner'] ?? null) === null && $sample['reported_state'] === 'stopped' && $this->transport === null) {
                try {
                    $fallback = (new S21Observation)->readHashrate($address, min($deadline, MinerHttpClient::clock() + 3000),
                        fn ($action, $fields) => ($this->log)($action === 'error' ? 'response' : $action,
                            ['method' => 'TCP', 'endpoint' => 'cgminer:4028/summary'] + array_intersect_key($fields, array_flip(['bytes', 'elapsed_ms', 'error_type', 'error_code']))));
                    $sample['hashrate_ths'] = $fallback;
                    $sample['summary_state'] = $fallback === 0.0 ? 'stopped' : null;
                } catch (\Throwable) {
                    // Missing zero-hash evidence must leave stop verification unresolved.
                }
            }

            return $sample;
        };
        $requireSame = function () use ($read, $address, $identity): void {
            if (CanonicalJson::encode(VnishReadback::identity($address, $read('info'), $read('model'))) !== CanonicalJson::encode($identity)) {
                throw new RuntimeException('identity_changed');
            }
        };
        if ($operation === 'sample') {
            // VNish 1.3.6 masks pool usernames as ***** on unauthenticated /api/v1/summary.
            $sample = $summary($pools !== [], $pools !== [] ? $unlock() : null);
            if ($sample['reported_state'] === 'failure' && $sample['faults'] === [] && is_int($command['resume_at'] ?? null) && $this->transport === null) {
                $sample['faults'] = $this->minerLogFaults($address, $deadline, $command['resume_at']);
            }
            $requireSame();

            return ['sample' => $sample];
        }
        $token = $unlock();
        $settings = fn () => $this->http->request($address, $deadline, 'settings', token: $token);
        $write = function (string $endpoint, array $body = []) use ($address, $deadline, $token, $requireSame): array {
            $requireSame();

            return $this->http->request($address, $deadline, $endpoint, $body, $token, true);
        };
        $verifyPools = function (array $saved) use ($pools): void {
            if (! array_is_list($saved) || count($saved) !== 3) {
                throw new RuntimeException('pool_readback_mismatch');
            }
            foreach ($pools as $i => $pool) {
                if (VnishReadback::poolUrl($saved[$i]['url'] ?? null) !== VnishReadback::poolUrl($pool['url']) ||
                    ($saved[$i]['user'] ?? null) !== $pool['user']) {
                    throw new RuntimeException('pool_readback_mismatch');
                }
            }
        };

        if ($operation === 'pools') {
            if (count($pools) !== 3) {
                throw new RuntimeException('incomplete_pool_configuration');
            }
            $ordered = array_map(fn (int $i, array $pool) => $pool + ['order' => $i, 'id' => $i], array_keys($pools), $pools);
            $result = $write('settings', ['miner' => ['pools' => $ordered]]);
            $verifyPools($settings()['miner']['pools'] ?? []);
            $requireSame();

            return ['apply' => $this->apply($result)];
        }
        if ($operation === 'sensors' || $operation === 'prepared') {
            $saved = $settings();
            if ($operation === 'prepared') {
                $verifyPools($saved['miner']['pools'] ?? []);
            }
            if (! in_array($identity['version'], ['1.3.3', '1.3.6'], true)) {
                $requireSame();

                return ['apply' => null, 'misc_digest' => null];
            }
            $misc = $saved['miner']['misc'] ?? [];
            if (! is_array($misc) || ! is_bool($misc['ignore_broken_sensors'] ?? null)) {
                throw new RuntimeException('sensor_setting_unavailable');
            }
            $old = $misc['ignore_broken_sensors'];
            $misc['ignore_broken_sensors'] = true;
            $digest = hash('sha256', CanonicalJson::encode($misc));
            if ($operation === 'prepared') {
                if (! $old || $digest !== ($command['misc_digest'] ?? null)) {
                    throw new RuntimeException('sensor_readback_mismatch');
                }
                $requireSame();

                return ['apply' => null, 'misc_digest' => $digest];
            }
            if ($old) {
                $requireSame();

                return ['apply' => null, 'misc_digest' => $digest];
            }
            $result = $write('settings', ['miner' => ['misc' => $misc]]);
            $requireSame();

            return ['apply' => $this->apply($result), 'misc_digest' => $digest];
        }
        if ($operation === 'resume' || $operation === 'pause') {
            if ($operation === 'resume') {
                $before = $summary(false, $token);
                if ($before['reported_state'] === 'mining' && $before['summary_state'] === 'mining') {
                    $requireSame();

                    return ['already' => true, 'sample' => $before];
                }
            }
            // A telemetry failure is a reason to stop, so it cannot gate a verified target's stop command.
            $write($operation === 'resume' ? 'mining/start' : 'mining/stop');
            $after = $summary(false, $token);
            $requireSame();

            return ['already' => false, 'sample' => $after];
        }
        $write($operation === 'reboot' ? 'system/reboot' : 'mining/restart');

        return ['acknowledged' => true];
    }

    /** @param array<string,mixed> $sample */
    public static function stopped(array $sample): bool
    {
        return $sample['reported_state'] === 'stopped' && $sample['summary_state'] === 'stopped' &&
            $sample['hashrate_ths'] !== null && (float) $sample['hashrate_ths'] === 0.0 &&
            ($sample['power_w'] === null || (float) $sample['power_w'] === 0.0) &&
            array_all($sample['boards'], fn (array $board) => ! $board['active'] && ($board['hashrate_ths'] === null || (float) $board['hashrate_ths'] === 0.0));
    }

    /** @return list<array{url:string,user:string,pass:string}> */
    private function pools(mixed $configuration, string $mac, bool $withSecrets): array
    {
        if (! is_array($configuration) || ! array_is_list($configuration) || ! in_array(count($configuration), [0, 3], true)) {
            throw new RuntimeException('invalid_pool_configuration');
        }
        $pools = [];
        $suffix = str_replace(':', '', $mac);
        foreach ($configuration as $pool) {
            $url = VnishReadback::poolUrl($pool['url'] ?? null);
            $user = $pool['user'] ?? null;
            $ref = $pool['secret_reference'] ?? null;
            if ($url === null || ! is_string($user) || ! preg_match('/^[A-Za-z0-9._-]{12,128}$/D', $user) || ! str_ends_with($user, $suffix) ||
                ($ref !== null && (! is_string($ref) || ! preg_match('/^pool:[A-Za-z0-9._-]{1,100}$/D', $ref)))) {
                throw new RuntimeException('invalid_pool_configuration');
            }
            $secrets = $withSecrets && $ref !== null ? VnishBenchConfig::poolSecrets() : [];
            $secret = $ref === null || ! $withSecrets ? 'x' : ($secrets[$ref] ?? null);
            if (! is_string($secret) || $secret === '' || strlen($secret) > 255) {
                throw new RuntimeException('pool_credential_unavailable');
            }
            $pools[] = ['url' => str_starts_with($url, 'stratum+tcp://') ? substr($url, 14) : $url, 'user' => $user, 'pass' => $secret];
        }

        return $pools;
    }

    /** @param array<string,mixed> $response */
    private function apply(array $response): ?string
    {
        if (! is_bool($response['restart_required'] ?? null) || ! is_bool($response['reboot_required'] ?? null)) {
            throw new RuntimeException('settings_acknowledgement_invalid');
        }

        return $response['reboot_required'] ? 'reboot' : ($response['restart_required'] ? 'restart' : null);
    }

    /** @return list<string> */
    private function minerLogFaults(string $address, int $deadline, int $resumeAt): array
    {
        $path = '/api/v1/logs-ws/miner';
        $started = MinerHttpClient::clock();
        ($this->log)('request', ['method' => 'GET', 'endpoint' => $path]);
        $body = '';
        $status = 0;
        try {
            $admission = MinerHttpClient::admission($address, $path, DestinationPurpose::MinerRead, $started, min($deadline, $started + 1900), scheme: 'ws');
            ['status' => $status, 'body' => $body] = VnishHttp::exchange($admission, $path, MinerHttpClient::clock(...), 700, sampleMs: 1800);
            if ($status !== 101 || $body === '') {
                return [];
            }

            return VnishReadback::logFaults($body, $resumeAt, time());
        } catch (\Throwable) {
            return [];
        } finally {
            ($this->log)('response', ['method' => 'GET', 'endpoint' => $path, 'http_status' => $status, 'bytes' => strlen($body), 'elapsed_ms' => MinerHttpClient::clock() - $started]);
        }
    }
}
