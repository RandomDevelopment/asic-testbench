@props(['saved'])
@php
    $timezones = DateTimeZone::listIdentifiers();
    $previous = old('timezone', $saved);
    $selected = in_array($previous, $timezones, true) ? $previous : $saved;
    $detect = ! in_array($selected, $timezones, true);
@endphp
<div x-show="false">
    <label for="timezone-native">Site timezone</label>
    <select id="timezone-native" name="timezone" required x-ref="selection" aria-describedby="timezone-error"
        @error('timezone') aria-invalid="true" @enderror @if($detect) data-detect @endif>
        @foreach($timezones as $zone)
            <option value="{{ $zone }}" @selected($zone === ($detect ? 'UTC' : $selected))>{{ $zone }}</option>
        @endforeach
    </select>
</div>
<div class="timezone-picker" x-cloak>
    <label for="timezone-search">Site timezone</label>
    <input id="timezone-search" type="text" role="combobox" autocomplete="off" autocapitalize="off" spellcheck="false"
        aria-autocomplete="list" aria-controls="timezone-options" aria-describedby="timezone-hint timezone-error"
        x-ref="field" x-bind:value="query" x-bind:aria-expanded="(open && matches.length > 0).toString()" x-bind:aria-invalid="Boolean(error).toString()"
        x-bind:aria-activedescendant="open && active >= 0 ? 'timezone-option-' + active : null"
        x-on:focus="if (!editing) $el.select()" x-on:click="if (!open && !editing) $el.select(); show()"
        x-on:input="search($event.target.value)" x-on:blur="close()" x-on:invalid="error = $event.target.validationMessage"
        x-on:keydown.arrow-down.prevent="move(1)" x-on:keydown.arrow-up.prevent="move(-1)"
        x-on:keydown.enter="confirm($event)" x-on:keydown.escape="restore($event)" x-bind:required="true">
    <div class="timezone-results">
        <ul id="timezone-options" role="listbox" aria-label="Matching timezones" x-show="open && matches.length">
            <template x-for="(zone, index) in matches" :key="zone.id">
                <li role="option" x-bind:id="'timezone-option-' + index" x-bind:aria-selected="(active === index).toString()"
                    x-on:mousedown.prevent x-on:click="choose(zone.id)">
                    <span x-text="zone.id"></span>
                    <small x-show="zone.label" x-text="zone.label"></small>
                </li>
            </template>
        </ul>
        <div class="timezone-empty" role="status" x-text="open && ! matches.length ? 'No matching timezones.' : ''"></div>
    </div>
    <small id="timezone-hint">Search by city, timezone name, or IANA identifier, then select a match.</small>
</div>
<span id="timezone-error" x-text="error">@error('timezone'){{ $message }}@enderror</span>
<script src="{{ asset('site-timezone.js') }}"></script>
