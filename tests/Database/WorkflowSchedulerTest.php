<?php

namespace Tests\Database;

use App\Application\Profiles;
use App\Application\WorkflowExecutor;
use App\Application\Workflows;
use App\Application\WorkflowScheduler;
use App\Jobs\ExecuteWorkflowAction;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Queue;
use Illuminate\Support\Str;
use Tests\Support\InventoryFixtures;
use Tests\TestCase;

class WorkflowSchedulerTest extends TestCase
{
    use InventoryFixtures;

    protected function setUp(): void
    {
        parent::setUp();
        Artisan::call('migrate:fresh', ['--force' => true]);
        Queue::fake();
    }

    private function workflow(): string
    {
        $actor = $this->operator(true);
        $miner = $this->identifiedMiner($actor)['miner_id'];
        $site = (string) Str::ulid();
        $slot = (string) Str::ulid();
        $profile = app(Profiles::class)->create($actor, 'Synthetic scheduler', config('profiles.defaults'));
        DB::table('sites')->insert(['id' => $site, 'name' => 'Synthetic site']);
        DB::table('bench_slots')->insert(['id' => $slot, 'site_id' => $site, 'name' => 'Synthetic slot', 'active_miner_id' => $miner]);

        return app(Workflows::class)->create($actor, $miner, $slot, DB::table('profile_versions')->where('profile_id', $profile)->value('id'), (string) Str::uuid());
    }

    public function test_reconciliation_rebuilds_lost_queue_work_and_duplicate_delivery_has_one_effect(): void
    {
        $id = $this->workflow();
        config(['queue.default' => 'database']);
        Queue::swap(app('queue'));
        $scheduler = app(WorkflowScheduler::class);
        $scheduler->reconcile();
        $scheduler->reconcile();
        $this->assertSame(1, DB::table('jobs')->where('payload->workflow_action_id', '!=', null)->count());
        $action = DB::table('workflow_actions')->first();
        DB::table('jobs')->delete();
        $scheduler->reconcile();
        $this->assertSame(1, DB::table('jobs')->count());
        $scheduler->run($action->id);
        $scheduler->run($action->id);
        $this->assertSame('identity_review', DB::table('workflow_runs')->where('id', $id)->value('state'));
        $this->assertSame(1, DB::table('workflow_action_results')->where('action_id', $action->id)->count());
        $scheduler->reconcile();
        $next = DB::table('workflow_actions')->where('operation', 'review_identity')->first();
        $scheduler->run($next->id);
        $this->assertSame('ready', DB::table('workflow_runs')->where('id', $id)->value('state'));
    }

    public function test_expired_read_attempt_can_retry_but_expired_write_is_unknown(): void
    {
        $id = $this->workflow();
        $scheduler = app(WorkflowScheduler::class);
        foreach (['intake', 'pause'] as $operation) {
            $actionId = $scheduler->schedule($id, $operation, [], (string) Str::uuid(), now());
            DB::table('workflow_actions')->where('id', $actionId)->update(['state' => 'running', 'attempts' => 1, 'attempt_token' => (string) Str::uuid(), 'attempt_deadline_at' => now()->subSecond(), 'due_at' => now()]);
        }
        $scheduler->reconcile();
        $this->assertSame('pending', DB::table('workflow_actions')->where('operation', 'intake')->value('state'));
        $this->assertSame('unknown', DB::table('workflow_actions')->where('operation', 'pause')->value('state'));
        $this->assertSame(2, DB::table('workflow_action_results')->where('code', 'interrupted')->count());
    }

    public function test_cancellation_and_global_timeout_prevent_execution(): void
    {
        $id = $this->workflow();
        $scheduler = app(WorkflowScheduler::class);
        $action = $scheduler->schedule($id, 'intake', [], (string) Str::uuid(), now());
        $actor = \App\Models\User::findOrFail(DB::table('workflow_runs')->where('id', $id)->value('actor_id'));
        $scheduler->cancel($actor, $action);
        $scheduler->run($action);
        $this->assertSame('cancelled', DB::table('workflow_actions')->where('id', $action)->value('state'));
        $expired = $scheduler->schedule($id, 'intake', [], (string) Str::uuid(), now());
        Carbon::setTestNow(now()->addSeconds(61));
        try {
            $scheduler->run($expired);
            $this->assertSame('failed', DB::table('workflow_actions')->where('id', $expired)->value('state'));
            $this->assertSame('timeout', DB::table('workflow_action_results')->where('action_id', $expired)->value('code'));
            $this->assertSame('draft', DB::table('workflow_runs')->where('id', $id)->value('state'));
        } finally {
            Carbon::setTestNow();
        }
    }

    public function test_retryable_reads_retain_attempt_evidence_and_mutations_fail_closed(): void
    {
        $id = $this->workflow();
        $scheduler = app(WorkflowScheduler::class);
        $this->app->instance(WorkflowExecutor::class, new class extends WorkflowExecutor
        {
            public function execute(\stdClass $action, \stdClass $run, int $remainingMs): array
            {
                throw new \App\Domain\WorkflowFailure('retryable');
            }
        });
        $action = $scheduler->schedule($id, 'intake', [], (string) Str::uuid(), now());
        $scheduler->run($action);
        $this->assertSame('pending', DB::table('workflow_actions')->where('id', $action)->value('state'));
        $this->assertSame('retryable', DB::table('workflow_action_results')->where('action_id', $action)->value('code'));
        $this->app->forgetInstance(WorkflowExecutor::class);
        $pause = $scheduler->schedule($id, 'pause', [], (string) Str::uuid(), now());
        $scheduler->run($pause);
        $this->assertSame('failed', DB::table('workflow_actions')->where('id', $pause)->value('state'));
        $this->assertSame('unsupported', DB::table('workflow_action_results')->where('action_id', $pause)->value('code'));
        $this->assertSame(15, (new ExecuteWorkflowAction($pause))->timeout);
    }
}
