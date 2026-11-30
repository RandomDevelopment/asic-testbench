<?php

namespace Tests\Unit;

use App\Domain\DiscoveryScope;
use App\Infrastructure\ApplianceNetwork;
use App\Infrastructure\MinerAgent\MinerDiscovery;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use RuntimeException;

class MinerDiscoveryTest extends TestCase
{
    public function test_scan_stays_within_review_and_excludes_appliance_gateway_and_broadcast(): void
    {
        $path = tempnam(sys_get_temp_dir(), 'bench-network-');
        try {
            file_put_contents($path, json_encode(['recorded_at' => time(), 'links' => [['address' => '10.0.3.116', 'prefix' => 22]], 'gateways' => ['10.0.0.1']]));
            $network = ApplianceNetwork::read($path);
            self::assertNotNull($network);
            self::assertSame('10.0.0.0/22', $network->suggestion(22));
            $targets = MinerDiscovery::targets(new DiscoveryScope('10.0.0.1/22', 1000), $network);
            self::assertCount(1020, $targets);
            self::assertSame('10.0.0.2', $targets[0]);
            self::assertSame('10.0.3.254', end($targets));
            self::assertNotContains('10.0.3.116', $targets);
            self::assertSame(['10.0.3.115', '10.0.3.117'], MinerDiscovery::targets(new DiscoveryScope('10.0.3.115-117', 1000), $network));
            foreach (['10.0.3.253-10.0.4.1' => 'network_not_connected', '10.0.0.1/21' => 'range_too_large'] as $scope => $code) {
                try {
                    MinerDiscovery::targets(new DiscoveryScope($scope, 1000), $network);
                    self::fail('The scan accepted '.$scope);
                } catch (RuntimeException $exception) {
                    self::assertSame($code, $exception->getMessage());
                }
            }
        } finally {
            unlink($path);
        }
    }

    #[DataProvider('probeReplies')]
    public function test_only_recognized_miner_responses_become_results(string $family, string $body, ?array $expected): void
    {
        $result = MinerDiscovery::parse('192.0.2.8', $family, $body);
        self::assertSame($expected === null ? null : ['address' => '192.0.2.8', ...$expected], $result);
    }

    public static function probeReplies(): iterable
    {
        $vnish = ['fw_name' => 'VNish', 'build_name' => 'MegaMiner', 'fw_version' => '1.3.6', 'model' => 'S21', 'miner' => 'Antminer S21',
            'system' => ['network_status' => ['ip' => '192.0.2.8', 'mac' => '02:00:00:00:ab:cd', 'hostname' => 'test-miner']]];
        $fields = ['mac' => '02:00:00:00:AB:CD', 'model' => 'Antminer S21', 'firmware' => 'MegaMiner VNish', 'version' => '1.3.6', 'hostname' => 'test-miner'];
        yield 'MegaMiner S21' => ['vnish', json_encode($vnish), $fields];
        yield 'another address' => ['vnish', json_encode(array_replace($vnish, ['system' => ['network_status' => ['ip' => '192.0.2.9']]])), null];
        yield 'stock S19j Pro' => ['stock', '{"minertype":"Antminer S19j Pro","system_filesystem_version":"FR-1.12(251009-S19jPro)","macaddr":"02:00:00:00:ab:cd","hostname":"test-miner"}',
            array_replace($fields, ['model' => 'Antminer S19j Pro', 'firmware' => 'Stock', 'version' => 'FR-1.12(251009-S19jPro)'])];
        yield 'aftermarket masquerading as stock' => ['stock', '{"minertype":"Antminer S21","system_filesystem_version":"VNish 1.3.6","macaddr":"02:00:00:00:ab:cd"}', null];
        yield 'conflicting firmware family' => ['stock', '{"minertype":"Antminer S21","firmware_family":"Braiins OS","system_filesystem_version":"FR-1.12(251009-S21)","macaddr":"02:00:00:00:ab:cd"}', null];
        yield 'conflicting firmware label' => ['stock', '{"minertype":"Antminer S21","fw_name":"stock","firmware":"Braiins OS","system_filesystem_version":"FR-1.12(251009-S21)","macaddr":"02:00:00:00:ab:cd"}', null];
        yield 'conflicting stock product model' => ['stock', '{"minertype":"Antminer S21","fw_name":"stock","system_filesystem_version":"FR-1.12(251009-S19jPro)","macaddr":"02:00:00:00:ab:cd"}', null];
        yield 'ordinary network device' => ['stock', '{"hostname":"gateway","macaddr":"02:00:00:00:ab:cd"}', null];
        yield 'non-JSON HTTP response' => ['vnish', '<!doctype html>', null];
    }
}
