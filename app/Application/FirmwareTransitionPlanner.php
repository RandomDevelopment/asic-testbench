<?php

namespace App\Application;

use App\Domain\CanonicalJson;
use App\Domain\FirmwareClassifier;
use App\Domain\FirmwareTarget;
use App\Domain\WorkflowFailure;
use App\Infrastructure\MinerAgent\S21Observation;
use Illuminate\Support\Facades\Log;

final class FirmwareTransitionPlanner
{
    /**
     * @param  array<string, mixed>  $reads
     * @return array<string, mixed>
     */
    public function plan(string $run, FirmwareTarget $target, array $reads): array
    {
        $confirmed = [];
        $families = [];
        $conflict = false;
        $identityGap = null;
        foreach (['vnish-info' => 'vnish', 'bitmain-system-info' => 'stock', 'braiins' => 'braiins', 'luxos' => 'luxos'] as $format => $expectedFamily) {
            $read = $reads[$format] ?? null;
            $raw = $read['evidence'] ?? null;
            $classification = is_string($raw) ? FirmwareClassifier::parse($raw, [
                'ref' => "firmware-plans/$run/$format",
                'sha256' => hash('sha256', $raw),
                'source_class' => 'live-read',
                'parser_version' => S21Observation::FIRMWARE_PARSER,
            ], in_array($format, ['braiins', 'luxos'], true) ? 'asicrs' : $format) : null;
            Log::info('Firmware planning identity read', [
                'run_id' => $run, 'format' => $format, 'elapsed_ms' => $read['elapsed_ms'] ?? null,
                'family' => $classification['family'] ?? null, 'confidence' => $classification['confidence'] ?? 'unknown',
                'observed_at' => $read['observed_at'] ?? null, 'http_status' => $read['status'] ?? null,
                'evidence_sha256' => $classification['evidence']['sha256'] ?? null,
            ]);
            if ($format === 'bitmain-system-info' && ($read['status'] ?? null) === 401) {
                $identityGap = 'Bitmain system information requires authentication. The live planning reader has no Bitmain credentials.';
            } elseif (in_array($format, ['braiins', 'luxos'], true) && $classification !== null && $classification['confidence'] === 'unknown') {
                $identityGap ??= 'A vendor identity endpoint returned an unverified response shape. Firmware removal is refused.';
            }
            if ($classification === null) {
                continue;
            }
            $conflict = $conflict || $classification['confidence'] === 'conflicting'
                || ($classification['family'] !== null && $classification['family'] !== $expectedFamily);
            if ($classification['family'] !== null) {
                $families[] = $classification['family'];
            }
            if ($classification['confidence'] === 'confirmed') {
                $confirmed[] = $classification;
            }
        }

        $result = ['status' => 'refused', 'model' => null, 'source' => null, 'version' => null];
        if ($conflict || count(array_unique($families)) > 1 || count($confirmed) > 1) {
            return $result + ['message' => 'Firmware identity responses conflict or identify more than one source.'];
        }
        $identity = $confirmed[0] ?? null;
        if ($identity === null) {
            return $result + ['message' => $identityGap ?? 'Current firmware could not be confirmed by the live identity reads.'];
        }
        $model = self::model($identity['model']);
        $source = $identity['family'] === 'vnish'
            ? ($identity['distributor'] === 'megaminer' ? FirmwareTarget::MegaMiner->value : 'other-vnish')
            : $identity['family'];
        $result = array_replace($result, ['model' => $model, 'source' => $source, 'version' => $identity['version']]);

        if ($model === null) {
            return $result + ['message' => 'A supported exact miner model could not be confirmed.'];
        }
        if ($target === FirmwareTarget::Leave || ($source === $target->value && $target !== FirmwareTarget::MegaMiner)) {
            return ['status' => 'keep', 'message' => 'Keep the installed firmware. Apply and verify the approved settings and pools before testing.'] + $result;
        }
        $map = CanonicalJson::decode(file_get_contents(config_path('firmware-transitions.json')));
        $path = $map[$model][$source.':'.$target->value] ?? null;
        if ($path === null) {
            return $result + ['message' => 'There is no documented transition for this source and target.'];
        }
        $result['path'] = $path;
        if ($path['status'] !== 'verified') {
            return ['status' => $path['status'], 'message' => $path['procedure']] + $result;
        }
        $board = self::board($identity['control_board']);
        if ($board === null) {
            return $result + ['message' => 'The procedure is documented. Confirm the control board before selecting a package. Planning stopped.'];
        }
        try {
            $package = app(FirmwareCatalog::class)->latestMegaMinerInstallPackage($model, $board);
        } catch (WorkflowFailure) {
            return $result + ['message' => 'The latest compatible MegaMiner package failed integrity checks or has competing hashes. Planning stopped.'];
        }
        if ($package === null) {
            return $result + ['message' => 'No compatible exact MegaMiner package is available in the private catalog. Planning stopped.'];
        }
        $result['package'] = $package;
        if ($source === $target->value && $identity['version'] === $package['version']) {
            unset($result['path']);

            return ['status' => 'keep', 'message' => 'The exact target firmware is already installed. Apply and verify the approved settings and pools before testing.'] + $result;
        }

        if ($source === $target->value && version_compare($identity['version'], $package['version'], '>')) {
            return $result + ['message' => 'The installed MegaMiner release is newer than the latest compatible catalog release. Start does not plan an automatic downgrade.'];
        }
        if ($model === 'Antminer S19j Pro' && $source !== 'stock') {
            return $result + ['message' => 'The target release is selected. The update requires a separate NAND archive whose package role the catalog cannot verify. Planning stopped.'];
        }

        return ['status' => 'planned', 'message' => 'This run stopped after planning. The procedure requires further preflight before execution.'] + $result;
    }

    public static function model(?string $value): ?string
    {
        return match (str_replace([' ', '-', '_'], '', strtolower($value ?? ''))) {
            'antminers21', 's21' => 'Antminer S21',
            'antminers19jpro', 's19jpro' => 'Antminer S19j Pro',
            'antminers21pro', 's21pro' => 'Antminer S21 Pro',
            'antminers19', 's19', 'antminers19pro', 's19pro',
            'antminers19j', 's19j', 'antminers19kpro', 's19kpro',
            'antminers19xp', 's19xp' => 'Antminer S19 family',
            default => null,
        };
    }

    public static function board(?string $value): ?string
    {
        return match (strtolower($value ?? '')) {
            'aml', 'amlogic' => 'aml',
            'bb', 'beaglebone', 'beagleboneblack' => 'bb',
            'xil', 'xilinx' => 'xil',
            'cv', 'cvitek' => 'cv',
            'stm', 'stmicro', 'stm32' => 'stm',
            default => null,
        };
    }
}
