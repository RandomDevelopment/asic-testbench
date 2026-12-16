# ASIC Testbench

ASIC Testbench is a Linux virtual appliance for testing ASIC miners and tracking test results. The current release is a development build.

## Who

The bench helps MegaMiner technicians match a physical miner to its test history and check how it performs after a repair. Other shops can configure their own site, network and bench slots.

Timed tests support Antminer S21, S19 Pro and S19j Pro miners already running MegaMiner VNish. The bench can identify stock Bitmain firmware, but it stops before testing because it cannot install VNish.

## How

### Download the OVA

Open [Development downloads](https://github.com/RandomDevelopment/asic-testbench-public/releases/tag/development). Choose the highest sequence number with both an AMD64 `.ova` and its matching `.ova.sha256`. Save both files in the same directory.

In that directory, replace the example filename with yours. VirtualBox imports the appliance only if the checksum passes.

```sh
ova='asic-testbench-VERSION-SEQUENCE-COMMIT-amd64.ova'
sha256sum -c "$ova.sha256" && VBoxManage import "$ova"
```

### Set up the bench

1. Before first boot, [check the VirtualBox network settings](docs/development/mvp.md#import-the-appliance). Use a trusted LAN. With open access, anyone who can reach the appliance can change settings and view results.
2. Start the VM. When the console says **Service: ready to browse**, open the URL it shows.
3. Follow the [setup guide](docs/development/operator-setup.md) to choose access protection, name the slots and review the miner network. Timed tests require a MegaMiner profile with three pools.
4. Get separate authorization before working with live hardware. Follow the [MegaMiner bench guide](docs/operations/megaminer-bench.md) to select a miner and confirm its physical slot.
5. Starting a test replaces the miner's pools with the three bench pools. The bench verifies them before warm-up and keeps them by default after a completed test. To request restoration, choose **Restore pre-test pools** before clicking **Start**.
6. Check the closeout result before returning the miner to service. The bench attempts restoration only after a full test without a critical fault. A cancellation can leave the bench pools in place.

For help, see [first-boot troubleshooting](docs/development/mvp.md#first-boot-troubleshooting) or [support](SUPPORT.md).

<details>
<summary>For contributors</summary>

See [Contributing](CONTRIBUTING.md), [Docker Compose setup](docs/development/mvp.md#run-the-browser-application) and the [security policy](SECURITY.md).

### Local execution

Run `./scripts/ci/run.sh fast` for a quick check or `./scripts/ci/run.sh full` for the full suite. See the [CI guide](docs/development/ci-fleet.md) for individual tasks and the [merge checks](docs/development/ci-gate.md) for required evidence.

The current `main` deployment contract requests `docker-ci` alone in the `trusted-ci` pool through existing `rd-delivery-config` authorization and `trusted-private-ci` selected-repository access. Manual dispatch requires separate operator approval.

### Rollback

To undo an integration merge, run `git revert -m 1 <integration-merge-commit>` against its first parent. Preserve catalog tables, private storage, manifests, attempts and evidence. Avoid destructive migration rollbacks.

</details>

## What

- **Identify the miner.** Select a scan result or enter an IPv4 address. The bench checks the miner's identity and looks up previous results.
- **Measure performance.** After warm-up, the bench measures hashrate for 30 minutes by default. To pass, the miner must complete the full interval without interruption or critical faults, with all three boards active and every reading at least 90% of the chassis sticker rating. If only the rating is missing, the result is `UNRATED`.
- **Check the final state.** By default, the bench asks the miner to stop and checks its response. You can configure mining to continue after a completed test.
- **Keep the evidence.** Open a report in [Bench](docs/operations/megaminer-bench.md), download the text report or JSON evidence, or [print an eligible test sheet](docs/development/printing.md). Live printing is off by default.

### Safety model

The bench requires two matching identity checks before a timed test. An identity conflict blocks the run. When stopping a miner, the bench checks both its reported state and zero hashrate. If either check fails, keep the slot assigned and inspect the miner in person.

Use synthetic data for bug reports. A report does not authorize [hardware testing](docs/operations/hardware-in-the-loop.md).

## What's upcoming

The [roadmap](ROADMAP.md) covers [firmware installation](docs/firmware-transitions.md), hardware compatibility checks and a signed stable release. Firmware changes still need an approved installer and verification on each supported model.

## Credits

Nick Foster and [Random Development](https://github.com/RandomDevelopment) developed ASIC Testbench around [MegaMiner's bench workflow](docs/operations/current-workflow.md). The application uses Laravel, Livewire and MariaDB. [ASIC.rs](docs/development/miner-agent.md) handles communication with miners.

The original source code is available under [The Unlicense](UNLICENSE). [Third-party software and firmware](THIRD_PARTY.md) retain their own licenses.
