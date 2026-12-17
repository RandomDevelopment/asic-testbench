<div wire:poll.3s>
    <h2>{{ $historyMac === null ? 'Bench' : 'Miner history · '.strtoupper($historyMac) }}</h2>
    <x-feedback />
    @if($historyMac !== null)
        <p><a href="{{ route('bench') }}">Back to Bench</a></p>
    @else
    @if($site)
        <p>{{ $site->name }} · {{ $site->timezone }}</p>
    @endif

    <section aria-labelledby="miner-discovery-heading" @if($discoveryDisabled === null) wire:init="discover" wire:poll.120s.visible="discover" @endif>
        <h3 id="miner-discovery-heading">Miner discovery</h3>
        @if($scope)<p>Reviewed miner network: {{ $scope }}.</p>@endif
        @if($discoveryDisabled !== null)
            <p role="status">Discovery is disabled. {{ $discoveryDisabled }}</p>
        @else
            @php($scanning = ($discoveryScan['deadline'] ?? null) !== null)
            <button type="button" wire:click="discover(true)" wire:loading.attr="disabled" wire:target="discover" @disabled($scanning)>Rescan</button>
            <div wire:key="bench-discovery-{{ $scanning ? 'pending' : 'result' }}" @if($scanning) wire:poll.2s.visible @endif>
                @if($scanning)
                    <p role="status">Scanning the reviewed miner network…</p>
                @elseif($discoveryScan === null)
                    <p role="status">Waiting to scan the reviewed network.</p>
                @else
                    @if($discoveryScan['at'] !== null)
                        @php($scannedAt = \Illuminate\Support\Carbon::createFromTimestamp($discoveryScan['at'], $site->timezone ?? 'UTC'))
                        <p>Last scanned <time datetime="{{ $scannedAt->toIso8601String() }}">{{ $scannedAt->format('Y-m-d H:i:s T') }}</time>.</p>
                    @endif
                    @if($discoveryScan['error'] !== null)
                        <p role="alert">Scan failed. {{ $discoveryScan['error'] }}</p>
                    @elseif(! in_array(true, array_column($discoveryScan['miners'], 'reachable'), true))
                        <p role="status">No miners found. Check that the miner is online and that the appliance can reach the miner LAN.</p>
                    @endif
                    @if($discoveryScan['miners'] !== [])
                        <ul>
                            @foreach($discoveryScan['miners'] as $miner)
                                <li wire:key="discovered-{{ $miner['address'] }}">
                                    @if(($miner['auth_required'] ?? false) && $miner['reachable'])
                                        <strong>{{ $miner['address'] }} · {{ $miner['firmware'] }}</strong> · Reachable<br>
                                        Discovery scans without credentials. Select the address below to identify the miner with Start.
                                        @php($previous = $previousIdentities[$miner['address']] ?? null)
                                        @if($previousMac = \App\Infrastructure\MinerAgent\VnishReadback::mac($previous->unit['mac'] ?? null))
                                            <br>The run that started at {{ $previous->started_at }} UTC at this address identified {{ \App\Domain\BenchTimeline::detected($previous->unit) }}.
                                            MAC <a href="{{ route('bench.miner', ['mac' => $previousMac]) }}">{{ strtoupper($previous->unit['mac']) }}</a>. Verify the current miner before starting.
                                        @endif
                                    @else
                                        <strong>{{ $miner['model'] }}</strong> · {{ $miner['firmware'] }} {{ $miner['version'] }}<br>
                                        {{ $miner['address'] }} · MAC
                                        @if($mac = \App\Infrastructure\MinerAgent\VnishReadback::mac($miner['mac'] ?? null))
                                            <a href="{{ route('bench.miner', ['mac' => $mac]) }}">{{ strtoupper($mac) }}</a>
                                        @else
                                            Unavailable
                                        @endif
                                        · Hostname {{ $miner['hostname'] ?? 'Unavailable' }}<br>
                                        @if($miner['reachable'])
                                            Reachable
                                            @unless(isset($miner['mac']) || isset($miner['serial'])) · Identity unavailable until Bench authenticates.@endunless
                                        @else
                                            Unreachable at last scan
                                        @endif
                                    @endif
                                </li>
                            @endforeach
                        </ul>
                    @endif
                @endif
            </div>
        @endif
    </section>

    <h3>Start a test</h3>
    <p>Timed tests require an Antminer S21, S19 Pro, or S19j Pro running MegaMiner VNish. Bench verifies the installed firmware and applies the bench pools and supported sensor settings before warm-up.</p>
    @unless($benchEnabled)
        <p role="status">Live bench controls are unavailable. @can('administrative-configuration')<a href="{{ route('operator-settings', ['step' => 'network']) }}">Network settings</a>.@endcan</p>
    @endunless
    @if($benchSlots->isEmpty())
        <p>Configure a physical bench slot before starting a test.</p>
    @endif
    <form wire:submit="start">
        @php($reachable = ($discoveryScan['deadline'] ?? null) === null ? array_filter($discoveryScan['miners'] ?? [], fn ($miner) => $miner['reachable']) : [])
        @if($reachable !== [])
            <p wire:key="scan-picker-{{ $discoveryScan['run'] }}">
                <label for="bench-discovered-miner">Discovered miner</label>
                <select id="bench-discovered-miner" wire:change="selectDiscovered($event.target.value, '{{ $discoveryScan['run'] }}')" wire:loading.attr="disabled" wire:target="selectDiscovered">
                    <option value="" disabled @selected($selectedAddress === null)>Choose a miner</option>
                    @foreach($reachable as $miner)
                        <option value="{{ $miner['address'] }}" @selected($selectedAddress === $miner['address'])>{{ $miner['address'] }} · {{ $miner['model'] }}</option>
                    @endforeach
                </select>
            </p>
        @endif
        <div class="bench-actions" x-on:keydown.enter="if ($event.target.matches('input')) $event.preventDefault()">
            <div>
                <label for="observation-address">Exact miner IPv4 address</label>
                <input id="observation-address" wire:model.live.blur="address" inputmode="decimal" maxlength="15" required>
                <small>You can enter the IPv4 address manually.</small>
            </div>
            <div>
                <label for="bench-slot">Physical bench slot</label>
                <select id="bench-slot" wire:model="slot" required>
                    <option value="">Select a slot</option>
                    @foreach($benchSlots as $id => $name)<option value="{{ $id }}">{{ $name }}</option>@endforeach
                </select>
            </div>
            <div>
                <label for="observation-minutes">Duration in minutes</label>
                <input id="observation-minutes" wire:model="minutes" type="number" min="30" max="1440" required>
            </div>
            <div>
                <label for="bench-rating">Sticker TH/s</label>
                <input id="bench-rating" wire:model="rating" type="number" min="0.01" max="10000" step="0.01" list="bench-sticker-ratings">
                <datalist id="bench-sticker-ratings">
                    @if($ratingModel === null || $ratingModel === 's21')
                        @foreach([188, 200] as $ths)<option value="{{ $ths }}" label="Antminer S21"></option>@endforeach
                    @endif
                    @if($ratingModel === null || $ratingModel === 's19pro')
                        @foreach([105, 110] as $ths)<option value="{{ $ths }}" label="Antminer S19 Pro"></option>@endforeach
                    @endif
                    @if($ratingModel === null || $ratingModel === 's19jpro')
                        @foreach([84, 88, 92, 96, 100, 104] as $ths)<option value="{{ $ths }}" label="Antminer S19j Pro"></option>@endforeach
                    @endif
                </datalist>
            </div>
            <div>
                <label for="bench-owner">Owner</label>
                <input id="bench-owner" wire:model="owner" maxlength="80" list="bench-recent-owners">
                <datalist id="bench-recent-owners">
                    @foreach($recentOwners as $recentOwner)<option value="{{ $recentOwner }}"></option>@endforeach
                </datalist>
            </div>
        </div>
        @if($printer && (! ($identityPreview['serial'] ?? $discoveredSerial) || $rating === '' || $owner === ''))
            <p>Printing requires the miner serial, sticker TH/s, and owner.</p>
        @endif
        <fieldset>
            <legend>Before the test</legend>
            <label for="bench-sensor-setting">Ignore broken sensors</label>
            <select id="bench-sensor-setting" wire:model="sensorSetting">
                <option value="default">Bench default</option>
                <option value="on">Enable</option>
                <option value="off">Disable</option>
            </select>
            <p>Available on MegaMiner VNish 1.3.3 and 1.3.6. Install MegaMiner VNish before using Bench.</p>
        </fieldset>
        <fieldset>
            <legend>After a completed test</legend>
            <label for="bench-pool-outcome">Pools</label>
            <select id="bench-pool-outcome" wire:model="poolOutcome">
                <option value="keep">Keep bench pools</option>
                <option value="restore">Restore pre-test pools</option>
                @if($poolProfiles->isNotEmpty())
                    <optgroup label="Pool profiles">
                        @foreach($poolProfiles as $profile)<option value="{{ $profile->id }}">{{ $profile->name }} v{{ $profile->version }}</option>@endforeach
                    </optgroup>
                @endif
            </select>
            @if($poolProfiles->isEmpty())
                <p>No pool profiles are available. Ask an administrator to publish a profile with three pools.</p>
            @else
                <p>Select a pool profile above to apply it after the test.</p>
            @endif
            <p>Each worker template must end in <code>@{{miner}}</code>, for example <code>delivery.@{{miner}}</code>. Bench supports only the <code>@{{miner}}</code> placeholder here.</p>
            @can('administrative-configuration')<p><a href="{{ route('profiles') }}">Manage profiles</a></p>@endcan
            <label for="bench-keep-mining">Mining</label>
            <select id="bench-keep-mining" wire:model="keepMining">
                <option value="site">Site default ({{ ($site->keep_mining_default ?? false) ? 'keep mining' : 'stop mining' }})</option>
                <option value="stop">Stop mining</option>
                <option value="keep">Keep mining</option>
            </select>
        </fieldset>
        <button type="submit" wire:loading.attr="disabled" wire:target="start,recall,address,selectDiscovered" @disabled(! $benchEnabled || $benchSlots->isEmpty())>Start</button>
        <button type="button" wire:click="recall" wire:loading.attr="disabled" wire:target="start,recall,address,selectDiscovered" @disabled(! $benchEnabled)>Read saved details</button>
        <span wire:loading wire:target="start,recall" role="status">Checking miner…</span>
        @if($identityPreview !== null)
            <p>{{ \App\Domain\BenchTimeline::detected($identityPreview) }}. Serial {{ $identityPreview['serial'] ?? 'unavailable' }}.</p>
        @elseif($discoveredSerial !== null)
            <p>Serial {{ $discoveredSerial }}.</p>
        @endif
    </form>
    @endif

    <h3>Runs and reports</h3>
    @if($printer && $printerAvailable)
        <p>Printer: {{ $printer }}.</p>
    @else
        <p>Printing is unavailable. @can('administrative-configuration')<a href="{{ route('operator-settings', ['step' => 'printer']) }}">Printer settings</a>.@endcan</p>
    @endif
    @forelse($runs as $run)
        <article wire:key="observation-{{ $run->id }}" class="bench-run">
            <h4>{{ $run->unit['label'] ?? $latest[$run->id]['data']['model'] ?? 'Miner' }} · {{ $run->address }}</h4>
            <p>Run <code>{{ $run->id }}</code>. Started {{ $run->started_at }} UTC.</p>
            @if($run->test !== null)
                @if($run->timeline !== [])
                    <ol aria-label="Run timeline">
                        @foreach($run->timeline as $step)
                            @php($label = \App\Domain\BenchTimeline::label($step['stage']))
                            <li @if($step['status'] === 'In progress') aria-current="step" @endif>
                                {{ $label }}. {{ $step['status'] }}.
                                @if(isset($step['started_at']))
                                    {{ number_format(max(0, ($step['finished_at'] ?? now()->getTimestampMs()) - $step['started_at']) / 1000, 1) }} s.
                                @endif
                                @if(isset($run->stage_progress[$step['stage']]))
                                    @php([$value, $max, $unit] = $run->stage_progress[$step['stage']])
                                    <progress aria-label="{{ $label }} progress" value="{{ min($value, $max) }}" max="{{ $max }}"></progress>
                                    <span>{{ $value }} of {{ $max }} {{ $unit }}.</span>
                                @elseif($step['status'] === 'In progress')
                                    <progress aria-label="{{ $label }} in progress"></progress>
                                @endif
                            </li>
                        @endforeach
                    </ol>
                @endif
                @if(isset($run->test['outcome']))
                    @php($unidentified = $run->test['outcome'] === 'UNSUPPORTED' && empty($run->unit['family']))
                    <p role="status">{{ $unidentified ? 'Identification incomplete' : $run->test['outcome'] }}.
                        @if(isset($run->test['error_code'])) <code>{{ $run->test['error_code'] }}</code>. @endif
                        @if($unidentified)
                            No firmware identity was recorded. Start a new run to retry identification.
                        @elseif(($run->test['reason'] ?? '') === 'Not supported yet.')
                            Detected {{ \App\Domain\BenchTimeline::detected($run->unit) }}.
                        @else
                            {{ $run->test['reason'] ?? '' }}
                        @endif
                    </p>
                @endif
                @if(! ($run->test['abort'] ?? false) && $run->state === 'active' && ! in_array($run->stage, ['pause', 'verify_stop'], true))
                    <button type="button" wire:click="stop('{{ $run->id }}')" wire:loading.attr="disabled">Stop test</button>
                @endif
                @if($run->unit !== null)
                    <p>Detected {{ \App\Domain\BenchTimeline::detected($run->unit) }}.
                        @if($run->history_mac !== null)
                            MAC @if($historyMac === null)<a href="{{ route('bench.miner', ['mac' => $run->history_mac]) }}">{{ strtoupper($run->history_mac) }}</a>@else{{ strtoupper($run->history_mac) }}@endif.
                        @endif
                        Serial {{ $run->unit['serial'] ?? 'unavailable' }}.
                    </p>
                @endif
                @if(isset($run->test['pool_closeout_error']))
                    <p role="alert">Bench could not finish the selected pool closeout. <code>{{ $run->test['pool_closeout_error'] }}</code>. Check the miner's pool settings.</p>
                @elseif($run->test['pool_closeout_verified'] ?? false)
                    <p>Bench verified the selected post-test pools.</p>
                @endif
                @if(($run->test['safety'] ?? null) === 'verified_stopped')
                    <p>Mining stopped. Readback confirmed zero hashrate.</p>
                @elseif(($run->test['safety'] ?? null) === 'left_running')
                    <p>Mining left running as requested.</p>
                @elseif(($run->test['safety'] ?? null) === 'no_effect')
                    <p>Bench made no changes to the miner.</p>
                @elseif($run->state === 'safety_attention')
                    <p role="alert">Safety attention required. Bench could not verify the miner stopped. Check the physical miner.</p>
                    @if(isset($run->test['safety_error_code']))
                        <p><code>{{ $run->test['safety_error_code'] }}</code>. {{ \App\Domain\BenchTimeline::failureReason($run->test['safety_error_code']) }}</p>
                    @endif
                    <button type="button" wire:click="verifyStopped('{{ $run->id }}')" wire:loading.attr="disabled">Verify stopped state</button>
                @endif
                @can('administrative-configuration')
                    <a href="{{ route('appliance.debug-logs', ['run' => $run->id]) }}">Download run debug log</a>
                @endcan
            @else
                <p>{{ $run->state === 'active' ? 'Read-only observation in progress.' : ($run->report_status ?? 'Read-only observation complete.') }}</p>
            @endif
            @if($reading = $latest[$run->id]['data'] ?? null)
                <p>Last reading {{ $latest[$run->id]['at'] }} UTC. Hashrate {{ $reading['hashrate_ths'] ?? 'unavailable' }} TH/s. Power {{ $reading['power_w'] ?? 'unavailable' }} W.</p>
            @endif
            @if($run->has_report)
                @can('report-export')
                    <a href="/observe/{{ $run->id }}/report?format=html">View report</a>
                    @if($job = $printJobs->get($run->id)?->first())
                        <p role="status">{{ $job->state === 'completed' ? 'Printed. The printer confirmed job completion.' : 'Print job '.$job->state.'. '.str_replace('_', ' ', $job->reason).'.' }}</p>
                    @elseif($printer && $printerAvailable && ($run->bench_slot_id === null || $run->print_ready))
                        <button type="button" wire:click="printReport('{{ $run->id }}')" wire:loading.attr="disabled" wire:target="printReport">Print</button>
                    @elseif($run->bench_slot_id !== null && ! $run->print_ready)
                        <p>Print unavailable. A completed result, confirmed closeout, serial, sticker TH/s, and owner are required.</p>
                    @endif
                    <details>
                        <summary>Exports</summary>
                        <a href="/observe/{{ $run->id }}/report?format=text">Download text report</a>
                        <a href="/observe/{{ $run->id }}/report">Download JSON evidence</a>
                    </details>
                @endcan
            @endif
        </article>
    @empty
        <p>No runs recorded.</p>
    @endforelse
    @if($historyMac !== null){{ $runs->links() }}@endif
</div>
