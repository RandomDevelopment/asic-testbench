<?php

namespace App\Application;

use App\Domain\DestinationPolicy;
use App\Domain\DestinationPurpose;
use Illuminate\Support\Facades\Gate;
use Illuminate\Support\Facades\Validator;
use Illuminate\Validation\ValidationException;
use InvalidArgumentException;
use RuntimeException;

class ApplianceBenchConfig
{
    public const array DEFAULT_DENIED_NETWORKS = ['127.0.0.0/8', '169.254.0.0/16', '172.30.88.0/24'];

    private const int MAX_BYTES = 16384;

    public function available(): bool
    {
        $path = $this->path();

        return config('development.appliance_mode') === true
            && $path !== ''
            && is_file($path)
            && ! is_link($path)
            && is_writable($path);
    }

    /** @return array{bench_network: string, denied_networks: list<string>, password_configured: bool, pool_secret_refs: list<string>} */
    public function status(): array
    {
        if (! $this->available()) {
            return [
                'bench_network' => '',
                'denied_networks' => [],
                'password_configured' => false,
                'pool_secret_refs' => [],
            ];
        }
        $data = $this->read();
        $refs = [];
        if (is_array($data['pool_secrets'] ?? null)) {
            foreach ($data['pool_secrets'] as $ref => $val) {
                if (is_string($ref) && is_string($val) && $val !== '') {
                    $refs[] = $ref;
                }
            }
            sort($refs);
        }

        return [
            'bench_network' => is_string($data['bench_network'] ?? null) ? $data['bench_network'] : '',
            'denied_networks' => $this->stringList($data['denied_networks'] ?? null),
            'password_configured' => is_string($data['password'] ?? null) && $data['password'] !== '',
            'pool_secret_refs' => $refs,
        ];
    }

    /** @param array<string, mixed> $input */
    public function save(array $input): void
    {
        Gate::authorize('administrative-configuration');
        abort_unless($this->available(), 404);

        $validated = Validator::make($input, [
            'bench_network' => 'nullable|string|max:64',
            'denied_networks' => 'required|string|max:1024',
            'vnish_password' => 'nullable|string|max:255',
            'clear_vnish_password' => 'nullable|boolean',
            'pool_secret_ref' => 'nullable|required_with:pool_secret_value|string|regex:/^pool:[A-Za-z0-9._-]{1,100}$/D',
            'pool_secret_value' => 'nullable|required_with:pool_secret_ref|string|max:255',
            'remove_pool_secret_ref' => 'nullable|string|regex:/^pool:[A-Za-z0-9._-]{1,100}$/D',
        ])->validate();

        $benchNetwork = trim((string) ($validated['bench_network'] ?? ''));
        if ($benchNetwork !== '') {
            $benchNetwork = $this->normalizeIpv4Cidr($benchNetwork, 'bench_network');
        }
        $deniedNetworks = $this->parseDeniedNetworks((string) $validated['denied_networks']);

        $this->mutate(function (array $data) use ($validated, $benchNetwork, $deniedNetworks): array {
            if ($benchNetwork === '') {
                unset($data['bench_network']);
            } else {
                $data['bench_network'] = $benchNetwork;
            }
            $data['denied_networks'] = $deniedNetworks;

            if (! empty($validated['clear_vnish_password'])) {
                unset($data['password']);
            } elseif (is_string($validated['vnish_password'] ?? null) && $validated['vnish_password'] !== '') {
                $data['password'] = $validated['vnish_password'];
            }

            $poolSecrets = [];
            if (is_array($data['pool_secrets'] ?? null)) {
                foreach ($data['pool_secrets'] as $ref => $val) {
                    if (is_string($ref) && is_string($val) && $val !== '') {
                        $poolSecrets[$ref] = $val;
                    }
                }
            }
            if (is_string($validated['remove_pool_secret_ref'] ?? null) && $validated['remove_pool_secret_ref'] !== '') {
                unset($poolSecrets[$validated['remove_pool_secret_ref']]);
            }
            if (is_string($validated['pool_secret_ref'] ?? null) && $validated['pool_secret_ref'] !== '') {
                $poolSecrets[$validated['pool_secret_ref']] = (string) $validated['pool_secret_value'];
            }
            if (count($poolSecrets) > 32) {
                throw ValidationException::withMessages(['pool_secret_ref' => 'At most 32 pool secrets can be stored.']);
            }
            if ($poolSecrets === []) {
                unset($data['pool_secrets']);
            } else {
                $data['pool_secrets'] = $poolSecrets;
            }

            return $data;
        });
    }

    public function syncFromMinerScope(?string $scope): void
    {
        if (! $this->available() || $scope === null) {
            return;
        }
        $trimmed = trim($scope);
        if ($trimmed === '' || str_contains($trimmed, '-') || str_contains($trimmed, ':')) {
            return;
        }
        if (filter_var($trimmed, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) !== false) {
            $trimmed .= '/32';
        }
        try {
            new DestinationPolicy([[
                'purpose' => DestinationPurpose::MinerRead,
                'host' => null,
                'networks' => [$trimmed],
                'scheme' => 'http',
                'port' => 80,
                'timeout_ms' => 3500,
                'max_response_bytes' => 262144,
            ]]);
        } catch (InvalidArgumentException) {
            return;
        }

        $this->mutate(function (array $data) use ($trimmed): array {
            $data['bench_network'] = $trimmed;
            if ($this->stringList($data['denied_networks'] ?? null) === []) {
                $data['denied_networks'] = self::DEFAULT_DENIED_NETWORKS;
            }

            return $data;
        });
    }

