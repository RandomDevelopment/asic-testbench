<?php

namespace Tests\Unit;

use App\Domain\BenchTiming;
use App\Domain\DestinationAdmission;
use App\Domain\DestinationDenied;
use App\Domain\DestinationPurpose;
use App\Domain\DiscoveryScope;
use App\Infrastructure\MinerAgent\VnishBench;
use App\Infrastructure\MinerAgent\VnishBenchConfig;
use App\Infrastructure\MinerAgent\VnishHttp;
use App\Infrastructure\MinerAgent\VnishReadback;
use PHPUnit\Framework\TestCase;

class VnishBenchTest extends TestCase
{
    /** @var array<string, string|false> */
    private array $networkEnvironment = [];

    protected function setUp(): void
    {
        parent::setUp();
        foreach (['VNISH_BENCH_NETWORK' => '192.168.20.0/24', 'VNISH_BENCH_DENIED_NETWORKS' => '192.168.20.1/32'] as $name => $value) {
            $this->networkEnvironment[$name] = getenv($name);
            putenv($name.'='.$value);
        }
    }

    protected function tearDown(): void
    {
        foreach ($this->networkEnvironment as $name => $value) {
            putenv($value === false ? $name : $name.'='.$value);
        }
        parent::tearDown();
    }

    public function test_denied_miner_destinations_do_not_reach_the_transport(): void
    {
        $agent = new VnishBench(static fn () => null, static fn () => self::fail('A denied destination reached the transport.'));
        foreach (['192.168.20.1', '192.168.21.10', '127.0.0.1', '169.254.169.254', '224.0.0.1'] as $address) {
            try {
                $agent->execute(['operation' => 'identify', 'address' => $address, 'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000], '');
                self::fail('A denied destination was accepted.');
            } catch (DestinationDenied $failure) {
                self::assertSame('destination_denied', $failure->getMessage());
            }
        }
    }

    public function test_identify_requires_a_firmware_response_after_authentication(): void
    {
        $requests = [];
        $agent = new VnishBench(static fn () => null, static function (string $endpoint) use (&$requests) {
            $requests[] = $endpoint;
            throw new \RuntimeException($endpoint === '/api' ? 'miner_unavailable' : 'auth_failed');
        });
        $this->expectExceptionMessage('auth_failed');
        try {
            $agent->execute(['operation' => 'identify', 'address' => '192.168.20.10',
                'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000], '');
        } finally {
            self::assertSame(['info', '/cgi-bin/get_system_info.cgi', 'auth-check', '/api/v1/version/', '/api'], $requests);
        }
    }

    public function test_identify_uses_the_vnish_token_for_protected_identity_reads(): void
    {
        $info = $this->info();
        $model = $this->model();
        $agent = new VnishBench(static fn () => null, static function ($endpoint, $body, $token) use ($info, $model) {
            if ($endpoint === 'auth-check') {
                return ['unlock_timeout' => null];
            }
            if ($endpoint === 'unlock') {
                self::assertSame(['pw' => 'vnish-test-password'], $body);

                return ['token' => 'test-token'];
            }
            if ($token === 'test-token') {
                return $endpoint === 'info' ? $info : $model;
            }
            throw new \RuntimeException($endpoint === 'info' ? 'auth_failed' : 'miner_request_rejected');
        });
        $address = '192.168.20.10';
        $result = $agent->execute(['operation' => 'identify', 'address' => $address,
            'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000], 'vnish-test-password');
        self::assertSame(VnishReadback::identity($address, $info, $model), $result['identity']);
    }

    public function test_a_replacement_miner_does_not_receive_the_configured_vnish_password(): void
    {
        $info = $this->info();
        $model = $this->model();
        $agent = new VnishBench(static fn () => null, static function (string $endpoint) use ($model) {
            return match ($endpoint) {
                'info' => throw new \RuntimeException('auth_failed'),
                'auth-check' => ['unlock_timeout' => null],
                'model' => array_replace($model, ['serial' => 'REPLACEMENT']),
                default => self::fail('Unexpected request: '.$endpoint),
            };
        });
        $address = '192.168.20.10';
        $this->expectExceptionMessage('identity_unverified');
        $agent->execute(['operation' => 'pause', 'address' => $address, 'identity' => VnishReadback::identity($address, $info, $model),
            'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000, 'slot' => '01M6Z5DYG3X031Q1FRGV08N2V2',
            'mac_fence' => 1, 'slot_fence' => 1, 'actor' => 1], 'offline-test');
    }

    public function test_identify_reads_stock_model_version_and_serial_using_digest_credentials(): void
    {
        $agent = new VnishBench(static fn () => null, static function ($endpoint, $body, $token, $admission, $digest) {
            if ($endpoint === 'info') {
                throw new \RuntimeException('auth_failed');
            }
            self::assertSame('/cgi-bin/get_system_info.cgi', $endpoint);
            self::assertSame(['bench-operator', 'stock-test-password'], $digest);
            self::assertNull($token);

            return ['minertype' => 'Bitmain Antminer S19j Pro', 'system_filesystem_version' => 'FR-1.12(251009-S19jPro)',
                'macaddr' => '02:D8:47:2B:0A:DE', 'serinum' => 'stock-serial', 'platform' => 'xil'];
        });
        $this->networkEnvironment['BITMAIN_BENCH_USERNAME'] = getenv('BITMAIN_BENCH_USERNAME');
        $this->networkEnvironment['BITMAIN_BENCH_PASSWORD'] = getenv('BITMAIN_BENCH_PASSWORD');
        putenv('BITMAIN_BENCH_USERNAME=bench-operator');
        putenv('BITMAIN_BENCH_PASSWORD=stock-test-password');
        $result = $agent->execute(['operation' => 'identify', 'address' => '192.168.20.10',
            'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000], '');

        self::assertSame(['address' => '192.168.20.10', 'supported' => false, 'label' => 'Bitmain Antminer S19j Pro', 'family' => 'Bitmain stock',
            'brand' => null, 'version' => 'FR-1.12(251009-S19jPro)', 'model' => 's19jpro', 'serial' => 'STOCK-SERIAL',
            'mac' => '02:d8:47:2b:0a:de', 'board' => 'xil'], $result['identity']);
    }

    public function test_identify_rejects_conflicting_stock_firmware_claims(): void
    {
        $agent = new VnishBench(static fn () => null, static fn (string $endpoint) => $endpoint === '/cgi-bin/get_system_info.cgi' ? [
            'fw_name' => 'stock', 'build_name' => 'MegaMiner', 'minertype' => 'Antminer S19j Pro',
            'system_filesystem_version' => 'FR-1.12(251009-S21)', 'macaddr' => '02:D8:47:2B:0A:DE',
        ] : []);
        $this->expectExceptionMessage('unknown_firmware');
        $agent->execute(['operation' => 'identify', 'address' => '192.168.20.10',
            'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000], '');
    }

    public function test_identify_recognizes_the_braiins_version_endpoint(): void
    {
        $agent = new VnishBench(static fn () => null, static fn (string $endpoint) => $endpoint === '/api/v1/version/' ? [
            'major' => 24, 'minor' => 11, 'patch' => 1,
        ] : []);
        $result = $agent->execute(['operation' => 'identify', 'address' => '192.168.20.10',
            'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000], '');
        self::assertSame('Braiins OS', $result['identity']['family']);
        self::assertSame('24.11.1', $result['identity']['version']);
    }

    public function test_miner_http_rejects_excess_framing_even_when_decoded_payload_fits(): void
    {
        foreach (['http' => "1\r\na\r\n0\r\n\r\n", 'ws' => "\x89\x03abc\x81\x01a"] as $scheme => $frame) {
            $admission = new DestinationAdmission(DestinationPurpose::MinerRead, $scheme, '192.168.20.10', 80, ['192.168.20.10'], 1, 1000, 6);
            $body = '';
            $bytes = 0;
            $callbacks = VnishHttp::responseOptions($admission, $body, $bytes);
            $handle = curl_init();
            $callbacks[CURLOPT_DEBUGFUNCTION]($handle, CURLINFO_DATA_IN, $frame);
            self::assertSame(0, $callbacks[CURLOPT_WRITEFUNCTION]($handle, 'a'));
            self::assertSame(1, $callbacks[CURLOPT_XFERINFOFUNCTION]());
            self::assertSame('', $body);
        }
    }

    public function test_stock_http_answers_a_digest_challenge_and_returns_only_the_final_body(): void
    {
        $server = <<<'PHP'
            $listener = stream_socket_server('tcp://127.0.0.1:0');
            echo stream_socket_get_name($listener, false)."\n";
            for ($attempt = 0; $attempt < 2; $attempt++) {
                $request = stream_socket_accept($listener, 5);
                if ($request === false) {
                    exit(1);
                }
                stream_set_timeout($request, 5);
                $headers = '';
                while (($line = fgets($request, 4096)) !== false && $line !== "\r\n") {
                    $headers .= $line;
                }
                if ($attempt === 0) {
                    if (stripos($headers, 'Authorization:') !== false) {
                        exit(2);
                    }
                    fwrite($request, "HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Digest realm=\"bench\", nonce=\"nonce\", qop=\"auth\"\r\nContent-Length: 6\r\nConnection: close\r\n\r\ndenied");
                } else {
                    if (!preg_match('/^Authorization: Digest (.*)\r?$/mi', $headers, $authorization)) {
                        exit(3);
                    }
                    preg_match_all('/(\w+)=(?:"([^"]*)"|([^,\s]+))/', $authorization[1], $parts, PREG_SET_ORDER);
                    $fields = [];
                    foreach ($parts as $part) {
                        $fields[$part[1]] = $part[3] ?? $part[2];
                    }
                    $path = '/cgi-bin/get_system_info.cgi';
                    $digest = md5(implode(':', [md5('bench-operator:bench:stock-test-password'), 'nonce', $fields['nc'], $fields['cnonce'], 'auth', md5('GET:'.$path)]));
                    if ($fields['response'] !== $digest || $fields['uri'] !== $path) {
                        exit(4);
                    }
                    fwrite($request, "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}");
                }
                fclose($request);
            }
            PHP;
        $child = proc_open([PHP_BINARY, '-r', $server], [1 => ['pipe', 'w']], $pipes);
        self::assertIsResource($child);
        try {
            stream_set_timeout($pipes[1], 5);
            $socket = fgets($pipes[1]);
            self::assertIsString($socket);
            $port = (int) substr(strrchr(trim($socket), ':'), 1);
            $clock = static fn () => intdiv(hrtime(true), 1000000);
            $now = $clock();
            $admission = new DestinationAdmission(DestinationPurpose::MinerRead, 'http', '127.0.0.1', $port, ['127.0.0.1'], $now, $now + 5000, 4096);
            self::assertSame(['status' => 200, 'body' => '{}'], VnishHttp::exchange($admission, '/cgi-bin/get_system_info.cgi', $clock, 1000,
                digest: ['bench-operator', 'stock-test-password']));
        } finally {
            fclose($pipes[1]);
            $exit = proc_close($child);
        }
        self::assertSame(0, $exit);
    }

    public function test_plain_models_and_two_independent_identity_sources_are_required(): void
    {
        $info = $this->info();
        $model = $this->model();
        $identity = VnishReadback::identity('192.168.20.10', $info, $model);
        self::assertSame('02:d8:47:2b:0a:de', $identity['mac']);
        self::assertSame('s21', $identity['model']);
        foreach (['S21 Pro', 'S21 XP', 'S19j', 'S19k Pro'] as $other) {
            self::assertFalse(VnishReadback::identity('192.168.20.10', array_replace($info, ['model' => $other]), $model)['supported']);
        }
        self::assertSame('s19jpro', VnishReadback::identity('192.168.20.10', array_replace($info, ['model' => 'S19j Pro']), array_replace($model, ['model' => 'S19JPRO']))['model']);
        self::assertFalse(VnishReadback::identity('192.168.20.10', array_replace($info, ['build_name' => 'another']), $model)['supported']);
        $this->expectExceptionMessage('identity_unverified');
        VnishReadback::identity('192.168.20.10', $info, array_replace($model, ['serial' => 'OTHER']));
    }

    public function test_pool_and_misc_writes_are_typed_and_verified_before_resuming(): void
    {
        $info = $this->info();
        $info['fw_version'] = ' 1.3.6 ';
        $model = $this->model();
        $identity = VnishReadback::identity('192.168.20.10', $info, $model);
        $settings = ['pools' => [], 'misc' => ['ignore_broken_sensors' => false, 'automatic_pause_on_boot' => true]];
        $pools = array_map(fn ($i) => ['url' => 'stratum+tcp://pool'.$i.'.example.invalid:3333', 'user' => 'bench.02d8472b0ade'], [1, 2, 3]);
        $writes = [];
        $agent = new VnishBench(static fn () => null, static function ($endpoint, $body, $token) use (&$settings, &$writes, $info, $model) {
            if ($endpoint === 'settings' && $body !== null) {
                self::assertSame('test-auth-token', $token);
                $settings = array_replace($settings, $body['miner']);
                $writes[] = array_keys($body['miner']);

                return ['restart_required' => isset($body['miner']['misc']), 'reboot_required' => false];
            }

            return match ($endpoint) {
                'info' => $info, 'model' => $model, 'unlock' => ['token' => 'test-auth-token'], 'settings' => ['miner' => $settings],
            };
        });
        $command = ['identity' => $identity, 'address' => '192.168.20.10', 'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000,
            'pools' => $pools, 'slot' => '01M6Z5DYG3X031Q1FRGV08N2V2', 'mac_fence' => 1, 'slot_fence' => 1, 'actor' => 1];
        self::assertNull($agent->execute(['operation' => 'pools'] + $command, 'offline-test')['apply']);
        $sensors = $agent->execute(['operation' => 'sensors'] + $command, 'offline-test');
        self::assertSame('restart', $sensors['apply']);
        self::assertTrue($settings['misc']['automatic_pause_on_boot']);
        self::assertTrue($settings['misc']['ignore_broken_sensors']);
        self::assertNull($agent->execute(['operation' => 'prepared', 'misc_digest' => $sensors['misc_digest']] + $command, 'offline-test')['apply']);
        self::assertSame([['pools'], ['misc']], $writes);

        $settings['pools'][1]['user'] = 'stale-worker';
        $this->expectExceptionMessage('pool_readback_mismatch');
        $agent->execute(['operation' => 'prepared', 'misc_digest' => $sensors['misc_digest']] + $command, 'offline-test');
    }

    public function test_pool_verification_sample_unlocks_summary_when_unauthenticated_users_are_masked(): void
    {
        $info = $this->info();
        $model = $this->model();
        $pools = array_map(fn ($i) => ['url' => 'stratum+tcp://pool'.$i.'.example.invalid:3333', 'user' => 'bench.02d8472b0ade'], [1, 2, 3]);
        $requests = [];
        $agent = new VnishBench(static fn () => null, static function ($endpoint, $body, $token) use (&$requests, $info, $model, $pools) {
            $requests[] = [$endpoint, $token];

            return match ($endpoint) {
                'info' => $info,
                'model' => $model,
                'unlock' => ['token' => 'test-auth-token'],
                'summary' => ['miner' => ['hr_realtime' => 0, 'miner_status' => ['miner_state' => 'stopped'], 'pools' => array_map(
                    fn ($i, $pool) => ['id' => $i, 'status' => $i === 0 ? 'active' : 'alive', 'pool_type' => 'UserPool',
                        'url' => $pool['url'], 'user' => $token === 'test-auth-token' ? $pool['user'] : '*****'],
                    array_keys($pools), $pools,
                )]],
                'status' => ['miner_state' => 'stopped'],
                'boards' => [],
            };
        });
        $address = '192.168.20.10';
        $command = ['operation' => 'sample', 'address' => $address, 'identity' => VnishReadback::identity($address, $info, $model),
            'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000];

        $sample = $agent->execute($command + ['pools' => $pools], 'offline-test')['sample'];
        self::assertTrue($sample['active_pool']);
        self::assertSame([true, true, true], array_column($sample['pools'], 'configured_pool'));
        self::assertSame([['info', null], ['model', null], ['unlock', null], ['summary', 'test-auth-token'],
            ['status', null], ['boards', null], ['info', null], ['model', null]], $requests);

        $requests = [];
        $sample = $agent->execute($command + ['pools' => []], '')['sample'];
        self::assertTrue(VnishBench::stopped($sample));
        self::assertSame([['info', null], ['model', null], ['summary', null], ['status', null], ['info', null], ['model', null]], $requests);
    }

    public function test_pause_dispatches_before_telemetry_and_rechecks_identity_after_readback(): void
    {
        $info = $this->info();
        $model = $this->model();
        $identity = VnishReadback::identity('192.168.20.10', $info, $model);
        $seen = [];
        $agent = new VnishBench(static fn () => null, static function ($endpoint) use (&$seen, $info, $model) {
            $seen[] = $endpoint;

            return match ($endpoint) {
                'info' => in_array('status', $seen, true)
                    ? array_replace($info, ['serial' => 'REPLACEMENT']) : $info,
                'model' => $model,
                'unlock' => ['token' => 'test-auth-token'],
                'mining/stop' => [],
                'summary' => ['miner' => ['hr_realtime' => 0, 'miner_status' => ['miner_state' => 'stopped']]],
                'status' => ['miner_state' => 'stopped'],
            };
        });
        try {
            $agent->execute(['operation' => 'pause', 'identity' => $identity, 'address' => '192.168.20.10',
                'deadline_ms' => (int) floor(microtime(true) * 1000) + 20000, 'slot' => '01M6Z5DYG3X031Q1FRGV08N2V2',
                'mac_fence' => 1, 'slot_fence' => 1, 'actor' => 1], 'offline-test');
            self::fail('A replaced miner cannot verify closeout.');
        } catch (\RuntimeException $failure) {
            self::assertSame('identity_unverified', $failure->getMessage());
        }
        self::assertSame(['info', 'model', 'unlock', 'info', 'model', 'mining/stop', 'summary', 'status', 'info', 'model'], $seen);
    }

    public function test_low_hashrate_is_a_measured_failure_and_chip_indicators_are_informational(): void
    {
        $info = $this->info();
        $identity = VnishReadback::identity('192.168.20.10', $info, $this->model());
        $pool = ['url' => 'stratum+tcp://pool.example.invalid:3333', 'user' => 'bench.02d8472b0ade'];
        $status = ['miner_state' => 'mining', 'miner_state_time' => 600];
        $miner = ['miner_status' => $status, 'hr_realtime' => 165000, 'power_consumption' => 3300,
            'chains' => array_map(fn ($id) => ['id' => $id, 'hashrate_rt' => 55000, 'status' => ['state' => 'mining'],
                'chip_count' => 107, 'chip_statuses' => ['red' => 1, 'orange' => 2, 'grey' => 0]], [1, 2, 3]),
            'pools' => [['id' => 0, 'status' => 'active', 'pool_type' => 'UserPool', 'url' => 'pool.example.invalid:3333', 'user' => $pool['user']]]];
        $sample = VnishReadback::sample(['miner' => $miner], $status, $info, $identity, [$pool]);
        self::assertSame(165.0, $sample['hashrate_ths']);
        self::assertSame(20.0, $sample['efficiency']);
        self::assertTrue(BenchTiming::ready($sample));
        self::assertSame([], BenchTiming::failures($sample, 180));
        self::assertSame(['Hashrate below 90% of sticker rating'], BenchTiming::failures($sample, 188));
        self::assertFalse(VnishBench::stopped(array_replace($sample, ['reported_state' => 'stopped', 'summary_state' => 'stopped'])));
        $miner['pools'][0]['pool_type'] = 'DevFee';
        self::assertFalse(VnishReadback::sample(['miner' => $miner], $status, $info, $identity, [$pool])['active_pool']);
        $failure = ['miner_state' => 'failure', 'description' => 'Resume mining failed', 'failure_code' => 11];
        self::assertSame([], VnishReadback::sample(['miner' => ['miner_status' => $failure]], $failure, $info, $identity, [$pool])['faults']);
    }

    public function test_board_log_attribution_requires_a_timestamp_in_the_current_resume_window(): void
    {
        $lines = "2026-11-10T12:59:00Z ERROR: chain#1 - failed to detect ASIC chips\n"
            ."2026-11-10T13:00:02Z ERROR: chain#2 - failed to detect ASIC chips\n"
            ."ERROR: chain#3 - failed to detect ASIC chips\n"
            .'2026-11-10T13:02:00Z ERROR: chain#3 - failed to detect ASIC chips';
        self::assertSame(['HB2 failed to detect ASIC chips'], VnishReadback::logFaults($lines, strtotime('2026-11-10T13:00:00Z'), strtotime('2026-11-10T13:00:05Z')));
    }

    public function test_bench_config_reads_file_fallback_honors_env_precedence_and_rejects_symlinks(): void
    {
        $dir = sys_get_temp_dir().'/vnish-config-'.bin2hex(random_bytes(6));
        mkdir($dir, 0700, true);
        $configPath = $dir.'/config.json';
        $linkPath = $dir.'/link.json';
        $envVars = ['TESTBENCH_BENCH_CONFIG', 'VNISH_BENCH_PASSWORD', 'VNISH_POOL_SECRETS', 'VNISH_BENCH_NETWORK', 'VNISH_BENCH_DENIED_NETWORKS'];
        $prior = [];
        foreach ($envVars as $name) {
            $prior[$name] = getenv($name);
            putenv($name.'=');
        }
        try {
            file_put_contents($configPath, json_encode([
                'password' => 'file-bench-pw',
                'pool_secrets' => ['pool:primary' => 'file-pool-pw'],
                'bench_network' => '192.0.2.10/31, 192.0.2.12/30',
                'denied_networks' => ['127.0.0.0/8', '172.30.88.0/24'],
            ], JSON_THROW_ON_ERROR));
            putenv('TESTBENCH_BENCH_CONFIG='.$configPath);

            self::assertSame('file-bench-pw', VnishBenchConfig::password());
            self::assertSame(['pool:primary' => 'file-pool-pw'], VnishBenchConfig::poolSecrets());
            self::assertSame('192.0.2.10/31, 192.0.2.12/30', VnishBenchConfig::network());
            self::assertSame(['192.0.2.10/31', '192.0.2.12/30'], VnishBenchConfig::networks());
            self::assertSame(['127.0.0.0/8', '172.30.88.0/24'], VnishBenchConfig::deniedNetworks());

            putenv('VNISH_BENCH_PASSWORD=env-bench-pw');
            putenv('VNISH_POOL_SECRETS='.json_encode(['pool:primary' => 'env-pool-pw'], JSON_THROW_ON_ERROR));
            putenv('VNISH_BENCH_NETWORK=198.51.100.0/24, 203.0.113.4/30');
            putenv('VNISH_BENCH_DENIED_NETWORKS=10.0.0.0/8, 169.254.0.0/16');
            self::assertSame('env-bench-pw', VnishBenchConfig::password());
            self::assertSame(['pool:primary' => 'env-pool-pw'], VnishBenchConfig::poolSecrets());
            self::assertSame('198.51.100.0/24, 203.0.113.4/30', VnishBenchConfig::network());
            self::assertSame(['198.51.100.0/24', '203.0.113.4/30'], VnishBenchConfig::networks());
            self::assertSame(['10.0.0.0/8', '169.254.0.0/16'], VnishBenchConfig::deniedNetworks());

            self::assertSame(['192.0.2.21/32'], (new DiscoveryScope('192.0.2.21', 30000))->cidrs());
            self::assertSame(['192.0.2.0/28'], (new DiscoveryScope('192.0.2.0/28', 30000))->cidrs());
            self::assertSame(['192.0.2.10/31', '192.0.2.12/30', '192.0.2.16/30', '192.0.2.20/32'], (new DiscoveryScope('192.0.2.10-192.0.2.20', 30000))->cidrs());
            self::assertSame(['0.0.0.0/0'], (new DiscoveryScope('0.0.0.0/0', 30000))->cidrs());

            foreach (['VNISH_BENCH_PASSWORD', 'VNISH_POOL_SECRETS', 'VNISH_BENCH_NETWORK', 'VNISH_BENCH_DENIED_NETWORKS'] as $name) {
                putenv($name.'=');
            }
            symlink($configPath, $linkPath);
            putenv('TESTBENCH_BENCH_CONFIG='.$linkPath);
            self::assertSame('', VnishBenchConfig::password());
            self::assertSame([], VnishBenchConfig::poolSecrets());
            self::assertSame('', VnishBenchConfig::network());
            self::assertSame([], VnishBenchConfig::deniedNetworks());
        } finally {
            foreach ($prior as $name => $value) {
                putenv($value === false ? $name : $name.'='.$value);
            }
            @unlink($linkPath);
            @unlink($configPath);
            @rmdir($dir);
        }
    }

    private function info(): array
    {
        return ['fw_name' => 'VNish', 'build_name' => 'MegaMiner', 'fw_version' => '1.3.6', 'platform' => 'aml',
            'model' => 'S21', 'serial' => 'SERIAL123', 'hr_measure' => 'GH/s',
            'system' => ['uptime' => '1 day, 04:30', 'network_status' => ['ip' => '192.168.20.10', 'mac' => '02:D8:47:2B:0A:DE']]];
    }

    private function model(): array
    {
        return ['model' => 'Antminer S21', 'serial' => 'SERIAL123', 'platform' => 'aml', 'chain' => ['num_chains' => 3, 'chips_per_chain' => 108]];
    }
}
