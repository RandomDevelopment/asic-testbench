(() => {
    const discovery = document.querySelector('[data-printer-discovery]');
    if (!discovery) return;

    const form = discovery.closest('form');
    const choices = discovery.querySelector('select');
    const rescan = discovery.querySelector('button');
    const status = discovery.querySelector('[role="status"]');
    const savedPrinter = form.elements.namedItem('printer_id');
    const nameField = form.elements.namedItem('printer_name');
    const uriField = form.elements.namedItem('uri');
    const credential = form.elements.namedItem('credential_ref');
    const reviewed = form.elements.namedItem('printer_reviewed');
    let printers = [];
    let selected;

    function setPrinter(name, uri) {
        nameField.value = name;
        uriField.value = uri;
        credential.value = '';
        reviewed.checked = false;
    }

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
                if (uri === selected?.uri) choices.value = String(index);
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
        if (choices.value === '') {
            if (selected && nameField.value === selected.name && uriField.value === selected.uri) {
                setPrinter('', '');
            }
            selected = undefined;
            return;
        }
        selected = printers[choices.value];
        if (savedPrinter) savedPrinter.value = '';
        setPrinter(selected.name, selected.uri);
        document.querySelector('#manual-printer').open = true;
    });
    savedPrinter?.addEventListener('change', () => {
        if (!savedPrinter.value) return;
        choices.value = '';
        selected = undefined;
        setPrinter('', '');
    });
    rescan.addEventListener('click', scan);
    discovery.hidden = false;
    scan();
})();
