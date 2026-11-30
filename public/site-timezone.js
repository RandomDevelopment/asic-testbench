document.addEventListener('alpine:init', () => {
    function formatZone(timeZone, timeZoneName) {
        try {
            return new Intl.DateTimeFormat('en', { timeZone, timeZoneName });
        } catch (error) {
            if (!(error instanceof RangeError)) throw error;
            // The appliance's timezone database can be newer than the browser's.
            return null;
        }
    }

    Alpine.data('siteTimezone', (detectBrowser, error) => ({
        zones: [],
        matches: [],
        browserDefault: 'UTC',
        query: '',
        editing: false,
        open: false,
        active: -1,
        error,

        init() {
            this.zones = Array.from(this.$refs.selection.options, option => ({ id: option.value }));
            if (detectBrowser) {
                const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
                if (this.zones.some(zone => zone.id === detected)) {
                    this.browserDefault = detected;
                } else if (detected) {
                    const alias = formatZone(detected)?.resolvedOptions().timeZone;
                    const match = alias && this.zones.find(zone => formatZone(zone.id)?.resolvedOptions().timeZone === alias);
                    this.browserDefault = match?.id ?? 'UTC';
                }
            }

            const selection = this.$refs.selection;
            selection.value = selection.hasAttribute('data-detect') ? this.browserDefault : selection.value;
            this.query = selection.value;
        },

        changeSite(option) {
            if (option.value) this.$refs.siteName.value = option.dataset.name;
            const timezone = option.value ? option.dataset.timezone : this.browserDefault;
            this.choose(this.zones.some(zone => zone.id === timezone) ? timezone : 'UTC');
        },

        search(query) {
            this.query = query;
            this.editing = query !== this.$refs.selection.value;
            this.error = '';
            this.$refs.field.setCustomValidity(this.editing ? 'Choose a timezone from the list.' : '');
            this.show();
        },

        show() {
            this.open = true;
            this.active = -1;
            const term = this.editing ? this.query.trim().replaceAll('_', ' ').toLowerCase() : '';
            for (const zone of this.zones) {
                if (zone.label !== undefined) continue;
                const format = formatZone(zone.id, 'longGeneric') ?? formatZone(zone.id, 'long');
                zone.label = format?.formatToParts().find(part => part.type === 'timeZoneName')?.value ?? '';
            }
            this.matches = this.zones.filter(zone => `${zone.id.replaceAll('_', ' ')} ${zone.label}`.toLowerCase().includes(term));
            if (term) {
                const exactLabel = zone => zone.label.toLowerCase().replace(/(?: standard| daylight)? time$/, '') === term;
                this.matches.sort((left, right) => Number(exactLabel(right)) - Number(exactLabel(left)));
            }
        },

        move(direction) {
            if (!this.open) this.show();
            if (!this.matches.length) return;
            this.active = this.active < 0 && direction < 0
                ? this.matches.length - 1
                : Math.min(this.matches.length - 1, Math.max(0, this.active + direction));
            this.$nextTick(() => document.getElementById(`timezone-option-${this.active}`)?.scrollIntoView({ block: 'nearest' }));
        },

        confirm(event) {
            if (event.isComposing || !this.open || this.active < 0) return;
            event.preventDefault();
            this.choose(this.matches[this.active].id);
        },

        restore(event) {
            if (event.isComposing || (!this.open && !this.editing)) return;
            event.preventDefault();
            this.choose(this.$refs.selection.value);
        },

        choose(timezone) {
            this.$refs.selection.value = timezone;
            this.query = timezone;
            this.editing = false;
            this.error = '';
            this.$refs.field.setCustomValidity('');
            this.close();
        },

        close() {
            this.open = false;
            this.active = -1;
        },
    }));
});
