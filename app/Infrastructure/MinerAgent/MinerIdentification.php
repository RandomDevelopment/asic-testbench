<?php

namespace App\Infrastructure\MinerAgent;

use App\Domain\CanonicalJson;
use App\Domain\DestinationDenied;
use App\Domain\StockFirmwareDetection;
use RuntimeException;

final class MinerIdentification
{
    public function __construct(private MinerHttpClient $http) {}

    /** @return array<string,mixed> */
    public function identify(string $address, int $deadline, string $vnishPassword): array
    {
        $errors = [];
        $probe = function (string $endpoint, ?array $body = null, int $port = 80, ?array $digest = null) use ($address, $deadline, &$errors): ?array {
            try {
                return $this->http->request($address, $deadline, $endpoint, $body, port: $port, digest: $digest);
            } catch (DestinationDenied $failure) {
                throw $failure;
            } catch (RuntimeException $failure) {
                $errors[$endpoint] = $failure->getMessage();

                return null;
            }
        };
        $info = $probe('info');
        if (self::isVnish($info ?? [])) {
            return $this->vnish($address, $deadline, $vnishPassword);
        }
        $stock = $probe('/cgi-bin/get_system_info.cgi', digest: VnishBenchConfig::stockCredentials());
        if ($stock !== null && ($identity = $this->stock($address, $stock)) !== null) {
            return $identity;
        }
        if (($errors['info'] ?? null) === 'auth_failed') {
            if (self::isVnishChallenge($probe('auth-check') ?? [])) {
                return $this->vnish($address, $deadline, $vnishPassword);
            }
        }

        $braiins = $probe('/api/v1/version/');
        $semver = $braiins !== null && array_all(['major', 'minor', 'patch'], fn (string $part) => is_int($braiins[$part] ?? null) && $braiins[$part] >= 0)
            ? $braiins['major'].'.'.$braiins['minor'].'.'.$braiins['patch'] : null;
        if ($braiins !== null && ($semver !== null || is_string($braiins['bos']['version'] ?? null) ||
            in_array(strtolower(VnishReadback::identifier($braiins['firmware_family'] ?? null) ?? ''), ['braiins', 'braiins os'], true))) {
            return $this->other($address, 'Braiins OS', $braiins['model'] ?? null, $braiins['bos']['version'] ?? $braiins['firmware_version'] ?? $braiins['version'] ?? $semver, $braiins['serial'] ?? null);
        }
        $lux = $probe('/api', ['command' => 'version'], port: 8080);
        $version = $lux['VERSION'][0] ?? [];
        if (strcasecmp(VnishReadback::identifier($version['Description'] ?? null) ?? '', 'LuxOS') === 0) {
            return $this->other($address, 'LuxOS', $version['Type'] ?? null, $version['LUXOS'] ?? $version['CGMiner'] ?? null, $version['Serial'] ?? null);
        }
        if (in_array('auth_failed', $errors, true)) {
            throw new RuntimeException('auth_failed');
        }
        if (count($errors) === 4 && array_values(array_unique($errors)) === ['miner_unavailable']) {
            throw new RuntimeException('unreachable');
        }

        throw new RuntimeException('unknown_firmware');
    }

    public function unlock(string $address, int $deadline, string $password): string
    {
        $token = $this->http->request($address, $deadline, 'unlock', ['pw' => $password === '' ? 'admin' : $password])['token'] ?? null;
        if (! is_string($token) || ! preg_match('~^[A-Za-z0-9._\~+/-]{1,2048}={0,2}$~D', $token)) {
            throw new RuntimeException('auth_failed');
        }

        return $token;
    }

    /** @param array<string,mixed> $reply */
    public static function isVnishChallenge(array $reply): bool
    {
        return array_keys($reply) === ['unlock_timeout'] &&
            ($reply['unlock_timeout'] === null || (is_int($reply['unlock_timeout']) && $reply['unlock_timeout'] >= 0));
    }

    /** @param array<string,mixed> $info */
    public static function benchVnish(array $info): bool
    {
        return self::isVnish($info) && strtolower(VnishReadback::identifier($info['build_name'] ?? null) ?? '') === 'megaminer' &&
            VnishReadback::model($info['model'] ?? null) !== null;
    }

    /** @param array<string,mixed> $info */
    private static function isVnish(array $info): bool
    {
        return strtolower(VnishReadback::identifier($info['fw_name'] ?? null) ?? '') === 'vnish';
    }

    /** @return array<string,mixed> */
    private function vnish(string $address, int $deadline, string $password): array
    {
        $token = $this->unlock($address, $deadline, $password);
        $info = $this->http->request($address, $deadline, 'info', token: $token);
        if (! self::isVnish($info) || VnishReadback::identifier($info['model'] ?? null) === null ||
            VnishReadback::identifier($info['fw_version'] ?? null) === null || VnishReadback::identifier($info['build_name'] ?? null) === null) {
            throw new RuntimeException('unknown_firmware');
        }
        $model = self::benchVnish($info) ? $this->http->request($address, $deadline, 'model', token: $token) : [];

        return VnishReadback::identity($address, $info, $model);
    }

    /** @param array<string,mixed> $data
     * @return array<string,mixed>|null
     */
    private function stock(string $address, array $data): ?array
    {
        $label = VnishReadback::identifier($data['minertype'] ?? null);
        $version = VnishReadback::identifier($data['system_filesystem_version'] ?? $data['system_kernel_version'] ?? null);
        $mac = VnishReadback::mac($data['macaddr'] ?? null);
        if ($label === null || preg_match('/^(?:bitmain )?antminer [a-z0-9]/i', $label) !== 1 || $version === null || $mac === null) {
            return null;
        }
        $data['minertype'] = preg_replace('/^bitmain /i', '', $label);
        $classification = StockFirmwareDetection::inspect(CanonicalJson::encode($data), 'bitmain-system-info');
        if ($classification['confidence'] === 'conflicting' || $classification['warnings'] !== [] ||
            in_array('aftermarket_label', $classification['signatures'], true) ||
            preg_match('/vnish|braiins|luxos|megaminer/i', $version)) {
            return null;
        }
        foreach (['make', 'fw_name', 'firmware_family'] as $field) {
            $claim = $classification['fields'][$field]['value'];
            if ($claim !== null && ! in_array(strtolower($claim), $field === 'make' ? ['bitmain'] : ['stock', 'bitmain', 'bitmain stock'], true)) {
                return null;
            }
        }

        return $this->other($address, 'Bitmain stock', $label, $version, $data['serial_no'] ?? $data['serialno'] ?? $data['serinum'] ?? $data['serial'] ?? null) +
            ['mac' => $mac, 'board' => VnishReadback::identifier($data['platform'] ?? null)];
    }

    /** @return array<string,mixed> */
    private function other(string $address, string $family, mixed $model, mixed $version, mixed $serial): array
    {
        return ['address' => $address, 'supported' => false, 'label' => VnishReadback::identifier($model),
            'family' => $family, 'brand' => null, 'version' => VnishReadback::identifier($version),
            'model' => VnishReadback::model($model), 'serial' => VnishReadback::serial($serial)];
    }
}
