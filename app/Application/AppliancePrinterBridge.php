<?php

namespace App\Application;

use App\Domain\DestinationPolicy;
use App\Domain\DestinationPurpose;
use App\Infrastructure\Printing\DirectIpp;
use App\Models\User;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Gate;
use Illuminate\Support\Facades\Validator;
use Illuminate\Validation\ValidationException;
use RuntimeException;
use Throwable;

class AppliancePrinterBridge
{
    private const int MAX_BYTES = 4096;

    public function available(): bool
    {
        $path = $this->queuePath();

        return config('development.appliance_mode') === true
            && $path !== ''
            && is_file($path)
            && ! is_link($path)
            && is_writable($path);
    }

    /** @return array{state: string, queue: ?string, target_uri: ?string, updated_at: ?int, error: ?string} */
    public function status(): array
    {
        $empty = ['state' => 'unconfigured', 'queue' => null, 'target_uri' => null, 'updated_at' => null, 'error' => null];
        if (! $this->available()) {
            return $empty;
        }
        $queued = $this->readJson($this->queuePath());
        $status = $this->readJson((string) config('appliance.printer_bridge_status', ''));

        $queuedName = is_string($queued['queue'] ?? null) ? $queued['queue'] : null;
        $queuedTarget = is_string($queued['target_uri'] ?? null) ? $queued['target_uri'] : null;
        $statusName = is_string($status['queue'] ?? null) ? $status['queue'] : null;
        $statusTarget = is_string($status['target_uri'] ?? null) ? $status['target_uri'] : null;

        if ($queuedName !== null && $queuedTarget !== null && ($statusName !== $queuedName || $statusTarget !== $queuedTarget)) {
            return [
                'state' => 'pending',
                'queue' => $queuedName,
                'target_uri' => $queuedTarget,
                'updated_at' => null,
                'error' => null,
            ];
        }

        return [
            'state' => is_string($status['state'] ?? null) ? $status['state'] : 'unconfigured',
            'queue' => $statusName ?? $queuedName,
            'target_uri' => $statusTarget ?? $queuedTarget,
            'updated_at' => is_int($status['updated_at'] ?? null) ? $status['updated_at'] : null,
            'error' => is_string($status['error'] ?? null) ? $status['error'] : null,
        ];
    }

    public function configure(User $actor, string $displayName, string $queue, string $targetUri): string
    {
        Gate::forUser($actor)->authorize('administrative-configuration');
        abort_unless($this->available(), 404);
        if (! DirectIpp::enabled()) {
            throw ValidationException::withMessages(['bridgeTargetUri' => 'Live printing and reviewed network exclusions must be enabled before configuring the CUPS bridge.']);
        }

        $validated = Validator::make([
            'bridgeName' => trim($displayName),
            'bridgeQueue' => trim($queue),
            'bridgeTargetUri' => trim($targetUri),
        ], [
            'bridgeName' => 'required|string|max:255',
            'bridgeQueue' => ['required', 'string', 'regex:/^[A-Za-z0-9_-]{1,64}$/D'],
            'bridgeTargetUri' => 'required|string|max:1024',
        ])->validate();

        $this->validateTargetUri($validated['bridgeTargetUri']);
        $this->writeQueue([
            'queue' => $validated['bridgeQueue'],
            'target_uri' => $validated['bridgeTargetUri'],
        ]);

        $gateway = (string) config('appliance.printer_bridge_gateway', '172.30.88.1');
        $cupsUri = 'ipp://'.$gateway.':631/printers/'.$validated['bridgeQueue'];
        $existing = DB::table('printers')
            ->where('backend', 'direct_ipp')
            ->where('name', $validated['bridgeName'])
            ->where('uri', $cupsUri)
            ->whereNull('credential_ref')
            ->value('id');

        if (is_string($existing) && $existing !== '') {
            return $existing;
        }

        return app(Printing::class)->configure($actor, [
            'name' => $validated['bridgeName'],
            'backend' => 'direct_ipp',
            'uri' => $cupsUri,
            'credential_ref' => null,
            'replay_scenario' => 'ready',
        ]);
    }

