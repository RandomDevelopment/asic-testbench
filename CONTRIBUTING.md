# Contributing to ASIC Testbench

This document defines the contribution workflow, commit conventions, versioning policy, and the public compatibility contract for ASIC Testbench. Read the [support guide](SUPPORT.md), [security policy](SECURITY.md), and [hardware-in-the-loop procedure](docs/operations/hardware-in-the-loop.md) before submitting operational evidence.

## Developer setup

Use Bash, Docker Engine and the Docker Compose plugin for the [application checks](docs/development/application.md). The repository runner uses the Python standard library. Python 3.12 and later also report individual test durations. The [release tools](docs/development/releases.md) also need OpenSSL with Ed25519 support. Ordinary checks use offline fixtures.

Read the issue and comments for scope and dependencies. Leave issues unassigned and request reviews only from Nick or a bot. Avoid unnecessary notifications. Keep scratch files outside the checkout.

Base feature branches on `main`. See the [physical workflow](docs/operations/current-workflow.md) for the product baseline and [fixture guide](tests/fixtures/docs.md) for capture requirements.

Do not run files under `previous-work/` as current tooling. They are migration evidence, and several are unsafe prototypes.

## Architecture boundaries

Review the [threat model](docs/architecture/threat-model.md#control-and-test-evidence) before changing control of a miner. The [exact target tests](tests/Database/ExactTargetTest.php) cover identity changes, expired leases and uncertain readback.

## Commits and releases

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) for commit messages and single-line pull request titles. The title becomes the squash commit subject. Check the [validator](scripts/ci/commitlint.py) for allowed types and [its tests](tests/test_commitlint.py) for examples.

