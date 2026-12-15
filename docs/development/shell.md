# Operator shell

Use [bench setup](bench-setup.md) for slot assignment and [workflow intake](retest-intake.md) for repeat tests. A previous occupant's result cannot establish that the current miner has stopped. Review the assigned chassis and controller before acting.

For a correction, open **Reports > View versions** and check the [report history](../architecture/reporting.md#attributed-corrections-and-history). Use [printer history](printing.md) to distinguish an accepted job from a completed one.

If the server rejects a Livewire update because the page's session expired, the page pauses updates and shows **Reload page**. Copy any unsaved inputs before selecting it. On a password-protected appliance, sign in again if prompted. The scheduler continues collecting samples for active observations while the page waits for a reload.

When reporting a problem, hover over the build number in the footer for the full revision. See [container builds](containers.md) if it says **Build development**.

The discovery range defaults to the appliance's DHCP subnet when its supported lease is available. Operators can edit it before starting discovery. Status polling preserves edits; reloading the page recalculates the default. Without a usable lease, enter an IPv4 address, a CIDR subnet from /0 through /32, or an inclusive dash range. The /24 through /32 limit applies only to automatic DHCP inference. The replay sample remains available at `192.0.2.0/30`. See [discovery](discovery.md) for lease support and container configuration.

Run `./scripts/testing/run.sh browser` for the [operator journey](../../tests/Browser/shell.spec.cjs). The browser uses `http://web.test:8000` because Chromium upgrades `web` to HTTPS. Check the run's traces and JUnit results after a failure.