    private function validateTargetUri(string $uri): void
    {
        if (preg_match('#\A(ipp|ipps)://([0-9]{1,3}(?:\.[0-9]{1,3}){3}):([1-9][0-9]{0,4})(/[A-Za-z0-9._~/-]{0,511})?\z#D', $uri, $parts) !== 1) {
            throw ValidationException::withMessages(['bridgeTargetUri' => 'Enter a literal IPv4 ipp:// or ipps:// URI with explicit port and path.']);
        }
        $address = $parts[2];
        $port = (int) $parts[3];
        $path = $parts[4] ?? '';
        if ($path === '' || in_array('..', explode('/', $path), true)
            || filter_var($address, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) === false
            || inet_ntop((string) inet_pton($address)) !== $address) {
            throw ValidationException::withMessages(['bridgeTargetUri' => 'Enter a literal IPv4 ipp:// or ipps:// URI with explicit port and path.']);
        }
        try {
            $configuredDeniedNetworks = config('printing.denied_networks', []);
            $deniedNetworks = array_values(array_unique([
                ...array_values(array_filter(is_array($configuredDeniedNetworks) ? $configuredDeniedNetworks : [], is_string(...))),
                '172.30.88.0/24',
            ]));
            $configuredDeniedHosts = config('printing.denied_hosts', []);
            $deniedHosts = array_values(array_filter(is_array($configuredDeniedHosts) ? $configuredDeniedHosts : [], is_string(...)));
            $policy = new DestinationPolicy([[
                'purpose' => DestinationPurpose::Printing,
                'host' => $address,
                'networks' => [$address.'/32'],
                'scheme' => $parts[1],
                'port' => $port,
                'timeout_ms' => 5000,
                'max_response_bytes' => 65536,
            ]], $deniedNetworks, $deniedHosts);
            $policy->admit(DestinationPurpose::Printing, $uri, [$address], 0, 5000);
        } catch (Throwable) {
            throw ValidationException::withMessages(['bridgeTargetUri' => 'Enter an allowed LAN IPv4 IPP-Everywhere printer URI outside denied networks and bridge subnets.']);
        }
    }

    private function queuePath(): string
    {
        return (string) config('appliance.printer_bridge', '');
    }

    /** @return array<string, mixed> */
    private function readJson(string $path): array
    {
        if ($path === '') {
            return [];
        }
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

    /** @param array{queue: string, target_uri: string} $payload */
    private function writeQueue(array $payload): void
    {
        $path = $this->queuePath();
        $meta = @lstat($path);
        if ($meta === false || ($meta['mode'] & 0170000) !== 0100000 || $meta['size'] > self::MAX_BYTES) {
            throw new RuntimeException('Could not verify printer bridge configuration file.');
        }
        $stream = @fopen($path, 'r+');
        if ($stream === false) {
            throw new RuntimeException('Could not open printer bridge configuration.');
        }
        try {
            if (! flock($stream, LOCK_EX)) {
                throw new RuntimeException('Could not lock printer bridge configuration.');
            }
            $handleMeta = fstat($stream);
            if ($handleMeta === false || $handleMeta['dev'] !== $meta['dev'] || $handleMeta['ino'] !== $meta['ino']
                || ($handleMeta['mode'] & 0170000) !== 0100000) {
                throw new RuntimeException('Printer bridge configuration file changed unexpectedly.');
            }
            $encoded = json_encode($payload, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES)."\n";
            if (! rewind($stream) || ! ftruncate($stream, 0) || fwrite($stream, $encoded) !== strlen($encoded)
                || ! fflush($stream) || ! fsync($stream)) {
                throw new RuntimeException('Could not save printer bridge configuration.');
            }
        } finally {
            fclose($stream);
        }
    }
}
