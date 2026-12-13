# ASIC Testbench

An operator at a two-slot bench needs to know which physical miner was tested, why it passed or failed, which report belongs to it and whether it is safe to disconnect. The operator should be able to answer those questions after a browser refresh, a worker restart or a power loss.

## First useful release

Use the [approved physical workflow](docs/operations/current-workflow.md) for acceptance. Start with two S21 miners already on approved VNish firmware. Demonstrate discovery, identification, a repeat test, a startup failure, a complete 30-minute measurement and a restart during a run. A second operator should be able to match each issued sheet to the right chassis and explain any unresolved stop or print job.

The [live bench guide](docs/operations/megaminer-bench.md) describes supported operations and the operator's choice to keep mining after a completed test. The [feature plan](FEATURES.md) separates release goals from later work.

## Decisions that need an operator

- A controller swap can change electronic identifiers without changing the chassis. Resolve conflicting evidence before authorizing a write. An IP address locates a device. It cannot prove identity.
- A sticker rating and an owner are physical or business facts. Never infer either from performance, pool names or firmware branding. Missing facts can remain unknown at intake. Record who supplied a correction and why.
- Distinguish a miner fault from a test that lacked reliable evidence. A paused miner can look like a failed board. A location light tells the operator which unit to inspect and says nothing about its health.
- Give unresolved safety actions priority over new work. The operator needs to know which unit may still be drawing power even when a report or printer fails.

## Release decisions

[Accepted decisions](docs/adr/index.md) define the architecture. The [threat model](docs/architecture/threat-model.md) maps risks to controls, tests and gaps. The [development appliance](docs/development/automatic-updates.md) and [signed releases](docs/development/releases.md) have separate trust and recovery policies.

Before claiming support for a live firmware transition, review the [model and path](docs/firmware-transitions.md), vendor licensing, recovery procedure and [hardware evidence](docs/operations/hardware-in-the-loop.md) for that exact board and build. Do not substitute another vendor's image when a requested build is missing. A replay can prove how the software handles a response. Physical validation must establish how the device behaves.
