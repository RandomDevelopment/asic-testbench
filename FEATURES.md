# Feature scope

The first release targets a single repair or resale bench. Its acceptance scenario is in the [product specification](PROJECT_SPEC.md). See the [roadmap](ROADMAP.md) for delivery history and the [bench guide](docs/operations/megaminer-bench.md) for current model support.

## Release priorities

1. Make a repeat test on an existing installation trustworthy before adding live firmware installation. Preserve earlier runs when an operator corrects a physical fact or replaces a controller.
2. Give the customer a readable result and the technician enough evidence to diagnose it. Keep printing and verified shutdown independent. See [reporting](docs/architecture/reporting.md).
3. Support the same [profiles](docs/architecture/configuration-profiles.md) in Compose and the appliance. A bridged VirtualBox appliance, signed stable and beta releases, backups and rollback are distribution goals. Track readiness in the [release program](docs/development/release-program.md).

## Later releases

Candidates include more S19 variants and manufacturers, LuxOS restoration, barcode intake, environmental sensors, smart-plug evidence, label printers, historical imports, roles, multiple sites, webhooks and a public API.

## Exclusions

The product does not manage farm profitability, proxy Stratum, hold cryptocurrency, or automatically flash discovered devices. Use vendor tools for supported transitions. Keep test verdicts reproducible without AI interpretation.
