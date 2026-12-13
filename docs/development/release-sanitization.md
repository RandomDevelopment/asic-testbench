# Release sanitization

Run the project scanner from a Git checkout of the candidate. It reads every
tracked working-tree file, including `docs/`, `tests/fixtures/`,
`previous-work/` and `docs/development/evidence/`. Stage new files before
scanning them. Scan a clean checkout of the exact candidate revision for
release evidence.

## Candidate checklist

1. Record the candidate revision and scanner versions.

   ```sh
   git rev-parse HEAD
   python3 --version
   python3 -B scripts/release/sanitize.py --version
   gitleaks version
   ```

   The project scanner reports version `1.0.0` and uses the Python standard
   library. The repository contract image uses Python `3.12.3`. The Secrets
   Scan workflow pins Gitleaks `8.30.1`.

2. Scan the tracked tree and run the repository's discovered Python suite.

   ```sh
   python3 -B scripts/release/sanitize.py --tree
   PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/ci/run-tests.py
   ```

   The hosted repository-contract image runs the scanner regressions against
   temporary Git repositories and artifacts. Its packaged checkout lacks the
   Git index and omits some tracked files, so run the whole-tree command in a
   full checkout when preparing a candidate.

3. Place the exact development update bundle at `development-update.tar.gz`
   in the release working directory, or point the scanner at its staging
   directory. Use the bundle hash to identify the scanned artifact.

   ```sh
   sha256sum development-update.tar.gz
   python3 -B scripts/release/sanitize.py --artifact development-update.tar.gz
   python3 -B scripts/release/sanitize.py --artifact development-update
   ```

   Run the tarball command for the actual candidate. The directory command
   applies when you also have a staging directory. The scanner reads tar
   members, directory names, owner names, and PAX metadata without extracting
   them. It reads link targets as text without following them.

4. Verify the candidate's GitHub Secrets Scan check and use the same Gitleaks
   version to scan the bundle separately for general credentials. Preserve the
   command status and keep the scanner's evidence out of shared logs.

   ```sh
   (
     work=$(mktemp -d)
     trap 'rm -r -- "$work"' EXIT
     printf '[extend]\nuseDefault = true\n' > "$work/rules.toml"
     : > "$work/ignore"
     gitleaks dir --config="$work/rules.toml" --gitleaks-ignore-path="$work/ignore" \
       --ignore-gitleaks-allow --no-banner --redact=100 --max-archive-depth=1 \
       development-update.tar.gz >/dev/null 2>&1
   )
   ```

5. Record the project scanner's exit code and counts by category and location.
   Exit `0` means every finding matched an exact allowlist entry or the
   scanner found nothing. Exit `1` means it found an unallowlisted match.
   Exit `2` means an input, scan, or allowlist error. Gitleaks defaults to
   exit `1` for a leak. Investigate any failed command before releasing.
6. Track the separate reachable-history review, OCI layer scan, and OVA
   content scan in [#61](https://github.com/RandomDevelopment/asic-testbench/issues/61).
   Review images and other binary evidence separately. The project scanner
   checks text and firmware indicators. It does not decode screenshots, inspect
   nested archives, or establish that a release contains no private data.

## Categories and findings

| Category | What the scanner looks for |
|---|---|
| `pool_endpoint`, `pool_worker` | Stratum endpoints, usernames in Stratum URLs, JSON `pools[].user`, users in JSON objects containing a Stratum URL, and quoted users on the same text line as a Stratum URL |
| `payout_address` | Labeled payout or wallet addresses, common Base58Check and Bech32 addresses, and Ethereum-style addresses |
| `mac_address`, `serial_number` | Separated MACs, labeled compact MACs, and assigned device serials |
| `ipv4_address` | IPv4 literals outside the RFC 5737 and loopback ranges |
| `internal_hostname`, `absolute_user_path` | Internal DNS suffixes and Unix, macOS, and Windows user or workstation paths |
| `private_firmware_url`, `firmware_download_token` | Firmware URLs with private hosts, path markers or authorization fields, and labeled download tokens |
| `customer_data` | Assigned customer names, identifiers, contact details and record markers |
| `firmware_blob` | Files at least 1 MiB with a firmware-related extension, archive name, or known firmware header |

The scanner decodes JSON documents and complete JSON Lines records before
checking their values. A Stratum URL can identify a pool worker across lines of
a decoded string or across direct strings and string array elements in the same
JSON object. Separate JSON Lines records and nested objects have their own
context.

The scanner writes one JSON record per unallowlisted match, then a summary.
Each record contains a path fingerprint, line number or object marker,
category, value fingerprint, location, severity, and operator action. Both
fingerprints use the first 16 hexadecimal characters of a SHA-256 digest.
To identify a path, hash its candidate-relative name without a trailing newline.
Treat the report as private because a short or predictable value can be guessed
and hashed.

Use RFC 5737 addresses, MACs in the RFC 7042 documentation block, reserved
example domains, and explicit redaction markers in examples and fixtures.
Preserve fixture structure and source provenance. For a suspected live
credential, payout identity, customer record, or private firmware URL, stop
editing that item and send only its redacted finding to the operator.
Credential response and any action on history require a separate operator plan.

The archived source hashes in `previous-work/SANITIZATION-MANIFEST.json`
still identify the original imports. The `release_scan_*` counters and
sanitized hashes record the subsequent edits to the tracked copies.

## Exact allowlist entries

`--tree` uses
[scripts/release/sanitize-allowlist.json](../../scripts/release/sanitize-allowlist.json).
Each entry has exactly four fields. Use the exact repository-relative `path`,
the scanner's `category` and `fingerprint`, and a non-empty `reason` that
explains why the value can stay. Wildcards, duplicate entries, and stale entries
fail the scan. Remove an entry when its last matching occurrence goes away.

Artifact scans start with an empty allowlist. If an artifact needs an exception,
pass `--allowlist` with a list reviewed for that artifact. Use paths relative to
the scanned directory or tarball. Never allowlist suspected live data.
