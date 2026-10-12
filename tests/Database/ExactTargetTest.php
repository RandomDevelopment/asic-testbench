<?php

namespace Tests\Database;

use App\Application\ExactTargets;
use App\Application\MinerIdentity;
use App\Application\Workflows;
use App\Infrastructure\MinerAgent\ReplayMutations;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Gate;
use Illuminate\Support\Facades\Queue;
use Illuminate\Support\Str;
use Tests\Support\WorkflowFixtures;
use Tests\TestCase;

class ExactTargetTest extends TestCase
{
    use WorkflowFixtures;

    protected function setUp(): void
    {
        parent::setUp();
        Artisan::call('migrate:fresh', ['--force' => true]);
        Queue::fake();
    }

    /** @return array<string, mixed> */
    private function workflow(): array
    {
        $target = $this->workflowTarget();
        $target['run'] = app(Workflows::class)->create($target['actor'], $target['miner'], $target['slot'], $target['profile'], (string) Str::uuid());

        return $target;
    }

    public function test_one_signed_target_permits_one_verified_replay_mutation_and_duplicate_execution_is_harmless(): void
    {
        $target = $this->workflow();
        $service = app(ExactTargets::class);
        $id = $service->plan($target['actor'], $target['run'], 'resume', [], (string) Str::uuid());
        $result = $service->execute($id);
        $this->assertSame('verified', $result['state']);
        $this->assertSame($result, $service->execute($id));
        $this->assertSame(1, DB::table('replay_mutation_effects')->count());
        $this->assertSame(['preflight', 'mutation', 'postflight'], DB::table('target_evidence')->orderBy('sequence')->pluck('phase')->all());
        $this->assertFalse(Gate::forUser($target['actor'])->allows('safety-mutation'));
    }

    public function test_swapped_identity_blocks_before_any_mutation(): void
    {
        $target = $this->workflow();
        $service = app(ExactTargets::class);
        $id = $service->plan($target['actor'], $target['run'], 'resume', [], (string) Str::uuid());
        $state = json_decode(DB::table('replay_target_states')->where('workflow_id', $target['run'])->value('state'), true);
        $state['identity']['mac_address'] = '020000000002';
        DB::table('replay_target_states')->where('workflow_id', $target['run'])->update(['state' => json_encode($state)]);
        $result = $service->execute($id);
        $this->assertSame('blocked', $result['state']);
        $this->assertSame('target_mismatch', $result['code']);
        $this->assertSame(0, DB::table('replay_mutation_effects')->count());
    }

    public function test_fresh_reviewed_ip_change_is_pinned_without_changing_miner_identity(): void
    {
        $target = $this->workflow();
        app(MinerIdentity::class)->match($target['actor'], $this->observation($target['actor'], ['firmware_family' => 'vnish', 'firmware_version' => 'synthetic-1.0'], '192.0.2.2'));
        $service = app(ExactTargets::class);
        $id = $service->plan($target['actor'], $target['run'], 'resume', [], (string) Str::uuid());
        $document = json_decode(DB::table('target_manifests')->where('id', $id)->value('document'), true);
        $this->assertSame('192.0.2.2', $document['expected']['ip_address']);
        $this->assertSame('verified', $service->execute($id)['state']);
    }

    public function test_expired_manifest_and_changed_workflow_block_without_effects(): void
    {
        $target = $this->workflow();
        $service = app(ExactTargets::class);
        $id = $service->plan($target['actor'], $target['run'], 'resume', [], (string) Str::uuid());
        Carbon::setTestNow(now()->addSeconds(31));
        try {
            $this->assertSame('expired', $service->execute($id)['code']);
            $this->assertSame(0, DB::table('replay_mutation_effects')->count());
        } finally {
            Carbon::setTestNow();
        }
        $changed = $service->plan($target['actor'], $target['run'], 'pause', [], (string) Str::uuid());
        app(Workflows::class)->abort($target['actor'], $target['run'], 1, (string) Str::uuid());
        $this->assertSame('changed_plan', $service->execute($changed)['code']);
    }

    public function test_acknowledgement_without_runtime_change_requires_attention_and_never_retries(): void
    {
        $target = $this->workflow();
        $service = app(ExactTargets::class);
        $id = $service->plan($target['actor'], $target['run'], 'resume', [], (string) Str::uuid());
        $this->app->instance(ReplayMutations::class, new class extends ReplayMutations
        {
            public function mutate(\stdClass $manifest, array $payload, \Closure $cancelled, int $deadlineMs): array
            {
                return ['acknowledged' => true];
            }
        });
        $result = $service->execute($id);
        $this->assertSame('unknown', $result['state']);
        $this->assertSame('readback_mismatch', $result['code']);
        $this->assertSame($result, $service->execute($id));
    }

    public function test_complete_pool_replacement_and_false_settings_are_verified_without_worker_disclosure(): void
    {
        $target = $this->workflow();
        $service = app(ExactTargets::class);
        foreach ([['pool_replace', [['url' => 'stratum+tcp://synthetic-pool.invalid:3333', 'worker' => 'synthetic-sensitive-worker', 'secret_reference' => null]]], ['settings_apply', ['ignore_broken_sensors' => false]]] as [$action, $payload]) {
            $id = $service->plan($target['actor'], $target['run'], $action, $payload, (string) Str::uuid());
            $this->assertSame('verified', $service->execute($id)['state']);
        }
        $this->assertStringNotContainsString('synthetic-sensitive-worker', json_encode(DB::table('target_evidence')->get()));
        $this->assertStringNotContainsString('synthetic-sensitive-worker', json_encode(DB::table('target_manifests')->get()));
        $this->assertSame(2, DB::table('replay_mutation_effects')->count());
    }
}
