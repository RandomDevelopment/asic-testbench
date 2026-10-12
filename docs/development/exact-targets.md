# Exact-target replay mutations

Issue #36 adds `exact-target-1.0` manifests for one reviewed target and one explicitly approved typed action. The implementation writes synthetic state only. The existing `safety-mutation` permission remains denied, and no HTTP mutation endpoint, network transport, vendor CLI, or live adapter is added.

`ExactTargets::plan` requires workflow approval and the separate `replay-mutation` permission. It builds the target from the run's retained chassis/controller, current reviewed identity and location, immutable source observation, and valid paired fencing leases. The manifest records the workflow/version, site/slot, miner/chassis/controller IDs, expected MAC/model/serial/controller evidence, exact IP, source firmware, action, encrypted-payload digest, optional immutable destination metadata, approving actor, capability/mode, both fences, expiry, and a lowercase UUIDv4 idempotency key. Planning rejects uppercase keys and other UUID versions. Unknown sticker rating is unrelated to target identity and does not block planning.

The document uses canonical JSON and a purpose-separated HMAC derived from the existing application key. The signed document contains its own ID, preventing relocation to another manifest row. Rows and payloads are immutable; payloads use Laravel encryption so workers and credential references never enter manifest or evidence documents. Application-key rotation invalidates old signatures and encrypted payloads. Review any pending action before rotating that key.

Each approved action creates an immutable manifest. The workflow retains its first manifest reference; later approved actions append manifests without rewriting that reference or an earlier result. A repeated key returns the same plan only for identical workflow, actor, action, destination, and payload digest. It never extends expiry. Each manifest lasts thirty seconds; execution has a deadline of at most ten seconds, capped by the scheduler's original remaining budget.

The existing issue #16 read-only client gains an explicitly selected `1.1` profile. Its default `1.0` fixture interface and six operations remain unchanged. Version `1.1` accepts exactly one workflow ULID and only `observation` or `runtime_status`. It adds source firmware/location and redacted configuration digests. Its synthetic read artifacts contain the actual canonical response data and hash, correlation ID, operation, parser version, and recording time. A cached response predating the request, wrong version, invalid target, mismatched hash, wrong correlation, malformed values, timeout, or cancellation fails closed. The original replay HTTP service rejects this opt-in profile; only the in-process targeted synthetic adapter implements it.

Execution records an attempt before reading. Identity comparisons hold the registry lock, and the final comparison and verified result commit under that lock. It checks signature, current authorization, frozen workflow version, current chassis/controller/identity/location, expiry, and both fences. It performs fresh read-only preflight through that versioned client, compares every expected field, and repeats the guarded checks immediately before the typed write. The synthetic adapter validates the signed document and payload digest again, rechecks ownership and identity under the paired lease guard, and records its effect atomically by manifest ID.

The action registry supports complete pool replacement, one allowlisted boolean settings field, resume, and pause. Pool URLs and workers have bounded structured validation; literal passwords and arbitrary keys are rejected. Pool data is encrypted, and readback compares keyed configuration digests. Settings preserve a valid `false`. Firmware manifests define an immutable destination reference, version, content hash, provenance class, and matching model. Execution remains unsupported until issue #30 provides a reviewed driver. Destination metadata alone does not prove firmware compatibility or artifact verification; issues #33 and #37 own those checks.

Command acknowledgement does not establish success. Fresh post-operation identity and runtime/configuration readback must prove the intended state. Preflight failures are blocked without an effect. Failures after invocation, cancellation after a command, mismatched readback, or an interrupted attempt remain unknown. Existing results return without repeating the command. Running or unknown attempts block planning and execution for the same miner, chassis, or canonical MAC across retained workflows. Recovery requires explicit reconciliation by the downstream operation owner; no blind retry or force-clear endpoint exists.

The scheduler accepts a manifest reference only for its own workflow and matching operation. A new scheduled action cannot reuse a terminal manifest result as fresh verification. Synthetic identity refresh follows changed reviewed evidence while preserving runtime and configuration. Replanning unchanged reviewed evidence preserves an observed identity mismatch. It preserves blocked error classifications and records verified synthetic commands without advancing the workflow's test stage or declaring PASS, safety completion, or hardware compatibility. The downstream workflow/evaluation/final-pause issues own those decisions. Reporting or printing is not required to execute an independently authorized terminal-pause action.

Tests were committed first as `f8ed6d8`. Supplemental PHP 8.4 tests failed with exit 2 for the missing manifest class and unsupported targeted read version. Canonical tests cover exact match, duplicate and concurrent execution, IP change with retained identity, replaced/swapped controllers, expired plans and leases, changed workflow versions, revoked authorization, malformed/stale evidence, cancellation, acknowledgement without state change, post-readback mismatch, complete pool replacement, boolean settings, worker redaction, and scheduler integration.

```sh
./scripts/testing/run.sh unit --filter 'TargetManifestTest|MinerAgentContractTest'
./scripts/testing/run.sh database --filter ExactTargetTest
./scripts/testing/run.sh test
./scripts/testing/run.sh browser
./scripts/testing/run.sh format
./scripts/testing/run.sh analyse
./scripts/testing/run.sh policy
./scripts/ci/run.sh full
```

All observations and effects are explicitly synthetic and use isolated disposable MariaDB. No miner, LAN, firmware tool, printer, host, or fleet administration is involved. Preserve target manifests, terminal attempts, raw read artifacts, evidence hashes, and fencing counters during recovery. Do not roll back these migrations while workers can execute.

Public planning requires lowercase UUIDv4 idempotency keys, matching the signed manifest schema. Each new accepted replay plan refreshes identity while retaining runtime and configuration evidence. Scheduler callbacks enforce the original attempt deadline. A new scheduled action cannot treat a historical terminal manifest result as fresh verification. Targeted identity reads accept the domain identifier grammar, including colons, while the original read contract retains its existing schema.
