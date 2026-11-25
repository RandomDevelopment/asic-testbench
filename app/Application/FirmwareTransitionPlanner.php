<?php

namespace App\Application;

use App\Domain\CanonicalJson;
use App\Domain\FirmwareClassifier;
use App\Domain\FirmwareTarget;
use App\Domain\WorkflowFailure;
use App\Infrastructure\MinerAgent\FirmwareIdentity;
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
        foreach (['vnish-info' => 'vnish', 'bitmain-system-info' => 'stock', 'braiins' => 'braiins', 'luxos' => 'luxos'] as $format => $expectedFamily) {
            $read = $reads[$format] ?? null;
            if (! is_array($read) || ! is_array($read['evidence'] ?? null)) {
                continue;
            }
            $raw = CanonicalJson::encode((object) $read['evidence']);
            $classification = FirmwareClassifier::parse($raw, [
                'ref' => "firmware-plans/$run/$format",
                'sha256' => hash('sha256', $raw),
                'source_class' => 'live-read',
                'parser_version' => FirmwareIdentity::PARSER,
            ], in_array($format, ['braiins', 'luxos'], true) ? 'asicrs' : $format);
            Log::info('Firmware planning identity read', [
                'run_id' => $run, 'format' => $format, 'elapsed_ms' => $read['elapsed_ms'] ?? null,
                'family' => $classification['family'], 'confidence' => $classification['confidence'], 'observed_at' => $read['observed_at'] ?? null,
                'evidence_sha256' => $classification['evidence']['sha256'],
            ]);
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
            return $result + ['message' => 'Current firmware could not be confirmed by the live identity reads.'];
        }
        $model = self::model($identity['model']);
        $source = $identity['family'] === 'vnish'
            ? ($identity['distributor'] === 'megaminer' ? FirmwareTarget::MegaMiner->value : 'other-vnish')
            : $identity['family'];
        $result = array_replace($result, ['model' => $model, 'source' => $source, 'version' => $identity['version']]);

        if ($target === FirmwareTarget::Leave || ($model !== null && $source === $target->value && $target !== FirmwareTarget::MegaMiner)) {
            return ['status' => 'keep', 'message' => 'Keep the installed firmware. Apply and verify the approved settings and pools before testing.'] + $result;
        }
        if ($model === null) {
            return $result + ['message' => 'A supported exact miner model could not be confirmed.'];
        }
        $map = CanonicalJson::decode(file_get_contents(config_path('firmware-transitions.json')));
        $path = $map[$model][$source.':'.$target->value] ?? null;
        if ($path === null) {
            return $result + ['message' => 'There is no documented transition for this source and target.'];
        }
        $result['status'] = $path['status'];
        $result['path'] = $path;
        if ($path['status'] !== 'verified') {
            return $result + ['message' => $path['procedure']];
        }
        $board = self::board($identity['control_board']);
        if ($board === null) {
            return $result + ['message' => 'The procedure is documented. Confirm the control board before selecting a package. Planning stopped.'];
        }
        $requiredSource = $model === 'Antminer S21' || $source === 'stock' ? 'stock' : 'vnish';
        try {
            $package = app(FirmwareCatalog::class)->latestMegaMinerPackage($model, $board, $requiredSource);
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

        return $result + ['message' => 'This run stopped after planning. The procedure requires further preflight before execution.'];
    }

    public static function model(?string $value): ?string
    {
        return match (strtolower($value ?? '')) {
            'antminer s21', 's21' => 'Antminer S21',
            'antminer s19j pro', 'antminer s19jpro', 's19j pro', 's19jpro' => 'Antminer S19j Pro',
            'antminer s21 pro', 'antminer s21pro', 's21 pro', 's21pro' => 'Antminer S21 Pro',
            'antminer s19', 's19', 'antminer s19 pro', 's19 pro', 's19pro',
            'antminer s19j', 's19j', 'antminer s19k pro', 's19k pro', 's19kpro',
            'antminer s19 xp', 's19 xp', 's19xp' => 'Antminer S19 family',
            default => null,
        };
    }

    public static function board(?string $value): ?string
    {
        return match (strtolower($value ?? '')) {
            'aml', 'amlogic' => 'aml',
            'bb', 'beaglebone' => 'bb',
            'xil', 'xilinx' => 'xil',
            'cv', 'cvitek' => 'cv',
            'stm', 'stmicro' => 'stm',
            default => null,
        };
    }
}