Follow [Semantic Versioning](https://semver.org/). Breaking changes require a major version, compatible features a minor version, and fixes or maintenance a patch. During initial development, a `0.y.z` release may change the contract. Publish a new version for every change to a release.

Validate each tag before pushing it. GitHub checks the tag after creation using the workflow at the tagged revision. Older revisions can lack that workflow, and pushes of more than three tags can skip the event. A failed check leaves the tag in place.

### Deprecation Policy

- Deprecated APIs are marked in documentation and code
- Deprecation notice included in MINOR release
- Removal occurs in next MAJOR release
- Deprecated features remain functional until removal

## Public API / Compatibility Contract

The following surfaces constitute the public API and are subject to SemVer guarantees:

### 1. CLI / Configuration Inputs

- `scripts/ci/run.sh` entry point and its flags
- `scripts/ci/plan.json` task plan schema (`scripts/ci/plan.schema.json`)
- `compose.ci.yaml` Docker Compose configuration

### 2. Fixture and Result Schemas

- [`tests/fixtures/schema.json`](tests/fixtures/schema.json) is the version `1.0.0` schema
- `tests/fixtures/manifest.json` is a schema-valid fixture inventory instance
- Fixture JSON files under `tests/fixtures/**/*.json`
- Expected result values are defined by the `expectedResult`, `expectedParserOutput.result`, and `normalizedResults.result` enums in [`tests/fixtures/schema.json`](tests/fixtures/schema.json)

### 3. Container / Runtime Contract

- `Dockerfile.ci` build context and exposed interfaces
- `.dockerignore` inclusion rules (deny-by-default)
- Base image and pinned dependencies in `Dockerfile.ci`

### 4. CI Fleet Task-Plan Contract

- `scripts/ci/plan.json` is consumed by `RandomDevelopment/ci-fleet/.github/actions/plan@02b7f53cf2197c6162aa29cc2eed13677d12b459` in `.github/workflows/ci-fleet-experimental.yml`
- The resulting matrix separately invokes `scripts/ci/run.sh` through `.github/workflows/ci-fleet-experimental.yml`
- `scripts/ci/plan.schema.json` is the validation schema
- Task groups: `fast`, `full`
- Sharding contract: `shards`, `estimated_minutes_per_shard`

The task plan includes repository, application, database, quality, static analysis, security, browser, container and lifecycle checks. Read [the consuming-project contract](docs/development/ci-fleet.md) and [merge-enforcement limits](docs/development/ci-gate.md). Full CI runs CI scripts and configuration from the exact head of a same-repository PR. Review changes to those inputs in the implementation PR and require Full CI on that head before merging.

### 5. Validator Tooling

- `scripts/ci/commitlint.py` CLI interface:
  - `python3 scripts/ci/commitlint.py <commit-message-file>`
  - `python3 scripts/ci/commitlint.py --pr-title "<title>"`
  - `python3 scripts/ci/commitlint.py --version-tag "<tag>"`
- Exit codes: `0` = valid, `1` = invalid, `2` = usage error

## Repository checks

Run these checks from the repository root before opening a pull request:

```bash
git diff --check
python3 scripts/ci/check-repository.py
bash -n scripts/ci/run.sh
./scripts/testing/run.sh quality
./scripts/testing/run.sh analyse
./scripts/testing/run.sh application
```

`scripts/ci/check-repository.py` runs the contract test, fixture validator and complete discovered Python suite. Run a focused failing layer separately when investigating it. Database checks use disposable MariaDB and verify cleanup. The standalone `application` command covers unit and feature tests; use `./scripts/testing/run.sh database` for the database suite or the canonical thirty-shard CI plan.

The Docker Compose CI launcher accepts task groups and explicit task partitions:

```bash
./scripts/ci/run.sh fast
./scripts/ci/run.sh full
./scripts/ci/run.sh repository-contract --shard 1/8
```

The launcher builds and runs the same project-owned validation image for each command. It does not authorize hardware or network access.

## Fixture contributions

Follow `tests/fixtures/docs.md` and `docs/migration/replay-fixture-plan.md`.

1. Put the fixture under the matching `tests/fixtures/<category>/` path.
2. Use the current `tests/fixtures/schema.json` contract and update the `fixtureInventory` in `tests/fixtures/manifest.json`.
3. Label the source as `synthetic` or `sanitized-capture`. Preserve event order, data types, relative timing, fault codes, expected normalized output, and non-sensitive provenance.
4. Remove credentials, customer data, pool and worker values, serial numbers, MAC addresses, real addresses, private firmware URLs, tokens, and private infrastructure evidence.
5. After redaction is complete, print the complete canonical source hash, then store that value in the fixture and manifest:
   ```bash
   python3 tests/scripts/validate-fixtures.py --source-hash tests/fixtures/<category>/<fixture>.json
   ```
   Recalculate and update both hashes after any further fixture edit. Do not hand-wave a mismatch or weaken the schema.
6. Run the fixture validator and full unittest discovery shown above.
7. Get the required second redaction review before the pull request is ready. Record the fixture names, provenance class, and reviewer result in the pull request.

A private source hash proves provenance, not publication safety. Do not commit the raw capture.

## Architecture decisions

Check the [decision register](docs/adr/index.md) for an existing decision. If a change needs a new decision, use the [proposal template](docs/adr/template.md) in the pull request. Keep the proposal at `Proposed` until the operator explicitly approves it, the approval is recorded and the change merges.

## Documentation changes

Update affected guides and report the impact. Preserve historical records. Use real bench data in operator screens and screenshots.

Distinguish planned behavior, implemented behavior and verified support. From a Git checkout, run `python3 -B -m unittest discover -s tests -p test_docs_links.py -v` to check tracked links, heading anchors and command references offline. The repository CI image checks local Markdown links and runs the documentation fixtures.

Run the documented commands against the same candidate. Record the revision, checked commands and links, and any gaps in the pull request. Issue #62 still requires verification against a release candidate.

## Ordinary CI and hardware-in-the-loop

Ordinary local and hosted CI is offline. It uses synthetic or approved sanitized replay fixtures and must never discover or mutate miners.

Hardware-in-the-loop work follows the [separate procedure](docs/operations/hardware-in-the-loop.md). Each run needs separate human authorization with a fixed scope, exact target, time window, evidence rules, recovery owner, and stop conditions. A pull request approval, passing CI run, workflow dispatch, or this document does not authorize hardware, host, account, firmware, or network access.

## Code style

- Python: standard library only, no external dependencies
- Shell: POSIX-compliant where possible
- Line length: 100 characters
- Indentation: 4 spaces for Python and 2 spaces for YAML

## Pull requests

Complete the [pull request template](.github/pull_request_template.md) with the issue, results, risks and any recovery steps. Keep sensitive evidence private under the [security policy](SECURITY.md). Squash after required review and CI pass.

## Reporting issues

Use [GitHub Issues](https://github.com/RandomDevelopment/asic-testbench/issues) for public bugs, compatibility requests, documentation problems, and support questions. Follow [SUPPORT.md](SUPPORT.md) for diagnostic and recovery guidance. Report vulnerabilities and sensitive safety defects privately under [SECURITY.md](SECURITY.md).

## License

ASIC Testbench is released under The Unlicense. See `UNLICENSE`.
