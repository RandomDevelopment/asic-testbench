<x-layouts.app title="Preview diagnostics">
    <h2>Preview diagnostics</h2>
    <p>{{ $manifest['included_run_count'] }} of {{ count($manifest['requested']['runs']) }} selected runs are available.</p>
    @if($manifest['requested']['from_utc_inclusive'] || $manifest['requested']['until_utc_exclusive'])
        <dl>
            <dt>From, inclusive</dt>
            <dd>{{ $manifest['requested']['from_utc_inclusive'] ? $manifest['requested']['from_utc_inclusive'].' UTC' : 'No lower bound' }}</dd>
            <dt>Until, exclusive</dt>
            <dd>{{ $manifest['requested']['until_utc_exclusive'] ? $manifest['requested']['until_utc_exclusive'].' UTC' : 'No upper bound' }}</dd>
        </dl>
    @endif
    <ul>
        @if(in_array('reports', $manifest['requested']['categories'], true))
            @php($reportCount = array_sum(array_column($manifest['included_scope'], 'report')))
            <li>{{ $reportCount }} {{ Str::plural('saved report summary', $reportCount) }}</li>
        @endif
        @if(in_array('samples', $manifest['requested']['categories'], true))
            @php($sampleCount = array_sum(array_column($manifest['included_scope'], 'samples')))
            <li>{{ $sampleCount }} {{ Str::plural('telemetry reading', $sampleCount) }}</li>
        @endif
        @if(in_array('logs', $manifest['requested']['categories'], true))
            @php($logCount = array_sum(array_column($manifest['included_scope'], 'logs')))
            @php($errorCount = array_sum(array_column($manifest['included_scope'], 'errors')))
            <li>{{ $logCount }} {{ Str::plural('run application log entry', $logCount) }} and {{ $errorCount }} {{ Str::plural('error', $errorCount) }}</li>
        @endif
        <li>Bundle manifest and component versions</li>
    </ul>
    @if($manifest['partial'])
        <p role="status">Some selected evidence is unavailable, outside the window, redacted, or over a collection limit. The manifest lists the omissions and collection failures.</p>
    @endif
    <p>The preview archive is {{ number_format($archiveBytes / 1024, 1) }} KiB. Download collects the same scope again, so results can change while a run is active.</p>
    <p>Identifiers are replaced within each archive. Timing, readings, and firmware details can still identify a run or miner. Review the archive before sharing it.</p>
    <p><a href="/observe/diagnostics?{{ $selection }}">Download diagnostics</a> · <a href="{{ route('observe') }}">Back to run selection</a></p>
</x-layouts.app>
