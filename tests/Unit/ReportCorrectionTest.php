<?php

namespace Tests\Unit;

use App\Domain\CanonicalJson;
use App\Domain\ReportCorrection;
use App\Domain\TextReport;
use PHPUnit\Framework\TestCase;
use Tests\Support\ReportFixtures;

class ReportCorrectionTest extends TestCase
{
    use ReportFixtures;

    /** @return array<string, mixed> */
    private function attribution(int $version): array
    {
        return ['report_id' => '01K0000000000000000000000'.$version, 'issued_at' => '2026-10-15T06:00:00.123Z', 'actor' => ['id' => 1, 'name' => 'Synthetic operator'], 'reason' => 'Inspected physical chassis label.', 'source' => ['ref' => 'report-corrections/01K0000000000000000000000'.$version, 'sha256' => str_repeat('a', 64)]];
    }

    public function test_multiple_corrections_copy_the_frozen_result_and_preserve_original_bytes(): void
    {
        $original = $this->reportData('FAIL');
        $originalBytes = TextReport::render($original, 'customer');
        $a = ReportCorrection::apply($original, ['sticker_hashrate_ths' => 200], $this->attribution(2));
        $b = ReportCorrection::apply($a, ['owner' => 'Synthetic corrected owner'], $this->attribution(3));
        $this->assertSame($originalBytes, TextReport::render($original, 'customer'));
        foreach (['evaluation', 'profile', 'components', 'identity', 'run', 'firmware', 'configuration', 'safety', 'print', 'internal'] as $field) {
            $this->assertSame(CanonicalJson::encode($original[$field]), CanonicalJson::encode($b[$field]));
        }
        $this->assertSame($original['evidence'], array_slice($b['evidence'], 0, count($original['evidence'])));
        $this->assertSame($a['report_id'], $b['supersedes_id']);
        $this->assertSame(3, $b['version']);
        $this->assertSame(['owner'], $b['change']['fields']);
        $this->assertSame('Synthetic operator', $b['change']['actor']['name']);
    }

    public function test_nonphysical_fields_empty_reasons_and_noop_edits_are_rejected(): void
    {
        foreach (['outcome', 'evidence', 'threshold', 'empty_reason', 'noop', 'invalid_rating'] as $case) {
            $changes = ['sticker_hashrate_ths' => 200];
            $attribution = $this->attribution(2);
            if (in_array($case, ['outcome', 'evidence', 'threshold'], true)) {
                $changes = [$case => 'tampered'];
            } elseif ($case === 'empty_reason') {
                $attribution['reason'] = ' ';
            } elseif ($case === 'noop') {
                $changes = ['owner' => 'Synthetic owner'];
            } else {
                $changes['sticker_hashrate_ths'] = -1;
            }
            try {
                ReportCorrection::apply($this->reportData(), $changes, $attribution);
                $this->fail('Invalid correction accepted: '.$case);
            } catch (\InvalidArgumentException) {
                $this->addToAssertionCount(1);
            }
        }
    }
}