    private function normalizeIpv4Cidr(string $value, string $field): string
    {
        if (str_contains($value, ':')) {
            throw ValidationException::withMessages([$field => 'Enter a single IPv4 address or IPv4 CIDR subnet.']);
        }
        if (filter_var($value, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) !== false) {
            $value .= '/32';
        }
        try {
            new DestinationPolicy([[
                'purpose' => DestinationPurpose::MinerRead,
                'host' => null,
                'networks' => [$value],
                'scheme' => 'http',
                'port' => 80,
                'timeout_ms' => 3500,
                'max_response_bytes' => 262144,
            ]]);
        } catch (InvalidArgumentException) {
            throw ValidationException::withMessages([$field => 'Enter a valid IPv4 address or canonical CIDR subnet.']);
        }

        return $value;
    }

    /** @return list<string> */
    private function parseDeniedNetworks(string $raw): array
    {
        $networks = array_values(array_filter(array_map('trim', explode(',', $raw)), static fn (string $v): bool => $v !== ''));
        if ($networks === [] || count($networks) > 32) {
            throw ValidationException::withMessages(['denied_networks' => 'Enter between 1 and 32 CIDR exclusions separated by commas.']);
        }
        try {
            new DestinationPolicy([], $networks);
        } catch (InvalidArgumentException) {
            throw ValidationException::withMessages(['denied_networks' => 'Enter valid canonical CIDR exclusions separated by commas.']);
        }

        return $networks;
    }

    private function path(): string
    {
        return (string) config('appliance.bench_config', '');
    }

    /** @return array<string, mixed> */
    private function read(): array
    {
        $path = $this->path();
        $meta = @lstat($path);
        if ($meta === false || ($meta['mode'] & 0170000) !== 0100000 || $meta['size'] > self::MAX_BYTES) {
            return [];
        }
        $stream = @fopen($path, 'rb');
        if ($stream === false) {
            return [];
        }
        try {
            if (! flock($stream, LOCK_SH)) {
                return [];
            }
            $handleMeta = fstat($stream);
            if ($handleMeta === false || $handleMeta['dev'] !== $meta['dev'] || $handleMeta['ino'] !== $meta['ino']
                || ($handleMeta['mode'] & 0170000) !== 0100000) {
                return [];
            }
            $raw = stream_get_contents($stream, self::MAX_BYTES + 1);
            if (! is_string($raw) || strlen($raw) > self::MAX_BYTES) {
                return [];
            }
            $decoded = json_decode($raw, true);

            return is_array($decoded) ? $decoded : [];
        } finally {
            fclose($stream);
        }
    }

    /** @param callable(array<string, mixed>): array<string, mixed> $transform */
    private function mutate(callable $transform): void
    {
        $path = $this->path();
        $meta = @lstat($path);
        if ($meta === false || ($meta['mode'] & 0170000) !== 0100000 || $meta['size'] > self::MAX_BYTES) {
            throw new RuntimeException('Could not verify bench configuration file.');
        }
        $stream = @fopen($path, 'r+');
        if ($stream === false) {
            throw new RuntimeException('Could not open bench configuration.');
        }
        try {
            if (! flock($stream, LOCK_EX)) {
                throw new RuntimeException('Could not lock bench configuration.');
            }
            $handleMeta = fstat($stream);
            if ($handleMeta === false || $handleMeta['dev'] !== $meta['dev'] || $handleMeta['ino'] !== $meta['ino']
                || ($handleMeta['mode'] & 0170000) !== 0100000) {
                throw new RuntimeException('Bench configuration file changed unexpectedly.');
            }
            $raw = stream_get_contents($stream, self::MAX_BYTES + 1);
            if (! is_string($raw) || strlen($raw) > self::MAX_BYTES) {
                throw new RuntimeException('Bench configuration exceeds size limit.');
            }
            $existing = trim($raw) === '' ? [] : json_decode($raw, true);
            $updated = $transform(is_array($existing) ? $existing : []);
            $encoded = json_encode($updated, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES);
            if (strlen($encoded) > self::MAX_BYTES) {
                throw ValidationException::withMessages(['pool_secret_ref' => 'Bench configuration exceeds the 16 KiB size limit.']);
            }
            if (! rewind($stream) || ! ftruncate($stream, 0) || fwrite($stream, $encoded) !== strlen($encoded)
                || ! fflush($stream) || ! fsync($stream)) {
                throw new RuntimeException('Could not save bench configuration.');
            }
        } finally {
            fclose($stream);
        }
    }

    /** @return list<string> */
    private function stringList(mixed $items): array
    {
        if (! is_array($items)) {
            return [];
        }
        $result = [];
        foreach ($items as $item) {
            if (! is_string($item)) {
                continue;
            }
            $trimmed = trim($item);
            if ($trimmed !== '') {
                $result[] = $trimmed;
            }
        }

        return $result;
    }
}
