<?php

namespace Tests\Database;

use App\Application\DevelopmentUpdatePreferences;
use App\Application\OperatorSetup;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\Support\ReusesDatabaseSchema;
use Tests\TestCase;

class OperatorSetupTest extends TestCase
{
    use ReusesDatabaseSchema;

    public function test_wizard_stages_settings_until_review_and_acknowledges_only_the_displayed_revision(): void
    {
        $preferences = tempnam(sys_get_temp_dir(), 'tb-update-pref-');
        $status = tempnam(sys_get_temp_dir(), 'tb-update-status-');
        try {
            file_put_contents($preferences, '{}');
            config(['development.appliance_mode' => true, 'appliance.update_preferences' => $preferences, 'appliance.update_status' => $status]);
            Http::preventStrayRequests();
            $this->get('/bench')->assertRedirect('/onboarding');

            $this->step('access', ['access' => 'open', 'password' => 'discarded-input']);
            $this->post('/onboarding/site', ['revision' => 'new', 'site_name' => 'Stale operator', 'timezone' => 'UTC'])->assertConflict();
            $this->step('site', ['site_name' => 'Garage', 'timezone' => 'America/Chicago']);
            $this->from('/onboarding')->post('/onboarding/network', ['revision' => $this->revision(), 'miner_scope' => '192.0.2.0/28'])
                ->assertSessionHasErrors('network_reviewed');
            $this->step('network', ['miner_scope' => '192.0.2.0/28', 'network_reviewed' => '1']);
            $this->step('slots', ['slot_names' => "Position 1\nPosition 2"]);
            $this->step('profile', ['profile_version' => 'preset:MegaMiner', 'target_firmware' => 'stock']);
            $this->step('printer', ['printer_name' => 'Bench printer', 'uri' => 'ipp://192.0.2.10:631/ipp/print', 'printer_reviewed' => '1']);
            $this->from('/onboarding')->post('/onboarding/updates', ['revision' => $this->revision(), 'automatic' => '1'])
                ->assertSessionHasErrors('update_reviewed');
            $this->step('updates', ['automatic' => '1', 'update_reviewed' => '1']);
            $this->from('/onboarding')->post('/onboarding/review', ['revision' => $this->revision()])->assertSessionHasErrors('reviewed');

            $setup = app(OperatorSetup::class);
            $updates = app(DevelopmentUpdatePreferences::class);
            self::assertNull($setup->control()->value('miner_scope'));
            self::assertFalse($updates->automatic());
            self::assertSame(0, DB::table('sites')->count());
            self::assertSame(0, DB::table('printers')->count());
            self::assertStringNotContainsString('discarded-input', $setup->control()->value('setup_draft'));
            $this->get('/bench')->assertRedirect('/onboarding');
            $this->step('review', ['reviewed' => '1'], '/bench');

            self::assertNotNull($setup->control()->value('setup_completed_at'));
            self::assertNull($setup->control()->value('setup_draft'));
            self::assertSame('stock', $setup->control()->value('target_firmware'));
            self::assertSame('192.0.2.0/28', $setup->control()->value('miner_scope'));
            self::assertSame(DB::table('printers')->sole()->id, $setup->control()->value('bench_printer_id'));
            self::assertSame(DB::table('profiles')->join('profile_versions', 'profile_versions.profile_id', '=', 'profiles.id')->where('profiles.name', 'MegaMiner')->value('profile_versions.id'), DB::table('sites')->sole()->profile_version_id);
            self::assertSame(2, DB::table('bench_slots')->count());
            self::assertSame(0, DB::table('discovery_runs')->count());
            self::assertSame(0, DB::table('print_jobs')->count());
            self::assertTrue($updates->automatic());
            Http::assertNothingSent();
            $this->post('/onboarding/reset', ['revision' => 'new'])->assertNotFound();
            $this->get('/onboarding')->assertNotFound();
            $this->get('/onboarding/update')->assertNotFound();

            $first = str_repeat('a', 40);
            $second = str_repeat('b', 40);
            file_put_contents($status, json_encode(['post_update_pending' => $first]));
            $this->get('/bench')->assertRedirect('/onboarding/update');
            $this->get('/onboarding/update')->assertOk()->assertSee($first);
            file_put_contents($status, json_encode(['post_update_pending' => $second]));
            $this->post('/onboarding/update', ['revision' => $first, 'reviewed' => '1'])->assertRedirect('/bench');
            $this->get('/bench')->assertRedirect('/onboarding/update');
            $this->get('/onboarding/update')->assertSee($second);
            $this->post('/onboarding/update', ['revision' => $second, 'reviewed' => '1'])->assertRedirect('/bench');
            self::assertNull($updates->postUpdateRevision());
            $this->get('/onboarding/update')->assertNotFound();
            $this->get('/bench')->assertOk()->assertDontSee('Open access gives anyone');
        } finally {
            unlink($preferences);
            unlink($status);
        }
    }

    /** @param array<string, string> $input */
    private function step(string $step, array $input, string $next = '/onboarding'): void
    {
        $this->from('/onboarding')->post('/onboarding/'.$step, $input + ['revision' => $this->revision()])
            ->assertSessionHasNoErrors()->assertRedirect($next);
    }

    private function revision(): string
    {
        $setup = app(OperatorSetup::class);

        return $setup->draft($setup->control()->first())['revision'];
    }
}
