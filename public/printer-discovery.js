(() => {
    const discovery = document.querySelector('[data-printer-discovery]');
    if (!discovery) return;

    const form = discovery.closest('form');
    const choices = discovery.querySelector('select');
    const rescan = discovery.querySelector('button');
    const status = discovery.querySelector('[role="status"]');
    const savedPrinter = form.elements.namedItem('printer_id');
    let printers = [];

    async function scan() {
        rescan.disabled = true;
        choices.disabled = true;
        choices.replaceChildren(new Option('Choose a printer', ''));
        status.textContent = 'Scanning for printers…';

        try {
            const response = await fetch(discovery.dataset.printerDiscovery, {
                method: 'POST',
                headers: {
                    Accept: 'application/json',
                    'X-CSRF-TOKEN': form.elements.namedItem('_token').value,
                },
            });
            if (!response.ok) {
                throw new Error(response.status === 429 ? 'Too many scans. Try again in a minute.' : 'The appliance could not complete the request.');
            }
            const result = await response.json();
            printers = result.printers;
            printers.forEach(({ name, model, uri }, index) => {
                choices.add(new Option(`${name} · ${model || 'Model unavailable'} · ${uri}`, index));
            });
            choices.disabled = printers.length === 0;
            if (result.error) {
                status.textContent = `${printers.length ? 'Scan incomplete' : 'Scan failed'}. ${result.error}`;
            } else {
                status.textContent = printers.length ? '' : 'No printers found.';
            }
        } catch (error) {
            status.textContent = `Scan failed. ${error.message}`;
        } finally {
            rescan.disabled = false;
        }
    }

    choices.addEventListener('change', () => {
        if (choices.value === '') return;
        const { name, uri } = printers[choices.value];
        if (savedPrinter) savedPrinter.value = '';
        form.elements.namedItem('printer_name').value = name;
        form.elements.namedItem('uri').value = uri;
        form.elements.namedItem('credential_ref').value = '';
        form.elements.namedItem('printer_reviewed').checked = false;
        document.querySelector('#manual-printer').open = true;
    });
    savedPrinter?.addEventListener('change', () => {
        if (!savedPrinter.value) return;
        choices.value = '';
        form.elements.namedItem('printer_name').value = '';
        form.elements.namedItem('uri').value = '';
        form.elements.namedItem('credential_ref').value = '';
        form.elements.namedItem('printer_reviewed').checked = false;
    });
    rescan.addEventListener('click', scan);
    discovery.hidden = false;
    scan();
})();
