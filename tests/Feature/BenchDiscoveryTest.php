<?php

namespace Tests\Feature;

use App\Livewire\Observation;
use App\Models\User;
use Illuminate\Http\Client\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Livewire\Livewire;
use Tests\Support\ReusesDatabaseSchema;
use Tests\TestCase;

class BenchDiscoveryTest extends TestCase
{
    use ReusesDatabaseSchema;

    public function test_discovery_reports_live_results_and_failures_without_authorizing_a_test(): void
    {
        $this->actingAs(User::create(['name' => 'Operator', 'email' => 'discovery@example.invalid', 'password' => 'synthetic-password-42']));
        DB::table('appliance_control')->where('id', 1)->update(['miner_scope' => '192.0.2.0/28']);
        config(['development.live_enabled' => false, 'development.observation_token' => str_repeat('a', 32)]);
        Http::preventStrayRequests();
        $bench = Livewire::test(Observation::class)->assertSee('Discovery is disabled.')->assertSee('TESTBENCH_LIVE_ENABLED=true')->call('discover', true);
        Http::assertNothingSent();

        config(['development.live_enabled' => true]);
        Http::fake(['http://observation-agent:8082/v1/discover' => Http::sequence()
            ->push(['error' => null, 'miners' => [['address' => '192.0.2.8', 'model' => 'Antminer S21', 'firmware' => 'MegaMiner VNish',
                'version' => '1.3.6', 'mac' => '02:00:00:00:AB:CD', 'hostname' => 'test-miner']]])
            ->push(['error' => null, 'miners' => []])
            ->push(['error' => 'network_not_connected', 'miners' => []], 422)
            ->push(['error' => null, 'miners' => [['address' => '192.0.2.16', 'model' => 'Antminer S21', 'firmware' => 'Stock']]])]);
        $bench->set('address', '192.0.2.5')->set('authorized', true)
            ->call('discover')->assertSee('Last scanned')->assertSee('MegaMiner VNish 1.3.6')->assertSee('test-miner')->assertSee('Reachable')
            ->call('selectDiscovered', '192.0.2.8')->assertSet('address', '192.0.2.8')->assertSet('authorized', false);
        Http::assertSent(fn (Request $request): bool => $request->data() === ['scope' => '192.0.2.0/28'] && $request->hasHeader('X-Testbench-Signature'));

        $bench->call('discover', true)->assertSee('No miners found.')->assertSee('Unreachable at last scan')->assertSee('You can enter the IPv4 address manually.')
            ->call('selectDiscovered', '192.0.2.8')->assertHasErrors('address');
        $bench->call('discover', true)->assertSee('Scan failed.')->assertSee('Check the bridged adapter or VLAN')->assertDontSee('test-miner');
        $bench->call('discover', true)->assertSee('Scan failed.')->assertDontSee('Antminer S21 · Stock');
        self::assertSame(0, DB::table('observation_runs')->count());
        Http::assertSentCount(4);
    }
}
