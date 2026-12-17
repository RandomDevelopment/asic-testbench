<div class="profile-editor">
    <h2>Profiles</h2>
    <p>Profiles hold test settings for a site. Each saved change creates a new version.</p>

    <div class="profile-feedback">
    @if($errors->any())<div role="alert"><ul>@foreach($errors->all() as $error)<li>{{ $error }}</li>@endforeach</ul></div>@endif
    @if(session('status'))<p role="status">{{ session('status') }}</p>@endif
    </div>
    <p wire:loading role="status">Loading profiles...</p>

    <section class="profile-section" aria-labelledby="profile-open-heading">
        <h3 id="profile-open-heading">Open a profile version</h3>
        <p>Choose a version to view or edit its settings.</p>
        <div class="profile-actions">
            <div>
                <label for="profile-version">Profile version</label>
                <select id="profile-version" wire:model="version"><option value="">Select a version</option>@foreach($versions as $item)<option value="{{ $item->id }}">{{ $item->name }} version {{ $item->version }}</option>@endforeach</select>
            </div>
            <button wire:click="loadVersion" wire:loading.attr="disabled">View version</button>
        </div>
        @can('administrative-configuration')<p>Need a starting point? <button wire:click="installDefaults" wire:loading.attr="disabled">Install defaults</button></p>@endcan
    </section>

    <section class="profile-section" aria-labelledby="profile-settings-heading">
        <h3 id="profile-settings-heading">Review settings</h3>
        <p>Settings are stored as JSON. Do not include passwords or other secrets.</p>
        <label for="profile-document">Non-secret configuration JSON</label>
        <textarea id="profile-document" wire:model="configuration" rows="16" spellcheck="false" @cannot('administrative-configuration') readonly @endcannot></textarea>
        @can('administrative-configuration')
            <p>Saving creates a new version; existing versions stay unchanged.</p>
            <button wire:click="save" wire:loading.attr="disabled">Save new version</button>
        @endcan
    </section>

    @can('administrative-configuration')
    <section class="profile-section" aria-labelledby="profile-site-heading">
        <h3 id="profile-site-heading">Choose a profile for a site</h3>
        <p>Select the profile version above, then choose the site that should use it. This does not operate hardware.</p>
        <div class="profile-actions">
            <div><label for="site">Site</label><select id="site" wire:model="site"><option value="">Select a site</option>@foreach($sites as $item)<option value="{{ $item->id }}">{{ $item->name }}</option>@endforeach</select></div>
            <button wire:click="selectProfile" wire:loading.attr="disabled">Select for site</button>
        </div>
    </section>

    <section class="profile-section" aria-labelledby="profile-clone-heading">
        <h3 id="profile-clone-heading">Copy a profile</h3>
        <p>Open a version above, then give the copy a new name. The copy includes any edits in the settings box.</p>
        <div class="profile-actions">
            <div><x-field name="name" label="Clone name" wire:model="name" /></div>
            <button wire:click="cloneProfile" wire:loading.attr="disabled">Clone profile</button>
        </div>
    </section>
    @endcan
</div>

@push('styles')
<style>
    .profile-editor { max-width: 64rem; }
    .profile-feedback:not(:empty) { position: sticky; top: 0; z-index: 0; max-height: 30vh; overflow-y: auto; background: white; }
    .profile-actions > div { max-width: 100%; }
    .profile-editor :is(button, input, select, textarea):focus-visible { position: relative; z-index: 1; }
    #expired-session { z-index: 2; }
    .profile-section { border-top: 1px solid #ccd2d8; padding: .5rem 0 1.25rem; }
    .profile-section h3 { margin-bottom: .25rem; }
    .profile-section p { margin: .5rem 0 1rem; }
    .profile-actions { display: flex; flex-wrap: wrap; align-items: end; gap: .5rem; }
    .profile-editor textarea { display: block; width: 100%; box-sizing: border-box; font: .875rem/1.5 monospace; padding: .75rem; }
</style>
@endpush
