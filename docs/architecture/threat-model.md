# Current-state threat model

## Scope and status

This is the bounded documentation slice of [issue #60](https://github.com/RandomDevelopment/asic-testbench/issues/60),
reviewed against committed source `e78b590163fb82aa25925f75f77ab37a99115c58` on
2026-10-15. It covers the checked-in Compose layout and the planned appliance.
It is partial. Release-candidate review and validation of the implemented appliance
remain outstanding. It does not establish production safety, hardware compatibility,
deployment success, or release acceptance. No hardware or external network probes
were used to prepare it.

Parallel replay implementations now exist for timing/evaluation in
[#101](https://github.com/RandomDevelopment/asic-testbench/pull/101),
[#102](https://github.com/RandomDevelopment/asic-testbench/pull/102),
[#103](https://github.com/RandomDevelopment/asic-testbench/pull/103), and
[#104](https://github.com/RandomDevelopment/asic-testbench/pull/104), bench in
[#109](https://github.com/RandomDevelopment/asic-testbench/pull/109), firmware in
[#111](https://github.com/RandomDevelopment/asic-testbench/pull/111), safety in
[#112](https://github.com/RandomDevelopment/asic-testbench/pull/112), and reports in
[#113](https://github.com/RandomDevelopment/asic-testbench/pull/113),
[#115](https://github.com/RandomDevelopment/asic-testbench/pull/115),
[#116](https://github.com/RandomDevelopment/asic-testbench/pull/116), and
[#117](https://github.com/RandomDevelopment/asic-testbench/pull/117).
Absence statements and relative source links below describe the `e78b590` baseline;
implementation-gap statements in those PRs' linked documentation describe their
standalone branches. The final combined revision requires a refreshed threat review.
No canonical CI, release-candidate, appliance, hardware, vendor-tool, or real-print
acceptance is claimed.

The [project specification](../../PROJECT_SPEC.md), [feature plan](../../FEATURES.md),
[migration decisions](migration-decisions.md), and eleven accepted records in the
[ADR index](../adr/index.md) define the intended boundaries. An accepted ADR is a
requirement, not proof that its controls exist. Source and test links below describe
this baseline only. A listed test is a verification target, not a claim that it ran
for this document. The PR records actual commands, revisions, results, and omissions.

Three status terms apply throughout:

- Implemented means the committed software or configuration contains the control.
  It does not mean a deployed instance was inspected.
- Replay-only means the committed behavior uses synthetic state or approved fixtures.
  It cannot prove device identity, actual stopping, or firmware compatibility on hardware.
- Planned means the boundary or safeguard is required but absent at this baseline.
  Schema rows, operation names, placeholder pages, and disabled services do not implement it.

## Assets, actors, and assumptions

The highest-impact assets are the physical miner, its firmware and configuration,
the mapping between the physical chassis and a workflow, electrical capacity, cooling,
and the operator's ability to establish that a miner stopped. Wrong-device flashing,
unintended resume, failed stopping, and unauthorized leave-running can damage equipment
or sustain unsafe power and heat. A PASS evaluation does not prove safe shutdown.

Other assets include password verifiers, sessions, `APP_KEY`, agent credentials,
future pool/download/print credentials, customer and ownership records, identity
history, profiles, fencing counters, queue state, audit records, evidence hashes,
reports, authorized firmware/tool bytes, release trust keys, backups, and available
disk/CPU/memory. An artifact hash detects changed bytes only when its expected hash
and provenance remain trusted. A database or host administrator can change both.

Actors include an unauthenticated browser client, a legitimate operator making a
mistake, a malicious or compromised operator account, an administrator, a compromised
browser or ingress, a hostile miner or LAN peer, a compromised agent/printer/vendor
service, a malicious contributor or dependency, a registry attacker, and an attacker
with backup, container-runtime, hypervisor, or physical console access. Administrators
and runtime/host operators have broad authority; application gates cannot contain a
host administrator. A miner's self-reported MAC, serial, temperature, or power is
untrusted evidence and is not cryptographic device attestation.

This model assumes a single locally administered installation, trusted host/runtime
administration, explicit authorized bench ranges, and protected instance configuration.
The current implementation is not a tenant-isolation boundary. Authenticated operators
share inventory and workflow access. Internet-facing administration, multi-tenant or
multi-site control, general cloud APIs, and hostile-host containment need a separate
design before use. Planned remote ingress must receive a security review. These scope
limits do not remove compromised miners, browsers, dependencies, or accidental operator
actions from the model.

## Architecture and trust boundaries

Solid edges show current connections or data access. Dotted edges show planned paths
or an operator-supplied ingress absent from the checked-in bundle. Labels describe
implementation status; they are not a proposed change to deployment privileges.

```mermaid
flowchart TB
    browser["Operator browser / untrusted web clients"]
    ingress["Operator-supplied ingress / TLS, outside current bundle"]
    subgraph host["Trusted Compose host and container runtime"]
        subgraph private["Current internal application network, no published ports"]
            proxy["nginx proxy, implemented"]
            web["Laravel / Livewire / authorization, implemented"]
            queue["Queue worker, optional coordination profile"]
            scheduler["Scheduler, optional coordination profile"]
            db["MariaDB, implemented; durable state / queue / sessions / locks"]
            replay["Miner HTTP agent 1.0, optional replay-only"]
            synthetic["In-process discovery / exact-target mutations 1.1, replay-only"]
            disabled["Firmware-worker placeholder, disabled; exits 78"]
        end
        store["Current named volumes: database-data / application-storage"]
        env["Instance environment / APP_KEY / DB and agent credentials"]
        subgraph appliance["Planned appliance host services and separate execution permissions"]
            bootstrap["Debian / OVA bootstrap / console, planned"]
            updater["Signed-manifest verifier / idle updater, planned"]
            miner["Live ASIC.rs miner agent, planned"]
            firmware["Vendor firmware worker, planned"]
            print["CUPS or direct IPP boundary, planned"]
            backup["Backup / restore and release metadata, planned"]
        end
    end
    lan["Untrusted miner LAN / physical miners / power and cooling"]
    printer["Printer / spool / physical pages, planned"]
    registry["External OCI registries / signed release channels"]
    vendor["Vendor tools / authorized private or public firmware artifacts"]
    backupstore["Backup storage / separate recovery keys, planned"]
    browser -.-> ingress
    ingress -.-> proxy
    proxy -->|"FastCGI"| web
    replay -->|"Peer FastCGI to web:9000, current risk"| web
    web --> db
    queue --> db
    scheduler --> db
    scheduler -->|"Durable job hints"| queue
    web -->|"Fixed HTTP URL / bearer token"| replay
    web --> synthetic
    queue --> synthetic
    web --> store
    queue --> store
    scheduler --> store
    db --> store
    env --> web
    env --> queue
    env --> scheduler
    env --> db
    env --> replay
    bootstrap -.-> updater
    updater -.-> registry
    updater -.->|"Verify / stage / migrate / recover"| db
    updater -.-> backup
    backup -.-> store
    backup -.-> backupstore
    queue -.-> miner
    queue -.-> firmware
    queue -.-> print
    miner -.-> lan
    firmware -.-> lan
    firmware -.-> vendor
    print -.-> printer
```

The [Compose configuration](../../compose.yaml), [container guide](../development/containers.md),
and [Dockerfiles](../../Dockerfile) are the current deployment contract. They do not
implement the appliance paths in the lower part of the diagram.

| Boundary | Current behavior and retained risk |
| --- | --- |
| Browser to proxy to Laravel | nginx listens on container port 8080 and sends FastCGI to web:9000. No host port or TLS ingress is supplied. Routes require login except login and stateless health. An authorized ingress override creates a new exposure boundary requiring TLS and forwarding-header review. |
| Internal peers to PHP-FPM | The replay agent and web share the application network. FPM listens on port 9000 without a client allowlist. A compromised peer can send FastCGI directly instead of going through nginx. `clear_env = no` retains application credentials in FPM workers; withholding those credentials from the agent environment does not isolate the peer from application execution. See T01 and E9. |
| Laravel, worker, scheduler to MariaDB | The application image and database credentials are shared. MariaDB stores durable workflow state, queue hints, cache, locks, sessions, and audit/evidence rows. It has no published port, but every service on the internal application network can reach its listener. This is no per-service database isolation. |
| Application processes to storage and host | Named database and application-storage volumes persist. Application UID 65534, proxy UID 101, dropped application/proxy capabilities, and no-new-privileges reduce privilege. The proxy and replay agent use read-only filesystems; the application root filesystem is not read-only. The database has its own entrypoint/user behavior. No runtime socket, device mount, privileged mode, or host network is supplied. Volume access and host backups remain privileged. |
| Laravel to HTTP miner agent | Optional `replay-agent` uses the fixed `http://miner-agent:8081/v1/read` destination, bearer authentication, no redirects, and bounded JSON. It has no database credentials, application key, or persistent volume. The HTTP service accepts only the six version 1.0 fixture reads. Internal HTTP is not encrypted. |
| In-process discovery and target adapter | Discovery uses synthetic locations without opening sockets. Version 1.1 targeted reads and pool/settings/resume/pause mutations use synthetic database state, not the HTTP agent. A fresh timestamp here describes replay processing, not a new device observation. Firmware execution is unsupported. |
| Queue and scheduler | The optional `coordination` profile runs database-backed queue and once-per-minute reconciliation. Workers execute bounded actions. Later stage names exist, but the baseline executor implements intake/identity and guarded replay mutation handling only. Missing handlers fail closed. |
| Firmware worker, tools, and miner LAN | The `disabled-adapters` firmware service exits 78. No ASIC.rs runtime or vendor CLI exists in these images. Live protocols, exact-target dispatch, restricted network permissions, credentials, artifact admission, and post-reboot verification remain planned. Host networking mentioned in the specification is not enabled. |
| Reports and printers | Report/print schema and placeholder pages exist. Rendering, export/download authorization, PDF isolation, CUPS/IPP submission, completion tracking, and recovery remain planned. The printer is a separate untrusted device, and paper/spool files can disclose customer information. |
| Appliance, updates, registries, and backups | Debian/OVA bootstrap, update authority, signed release verification, idle activation, production bundle, backup encryption, and restore are planned. Current builds fetch dependencies; deployed runtime services on the internal network have no intended internet acquisition path. The build host and future updater have different network privileges from miner control. |

## Threats, controls, and residual gaps

Each numbered threat gives an attack path and impact, the control present at the
baseline, and the remaining requirement. E1 through E9 refer to the linked code,
configuration, tests, and ADRs in the evidence map below. Planned tests must be added
by the owning feature; they are not claimed as existing coverage.

### T01 Unauthorized mutation and account misuse

An unauthenticated client submits a Livewire action, an operator changes a record ID
to another target, or a stolen operator account approves a write. Firmware, pools,
resume, and pause can affect power, customer equipment, and payout destinations.
Current routes use authentication, application commands use named gates, and
`safety-mutation` is always denied. `replay-mutation` authorizes synthetic effects
only. Exact-target execution rechecks the approving user and current permissions.
Evidence E1 and E4 cover these boundaries.

A compromised miner agent or other application-network peer can reach `web:9000`
and construct its own FastCGI requests, bypassing nginx's fixed `SCRIPT_FILENAME`
and cleared `HTTP_PROXY` parameters. The FPM listener has no client restriction,
and `clear_env = no` retains `APP_KEY` and database credentials in the web workers.
This exposes application execution, secrets, and persisted state to lateral access;
agent token authentication and a read-only agent filesystem do not isolate FPM.
Evidence E9 links the current configuration. [Issue #50](https://github.com/RandomDevelopment/asic-testbench/issues/50)
must define network/listener isolation and verify that the authorized proxy still
works while unauthorized peers cannot submit FastCGI requests. [Issue #59](https://github.com/RandomDevelopment/asic-testbench/issues/59)
must review that configuration and isolated allow/deny evidence at the release candidate.
This risk follows from committed configuration; no exploit probe or passing isolation
test is claimed here.

All existing operators have broad shared access; there is no tenant or per-customer
authorization. Console access permits account recovery and is privileged authority,
even though recovery records an administrator actor. Future firmware, print, update,
download, and setup actions need their own authorization and audit tests, including
revocation between approval and execution. Existing ownership is #12, #30, #41 through
#48, #54, and the release review #59. Do not enable a live action by changing a gate alone.

### T02 Session theft, CSRF, and ingress spoofing

A LAN observer steals a local HTTP session, a malicious page submits an action,
or a client forges forwarding headers to evade login limits. Login regenerates the
session; POST logout invalidates it. Laravel's web middleware supplies CSRF checks.
Cookies default to HttpOnly, SameSite Lax, and 120 idle minutes; Secure follows
`APP_URL` unless overridden. Passwords are hashed. Source and account/IP limits bound
login work. Explicit trusted-proxy IPs/CIDRs are required, catch-all trust is rejected,
and forwarded host is not trusted. Recovery revokes sessions and the authenticated
session is bound to the password hash. Evidence E1 covers tests for these behaviors.

Local HTTP still exposes credentials and sessions to an on-path attacker. A compromised
browser can act with its user's authority despite CSRF. TLS, ingress header replacement,
cookie overrides, and actual proxy-hop configuration need deployment validation under
#50, #51, and #59. Never expose this HTTP mode on an untrusted or remote network.

### T03 SSRF and unintended network access

A future operator-supplied scan target, printer URI, firmware URL, or update source
points at a metadata endpoint, host gateway, database, or unrelated LAN service.
Redirects and DNS rebinding can substitute a destination after validation and disclose
credentials or reach a privileged internal service. Current discovery parses at most
16 aligned IPv4 locations and uses replay only. Current HTTP reads have a fixed service
URL, no redirects, and bounded transport; payloads cannot supply a fetch URL. These
controls are in E2 and E3. IPv4 syntax and an internal network do not establish a safe
destination policy for a future live adapter.

New [issue #108](https://github.com/RandomDevelopment/asic-testbench/issues/108) owns
purpose-specific destination admission with fake DNS/redirect/peer tests before live
transports. Configured private miner ranges require explicit permission; a blanket
allowance for private addresses would also admit unrelated management services. Keep
control traffic, printer access, and artifact/update acquisition separate. The future
PDF renderer must reject remote/file resource loading under #43. The #59 review must
trace policy enforcement through actual connections, not just input validation.

### T04 Target substitution and wrong-device flashing

DHCP reuse, a controller swap, a forged discovery response, or a stale slot assignment
can cause a workflow to configure or flash a different machine. Identity review retains
separate miner/chassis/controller/location history. Paired MAC/slot leases, fencing,
signed short-lived manifests, frozen workflow versions, fresh preflight, and guarded
post-readback reject mismatches for replay mutations. Acknowledgement alone cannot
verify an effect. Evidence E3, E4, and E5 cover these controls.

A matching MAC/model is not proof against a malicious device that can forge all
self-reported fields. Physical slot confirmation, isolated authorized networking, and
separately authorized hardware validation remain required. Firmware destination
metadata is not verified firmware provenance or compatibility. #30 through #40 own
driver, compatibility, artifact checks, rediscovery, and interrupted-flash recovery.
Discovery never authorizes mutation, and no broad range becomes a write list.

### T05 Unsafe running, failed pause, and leave-running

A worker dies after resume, report generation blocks shutdown, a printer never
finishes, or a forged acknowledgement claims a miner stopped while it still consumes
power. An unauthorized leave-running override can suppress stopping. The baseline
state machine separates frozen outcome from safety and requires `verified_stopped`
with evidence for completion. Replay pause checks runtime readback. The scheduler
allows independent pause work despite unknown print submission. Evidence E4 and E6
cover these narrower controls; they do not dispatch final pause on every terminal path.

[Issue #29](https://github.com/RandomDevelopment/asic-testbench/issues/29) owns the
independent persisted terminal request, bounded pause job, fresh capability-based
runtime/hashrate/fan/power evidence, retries, escalation, and restart recovery. It must
cover PASS, FAIL, BLOCKED, ABORTED, CONTAMINATED, timeout, and internal error while
report/print work fails. Leave-running completion is unavailable at this baseline.
Any future exception needs explicit persisted authorization, target, actor, policy,
and visible risk; an omitted field must never select it. A lost network or dishonest
miner prevents proof of stopping. Operators must retain a safe physical power-control
and escalation procedure. Pause is not an emergency stop or independent power interlock.

### T06 Workflow replay, races, and stale executors

Duplicate queue delivery, delayed callbacks after cancellation, a replaced lease owner,
or recovery using another attempt's evidence can repeat a mutation or falsely complete
it. Durable action IDs, input hashes, unique claims, workflow versions, paired fences,
attempt tokens, and bounded deadlines constrain execution. Unknown invoked writes
remain unknown and are not blindly replayed. Matching committed verification can
complete its historical action after interruption without advancing a stale workflow.
Missing/foreign proof cannot do so. E4 and E5 include cancellation and separate-process
concurrency tests. These are application/database protections for synthetic effects.

Future vendor tools, external print jobs, and host updates cannot share one database
transaction with their effects. Each needs durable intent, external identifiers,
idempotency where supported, no-effect proof versus unknown classification, and
reconciliation before retry. #30, #38 through #40, #45 through #48, and #56 through #58
own those integrations. Restoring an old database must not revive stale authority.

### T07 Forged telemetry, replayed evidence, and false PASS

A compromised miner/agent supplies stale healthy measurements, hides a stopped fan,
forges a source hash, or mixes one run's evidence into another. Contracts constrain
versions, correlation IDs, timestamps, data shapes, numerical bounds, and response
size. Fixtures and raw replay artifacts are hashed; false, zero, and unknown remain
distinct. Current identity evidence cannot by itself grant write authority. E2, E3,
and E7 cover existing evidence handling.

The baseline has no completed timed-test/evaluator implementation. PRs #101 through
#104 remain review triggers below. Future timing must use source continuity, frozen
profiles and parser versions, provenance-bound samples, and fail-closed missing facts.
Even validly shaped telemetry can lie. Hardware validation and independent physical
observations are separate proof; hash integrity alone does not establish truth.

### T08 Secrets, customer data, and command-artifact disclosure

An attacker reads container environment, database sessions, a volume/backup, nginx
access logs, an exported report, or a vendor command plan containing credentials.
Current instance environment supplies required keys/passwords without shared defaults.
The replay agent logs only allowlisted fields, redacts workers, and suppresses its
server request log. Target payloads use Laravel encryption; evidence uses keyed
digests and excludes payload workers/secret values. E1, E2, E4, and E7 cover these
specific controls. Session storage is not encrypted by default. Environment delivery
does not hide secrets from the host/runtime administrator.

nginx uses the combined access log, which can retain query strings; never place secrets
in links. General application/vendor output needs explicit redaction and retention;
the narrow static source policy is not a complete secret scanner. `APP_KEY` both
decrypts target payloads and derives manifest authentication; its theft defeats both,
and rotation invalidates outstanding plans/payloads. Protect configuration and volume
copies together and reconcile pending work before key changes. #38, #41 through #44,
#50, #54, #57, and #61 own artifact-class redaction, secret injection, exports, backups,
and release/history scanning. Do not attach raw command output or environment dumps
to issues or PRs. Sensitive discoveries follow [the security policy](../../SECURITY.md).

### T09 Command injection and artifact/path substitution

Untrusted model/worker text, a malicious artifact name, or operator input becomes shell
syntax, a target-file option, or a path outside the artifact store. Current application
source policy rejects known process-execution constructs. Typed target payloads reject
arbitrary commands and secret fields; firmware execution is unsupported. E4 and E8
cover these restrictions. The policy is a static review aid, not a PHP sandbox.

#30, #34, #35, #37, and #38 must construct allowlisted argument arrays, one-target inputs,
bounded output, safe credential input, and immutable command/artifact references in a
separate worker. Verify provenance, hashes, policy-required signatures and compatibility
before use, including user-supplied images. Reject path traversal, symlink replacement,
changed bytes between verification and use, unknown tool versions, and arbitrary URLs.
Offline fake/replay tests must cover these cases before any vendor execution. No old
script under `previous-work/` is an approved execution adapter.

### T10 Report and printer abuse

Injected miner text executes in a report, a PDF renderer fetches local/remote resources,
an operator downloads another customer's internal data, or retries flood a printer.
An accepted job can be reported falsely as printed, and an exposed spool or discarded
page can reveal customer data. At this baseline, no report renderer or print backend
implements these paths. The schema and scheduler separation are not mitigation proof.

#41 through #44 must freeze authorized, redacted, escaped report data and versioned,
hashed artifacts; corrections must retain history. #43 owns renderer isolation and
resource loading. #45 through #48 require authorized printer configuration, admitted
destinations, exact artifact/job identity, transactional duplicate prevention, bounded
status checks, explicit reprints, and attributed manual confirmation. Missing status
must remain unknown. ADR-0009 and E6 require printing to remain independent from safety.
Operators must control physical page access and printer/spool retention.

### T11 Dependency, vendor, registry, and build compromise

A malicious dependency, changed system package, CI action, vendor download, or registry
tag places hostile code in an application image or firmware tool. Current Docker base
images and CI actions use immutable digests/commits, language dependencies use lockfiles,
and the dependency-audit task runs outside the database network. These controls and
their tests appear in E8 and E9. They do not prove reproducibility, safe dependency
behavior, image signatures, or complete release provenance. The Dockerfile still
resolves Alpine packages during build.

#33 through #40 own admitted firmware/tool artifacts. #49, #50, #55, #63, and #64 own
signed images/manifests, complete bundle identity, notices, SBOMs, and provenance.
Trusted publisher/key identity, verification before pull/use, revocation, and private
artifact exclusion must be tested. A valid signature from a compromised trusted
publisher still needs incident/revocation handling. Ordinary CI must not download or
execute private firmware or vendor tools as a validation shortcut.

### T12 Update takeover, downgrade, and partial rollback

A forged/old channel manifest selects vulnerable images, a race starts mining after
an idle check, or a failed migration rolls back images while leaving incompatible
schema or active leases. No updater exists at this baseline. Current container
restart policies and disposable lifecycle tests are not update/rollback guarantees.

#51, #52, and #55 through #58 must verify signed immutable inputs, authorized channel
and downgrade policy, minimum bootstrap/schema compatibility, revocation, and retained
trusted rollback points. A persisted maintenance lease and sustained idle gate must
exclude active tests, firmware, reports, critical print submission, backup/migration,
and incomplete safety verification. Verify backup restorability before migration.
Record each step and actual rollback outcome; failed or ambiguous recovery remains
blocked. Updater permissions can control containers and persistent data and must remain
separate from browser and miner-LAN authority. Physical/VM boot acceptance is still
separately gated, even after isolated lifecycle tests pass.

### T13 Backup theft, tampering, and recovery replay

A stolen database/volume backup exposes customer data and sessions; a modified or old
backup forges audit history or restores unexpired-looking leases and queued mutations.
Current volumes persist data and database triggers protect selected history against
ordinary writes. They are not an encrypted backup or disaster-recovery implementation,
and they do not constrain a database/host administrator. E7 and E9 cover the limited
current persistence checks.

#57 and #58 own consistent database/artifact/config backups, encryption and separately
controlled recovery keys, content/version integrity, isolated restore, corruption and
wrong-key tests, and schema compatibility. Restore must invalidate/reconcile sessions,
leases, queue hints, unknown effects, and final safety before dispatch resumes. Preserve
append-only history and fencing counters; do not reset them to resolve contention.
Operators must restrict backup access, retain a protected recovery copy, and validate
restorability. A successful backup command alone is not proof of recovery.

### T14 Denial of service and loss of safety visibility

Login hashing, many disjoint replay scans, malformed/large agent responses, unbounded
history growth, disk exhaustion, or stalled external jobs can exhaust CPU, connections,
storage, or queues. Loss of MariaDB or scheduler availability can delay a future pause
and conceal a running miner. Current login limits, 16-address/30-second scan budgets,
five-second agent deadlines, request/response limits, short queue attempts, retry limits,
and duplicate-dispatch guards bound individual work. E1 through E5 cover those limits.

The bundle has no explicit CPU/memory/storage quotas or global admission cap for all
operator work. Discovery evidence currently has no automatic purge. An internal
network does not prevent abuse by a compromised member. #17, #26, #38, #50, #51, #57,
#58, and #59 own retention/resource guidance, disk-pressure tests, and review of
aggregate limits. #29 must prove safety dispatch stays independent of report/print
failure; shared queue/database/host failure still requires visible escalation and
operator physical intervention. Configure capacity for the actual bench and monitor
disk, database, worker, scheduler, and unresolved safety state before live use.

## Evidence map

Tests in this table are committed baseline coverage to inspect or run. They do not
prove that the planned paths above exist or that a current release passed CI.

| ID | Implemented control and source | Existing verification | Accepted decisions |
| --- | --- | --- | --- |
| E1 | [Routes](../../routes/web.php), [gates/transport provider](../../app/Providers/AppServiceProvider.php), [login/logout](../../app/Http/Controllers/SessionController.php), [accounts](../../app/Application/Accounts.php), [recovery](../../app/Console/Commands/RecoverAccount.php), [sessions](../../config/session.php), [proxy trust](../../config/trustedproxy.php), [web middleware](../../bootstrap/app.php). See [account operation limits](../development/authentication.md). | [AuthenticationTest](../../tests/Database/AuthenticationTest.php), [SessionConfigurationTest](../../tests/Feature/SessionConfigurationTest.php), [TrustedProxyTest](../../tests/Feature/TrustedProxyTest.php), [proxy configuration rejection](../../tests/Unit/TrustedProxyConfigurationTest.php), [browser authentication/CSRF](../../tests/Browser/shell.spec.cjs). | [ADR-0001](../adr/ADR-0001-laravel-owned-orchestration.md), [ADR-0002](../adr/ADR-0002-mariadb-backed-persisted-workflows.md). |
| E2 | [HTTP client](../../app/Infrastructure/MinerAgent/Client.php), [contract](../../app/Infrastructure/MinerAgent/Contract.php), [replay server](../../app/Infrastructure/MinerAgent/ReplayAgent.php), [router](../../miner-agent/router.php), [fixed transport and bounded sink](../../app/Providers/AppServiceProvider.php), [agent image](../../Dockerfile.agent). See [agent limits](../development/miner-agent.md). | [MinerAgentContractTest](../../tests/Unit/MinerAgentContractTest.php) tests allowlists, authentication before parsing, hashes, redaction, stale/cancelled/oversized data; [MinerAgentClientTest](../../tests/Feature/MinerAgentClientTest.php) tests transport options. | [ADR-0004](../adr/ADR-0004-typed-versioned-agent-apis.md), [ADR-0005](../adr/ADR-0005-replay-fixtures-for-offline-validation.md). |
| E3 | [Scope parser](../../app/Domain/DiscoveryScope.php), [discovery command](../../app/Application/Discovery.php), [synthetic backend](../../app/Infrastructure/MinerAgent/ReplayDiscovery.php), [identity matching](../../app/Application/MinerIdentity.php), [history](../../app/Application/MinerHistory.php). See [discovery limits](../development/discovery.md). | [DiscoveryScopeTest](../../tests/Unit/DiscoveryScopeTest.php), [DiscoveryTest](../../tests/Database/DiscoveryTest.php), [MinerIdentityTest](../../tests/Database/MinerIdentityTest.php), [MinerHistoryTest](../../tests/Database/MinerHistoryTest.php). | [ADR-0007](../adr/ADR-0007-separate-miner-chassis-controller-location-identity.md). |
| E4 | [Manifest validation/HMAC](../../app/Domain/TargetManifest.php), [plan/execute guards](../../app/Application/ExactTargets.php), [synthetic effects](../../app/Infrastructure/MinerAgent/ReplayMutations.php). See [exact-target limits](../development/exact-targets.md). | [TargetManifestTest](../../tests/Unit/TargetManifestTest.php), [ExactTargetTest](../../tests/Database/ExactTargetTest.php) test swapped targets, stale/revoked authority, duplicate effects, acknowledgement without change, cancellation, current-attempt versus foreign evidence, and unsupported firmware. | [ADR-0003](../adr/ADR-0003-exact-target-mutation-contracts.md), ADR-0004. |
| E5 | [Paired leases](../../app/Application/WorkflowLeases.php), [scheduler](../../app/Application/WorkflowScheduler.php), [executor](../../app/Application/WorkflowExecutor.php), [queue job](../../app/Jobs/ExecuteWorkflowAction.php), [reconciliation schedule](../../routes/console.php). See [job limits](../development/workflow-jobs.md) and [lease recovery](../development/workflow-leases.md). | [WorkflowLeaseTest](../../tests/Database/WorkflowLeaseTest.php), [WorkflowSchedulerTest](../../tests/Database/WorkflowSchedulerTest.php), [WorkflowExecutorTest](../../tests/Unit/WorkflowExecutorTest.php). | ADR-0001, ADR-0002, ADR-0003. |
| E6 | [Workflow state](../../app/Domain/WorkflowState.php), [workflow commands](../../app/Application/Workflows.php), [state/safety limits](../development/workflows.md). The baseline lacks automatic independent terminal pause. | [WorkflowStateTest](../../tests/Unit/WorkflowStateTest.php), [WorkflowTest](../../tests/Database/WorkflowTest.php), `test_unknown_print_submission_does_not_block_new_or_queued_final_pause` in WorkflowSchedulerTest, and pause readback in ExactTargetTest. None is all-terminal-path #29 proof. | [ADR-0008](../adr/ADR-0008-deterministic-profile-versioned-evaluation.md), [ADR-0009](../adr/ADR-0009-independent-report-and-print-state.md), [ADR-0010](../adr/ADR-0010-independent-final-pause-safety-workflow.md). |
| E7 | [Schema guide](../development/schema.md), [workflow triggers](../../database/migrations/2026_10_12_000000_create_workflows.php), [target-evidence triggers](../../database/migrations/2026_10_12_020000_create_exact_targets.php), [retained history](../development/history.md), [fact amendments](../development/chassis-facts.md), [profile versions](../development/profiles.md), [fixture manifest](../../tests/fixtures/manifest.json). | [CoreSchemaTest](../../tests/Database/CoreSchemaTest.php), [ChassisFactsTest](../../tests/Database/ChassisFactsTest.php), [ProfileTest](../../tests/Database/ProfileTest.php), [fixture validator](../../tests/scripts/validate-fixtures.py), [fixture corpus regressions](../../tests/test_fixture_corpus.py). | [ADR-0006](../adr/ADR-0006-raw-evidence-and-normalized-facts.md), ADR-0007, ADR-0008. |
| E8 | [Source policy](../../app/Infrastructure/SourcePolicy.php), [policy command](../../scripts/testing/policy.php), [quality limits](../development/quality.md), [build context](../../.dockerignore), [dependency locks](../../composer.lock), [frontend lock](../../package-lock.json), [CI workflow](../../.github/workflows/ci-fleet-experimental.yml). | [QualityPolicyTest](../../tests/Unit/QualityPolicyTest.php), [container configuration tests](../../tests/test_container_environment.py), [CI workflow contract tests](../../tests/test_ci_workflow_contract.py). | [ADR-0011](../adr/ADR-0011-third-party-provenance-outside-executable-code.md). |
| E9 | [Compose](../../compose.yaml), [application image](../../Dockerfile), [proxy config](../../docker/nginx.conf), [FPM listener and environment](../../docker/php-fpm.conf), [test launcher](../../scripts/testing/run.sh), [lifecycle checks](../../scripts/testing/containers.sh), [CI gate](../../scripts/ci/gate.py), [CI evidence guide](../development/ci-gate.md). | [DatabaseLifecycleTest](../../tests/Database/DatabaseLifecycleTest.php), [container configuration tests](../../tests/test_container_environment.py), [lifecycle launcher tests](../../tests/test_test_lifecycle.py), [exact-head gate tests](../../tests/test_ci_gate.py). Disposable persistence/cleanup is narrower than production recovery; these tests do not prove peer-to-FPM isolation. | ADR-0002, ADR-0005, ADR-0011. |

## Operator controls and remaining acceptance gates

Until the corresponding implementation and validation exist, keep miner control,
vendor firmware execution, real printing, and appliance activation disabled. Do not
interpret a replay capability or placeholder as permission to enable a live transport.
Keep ingress limited to trusted operators, protect environment/volume/backup access,
use unique instance credentials, and restrict physical access to the bench and reports.
For future live work, confirm physical slot/target, capacity and cooling, exact
authorized scope, recovery owner, and stop/escalation procedure through the separately
authorized [hardware-in-the-loop procedure](../operations/hardware-in-the-loop.md).
Neither this document nor CI authorizes that work.

The following issue links identify owners and required review triggers. Their open
checkboxes do not describe which slices are already committed.

| Pending work | Threat-model review required before claiming its protection |
| --- | --- |
| [PR #101](https://github.com/RandomDevelopment/asic-testbench/pull/101), [PR #102](https://github.com/RandomDevelopment/asic-testbench/pull/102), [PR #103](https://github.com/RandomDevelopment/asic-testbench/pull/103), [PR #104](https://github.com/RandomDevelopment/asic-testbench/pull/104), covering issues #25, #26, #28, #27 | Reconcile the timing, telemetry, component, and evaluation stack at its final committed merge revision. Review frozen policy, source continuity, raw/normalized provenance, cancellation, and finalization. This baseline attributes none of those pending protections. |
| [#29 safety](https://github.com/RandomDevelopment/asic-testbench/issues/29) | Review independent persisted safety requests, bounded ExactTargets plan/execute jobs, stop-evidence collection, terminal hooks, scheduler reconciliation, and safety visibility. Check every terminal path, report/print failures, crash recovery, acknowledgement without stop, and leave-running rejection. |
| [#30 firmware contract](https://github.com/RandomDevelopment/asic-testbench/issues/30), [#33 catalog](https://github.com/RandomDevelopment/asic-testbench/issues/33), [#34 HashCore](https://github.com/RandomDevelopment/asic-testbench/issues/34), [#35 Braiins](https://github.com/RandomDevelopment/asic-testbench/issues/35), [#37 verification](https://github.com/RandomDevelopment/asic-testbench/issues/37), [#38 logs](https://github.com/RandomDevelopment/asic-testbench/issues/38), [#39 post-transition](https://github.com/RandomDevelopment/asic-testbench/issues/39), [#40 fixtures](https://github.com/RandomDevelopment/asic-testbench/issues/40) | Review typed operations, target substitution, no arbitrary commands, artifact admission and private locations, interrupted effects, bounded evidence, and independent post-reboot identity/firmware readback. A fake/replay contract is not vendor execution or hardware acceptance. |
| [#107 bench setup and intake](https://github.com/RandomDevelopment/asic-testbench/issues/107) | Review site/slot administration, attributed assignment, occupied/incomplete workflow guards, stale views, paired leases, browser workflow creation, and independent safety display. |
| [#41 schema](https://github.com/RandomDevelopment/asic-testbench/issues/41), [#42 text](https://github.com/RandomDevelopment/asic-testbench/issues/42), [#43 PDF](https://github.com/RandomDevelopment/asic-testbench/issues/43), [#44 history](https://github.com/RandomDevelopment/asic-testbench/issues/44) | Review customer/internal separation, authorized exports, escaping, renderer isolation, immutable hashes, corrections, and final safety evidence without changing evaluation. |
| [#45 submission](https://github.com/RandomDevelopment/asic-testbench/issues/45), [#46 completion](https://github.com/RandomDevelopment/asic-testbench/issues/46), [#47 duplicates](https://github.com/RandomDevelopment/asic-testbench/issues/47), [#48 recovery](https://github.com/RandomDevelopment/asic-testbench/issues/48) | Review printer credentials/destinations, bounded job tracking, unknown outcomes, explicit reprint authority, physical disclosure, and failure independence from stopping. |
| [#49 images](https://github.com/RandomDevelopment/asic-testbench/issues/49), [#50 bundle](https://github.com/RandomDevelopment/asic-testbench/issues/50), [#51 bootstrap](https://github.com/RandomDevelopment/asic-testbench/issues/51), [#52 OVA](https://github.com/RandomDevelopment/asic-testbench/issues/52), [#53 readiness](https://github.com/RandomDevelopment/asic-testbench/issues/53), [#54 onboarding](https://github.com/RandomDevelopment/asic-testbench/issues/54) | Review actual permissions/networks/mounts/ingress, resource limits, no reusable packaged identity/credentials, setup lockout, and explicit review before network services. Readiness classification grants no contact authority. Appliance import/boot validation remains separate. |
| [#55 manifests](https://github.com/RandomDevelopment/asic-testbench/issues/55), [#56 idle updates](https://github.com/RandomDevelopment/asic-testbench/issues/56), [#57 backup/rollback](https://github.com/RandomDevelopment/asic-testbench/issues/57), [#58 lifecycle](https://github.com/RandomDevelopment/asic-testbench/issues/58) | Review signatures, key trust/rotation/revocation, rollback policy, transactional idle exclusion, verified recovery contents, storage/key separation, disk pressure, and restoration without stale execution authority. |
| [#108 destination admission](https://github.com/RandomDevelopment/asic-testbench/issues/108) | Review deny-by-default purpose-specific destinations and offline redirect/DNS/connected-peer tests before integrating any live transport. |
| [#59 security review](https://github.com/RandomDevelopment/asic-testbench/issues/59), [#61 sanitization](https://github.com/RandomDevelopment/asic-testbench/issues/61), [#63 notices](https://github.com/RandomDevelopment/asic-testbench/issues/63), [#64 provenance](https://github.com/RandomDevelopment/asic-testbench/issues/64), [#65 readiness](https://github.com/RandomDevelopment/asic-testbench/issues/65), [#66 release candidate](https://github.com/RandomDevelopment/asic-testbench/issues/66) | Review the exact candidate SHA, image/bundle/appliance digests, dependency and secret scans, trusted provenance, complete notices, commands/links, lifecycle proof, and unresolved threats. Publication, visibility, credentials, deployment, and hardware retain their separate operator gates. |

Before closing #60, review this model against the actual release candidate and
implemented appliance. Record reviewer, date, source SHA and artifact digests, threat
dispositions, exact-head CI results and artifacts, separately authorized operational
validation, and unresolved issue owners. A queued, failed, missing, or older-head check
is incomplete. Follow the [CI gate guide](../development/ci-gate.md) for result and
cleanup evidence. Source inspection and replay tests do not satisfy appliance boot,
real printer, physical stopped-state, or firmware acceptance. Do not close #60 with
this documentation slice.

## Maintenance and validation

Update this model in the same PR as any change to routes/roles/sessions, proxy/TLS,
network destinations or permissions, agent capabilities/versions, target identity,
leases/cancellation/recovery, timing/evaluation, safety policy, secret handling,
artifact paths/rendering/retention, vendor execution, print state, update trust,
backup/restore, dependency acquisition, host privileges, or appliance storage/layout.
Also review it after a security incident, new supported miner/tool/firmware version,
new exposure mode, or release candidate. Replace baseline claims only after reviewing
the merged code and its matching evidence; do not promote pending designs by inference.

For each change, trace an abuse case through entry point, authorization, database
transaction/lease, adapter dispatch, effect, readback, retained artifact, recovery, and
operator display. Recheck documentation links and commands. File genuinely new
unresolved implementation work as small `needs-triage` issues after duplicate checking;
use existing feature owners for their missing acceptance gates. Report suspected
vulnerabilities privately under [SECURITY.md](../../SECURITY.md), without raw secrets
or live exploit material. Issue #108 is preventive policy work, not a claim of a live
SSRF vulnerability in this replay baseline.

Useful existing offline checks from the repository root are:

```sh
git diff --check
python3 scripts/validate-adrs.py
python3 tests/scripts/validate-fixtures.py
python3 scripts/ci/check-repository.py
```

The ADR validator checks ADR links; it is not a general threat-model link checker.
Check every local target and linked test name in this document separately. No new
runtime dependency or test that asserts prose is required. Select behavior tests from
the evidence map for the controls being changed. The canonical focused unit command is
`./scripts/testing/run.sh unit --filter 'TargetManifestTest|MinerAgentContractTest|DiscoveryScopeTest|WorkflowStateTest'`.
It requires Docker and the repository PHP 8.5 image. Database, browser, container,
and full hosted CI are separate checks; supplemental host PHP results cannot replace
them. Invocation failures caused by missing Docker or dependencies prove no behavior.
