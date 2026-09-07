#!/usr/bin/env python3
"""Audit the tracked previous-work archive for Issue #4."""

from __future__ import annotations

import csv
import hashlib
import ipaddress
import json
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "previous-work/SANITIZATION-MANIFEST.json"
GENERATED_ROOTS = (
    "previous-work/scripts/full-sanitized/",
    "previous-work/skills/history/full-sanitized/",
)
ARCHIVE_COUNTS = {
    "script": 86,
    "skill_previous_version": 38,
    "skill_proposal": 61,
    "skill_snapshot": 6,
}
MANIFEST_KEYS = {
    "schema",
    "sanitizer_version",
    "source_script_count",
    "archive_counts",
    "entries",
}
ENTRY_KEYS = {
    "archive_class",
    "path",
    "logical_source_path",
    "source_sha256",
    "sanitized_sha256",
    "replacement_counts",
}
GENERATED_METADATA = {
    "previous-work/scripts/full-sanitized/README.md",
    "previous-work/scripts/full-sanitized/VERSION-GROUPS.tsv",
    "previous-work/skills/history/full-sanitized/README.md",
    "previous-work/skills/history/full-sanitized/PROPOSAL-VERSION-GROUPS.tsv",
}
OUTSIDE_MANIFEST = {
    "previous-work/README.md",
    "previous-work/SANITIZATION-MANIFEST.json",
    *GENERATED_METADATA,
    "previous-work/scripts/report-pipeline/README.md",
    "previous-work/scripts/report-pipeline/build_miner_report_params.py",
    "previous-work/scripts/report-pipeline/examples/s19j-pro-96t-pass.json",
    "previous-work/scripts/report-pipeline/fetch_miner_snapshot.py",
    "previous-work/scripts/report-pipeline/render_miner_report.py",
    "previous-work/skills/README.md",
    "previous-work/skills/history/skill-workshop-index.tsv",
    "previous-work/skills/snapshots/2026-08-22/asic-rs/SKILL.md",
    "previous-work/skills/snapshots/2026-08-22/miner-testing/SKILL.md",
    "previous-work/skills/snapshots/2026-08-22/windows11games-game-control/SKILL.md",
}
SHA256_RE = re.compile(r"[0-9a-f]{64}")
IPV4_RE = re.compile(r"(?<![A-Za-z0-9_.])(?:\d{1,3}\.){3}\d{1,3}(?![A-Za-z0-9_.])")
DOCUMENTATION_NETWORKS = tuple(
    ipaddress.ip_network(value)
    for value in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")
)


def has_operational_ipv4(text: str) -> bool:
    for match in IPV4_RE.finditer(text):
        try:
            address = ipaddress.ip_address(match.group())
        except ValueError:
            continue
        if address.is_private and not any(address in network for network in DOCUMENTATION_NETWORKS):
            return True
    return False
MAC_RE = re.compile(r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b")
MAC_KEY_RE = re.compile(r"(?i)(?<![0-9a-f-])\b[0-9a-f]{12}\b(?![0-9a-f])")
URL_RE = re.compile(r"(?i)\b(?:https?|stratum(?:\+tcp)?)://[A-Za-z0-9._~:/?#\[\]@!$&()*+,;=%-]+")
EMAIL_RE = re.compile(r"(?i)\b[A-Z0-9._%+-]+@([A-Z0-9.-]+\.[A-Z]{2,})\b")
ACCOUNT_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[13][a-km-zA-HJ-NP-Z1-9]{25,34}|"
    r"bc1[ac-hj-np-z02-9]{11,71}|ltc1[ac-hj-np-z02-9]{11,71}|"
    r"[LMD][a-km-zA-HJ-NP-Z1-9]{25,50}|0x[0-9a-fA-F]{40})"
    r"(?![A-Za-z0-9])"
)
SECRET_ASSIGNMENT_RE = re.compile(
    r"(?im)^\s*(?:export\s+)?[A-Z_][A-Z0-9_.-]*"
    r"(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY)[A-Z0-9_.-]*"
    r'\s*=\s*([\'"])([^\'"\r\n]+)\1'
)
PASSWORD_MANAGER_RE = re.compile(
    r'''(?ix)\badd_password\s*\(
    [^,\r\n]*,\s*[^,\r\n]*,\s*[^,\r\n]*,\s*
    (?P<quote>['"])(?P<value>[^'"\r\n]+)(?P=quote)\s*\)
    '''
)
SENSITIVE_URL_QUERY_KEYS = {"api_key", "password", "secret", "token", "user", "username", "worker"}
SAFE_URL_HOSTS = {"example.com", "example.net", "example.org", "example.test", "example.invalid"}
FIRMWARE_PATH_RE = re.compile(r"(?i)(?:firmware|vnish|braiins|luxos|hashcore|\.(?:bin|img|zip)(?:$|[/?]))")
REMEDIATED_SOURCE_HASHES = {
    "previous-work/scripts/full-sanitized/openclaw-vm111/asic-rs-cleanup-artifact/scripts/whatsminer_v2_power_off.py": "3c02bd05668ada90fa73058d000b79845df5ce730adfd8c2f92af3697a2f4a96",
    "previous-work/scripts/full-sanitized/openclaw-vm111/asic-rs-cleanup-artifact/scripts/whatsminer_v3_service.py": "e5758a564f537a1a8f2b4363d4c601d195d83404ded08027c653476c7e6fe84d",
}
DEFAULT_CREDENTIAL_REPLACEMENT_COUNTS = {
    "previous-work/scripts/full-sanitized/openclaw-vm111/workspace-scripts/miner_provision_pyasic.py": 3,
    "previous-work/scripts/full-sanitized/openclaw-vm111/workspace-scripts/miner_scan.sh": 1,
    "previous-work/scripts/full-sanitized/openclaw-vm111/workspace-scripts/pool_fix.py": 3,
}
SAFE_EMAIL_DOMAINS = {
    "example.com",
    "example.net",
    "example.org",
    "example.test",
    "example.invalid",
}
SENSITIVE_STRUCTURED_KEYS = {
    "api_key",
    "api_token",
    "password",
    "passwd",
    "pw",
    "secret",
    "token",
}
KNOWN_DEFAULT_CREDENTIAL_RE = re.compile(
    r'''(?ix)
    (?:["'](?:password|passwd|pw)["']\s*:\s*|
    [A-Z_]*(?:PASSWORD|PASSWD|PW)[A-Z_]*\s*=\s*)
    (?P<quote>["'])admin(?P=quote)
    '''
)


def reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate manifest key: {key}")
        result[key] = value
    return result


def has_unsafe_structured_secret(value: object) -> bool:
    if isinstance(value, dict):
        return any(
            (
                key.lower() in SENSITIVE_STRUCTURED_KEYS
                and (not isinstance(item, str) or not safe_secret(item))
            )
            or has_unsafe_structured_secret(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(has_unsafe_structured_secret(item) for item in value)
    return False


def tracked_previous_work() -> dict[str, str]:
    if not (ROOT / ".git").exists():
        tracked = {}
        for path in (ROOT / "previous-work").rglob("*"):
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                continue
            tracked[path.relative_to(ROOT).as_posix()] = "120000" if stat.S_ISLNK(mode) else "100644"
        return tracked

    completed = subprocess.run(
        ["git", "ls-files", "--stage", "-z", "--", "previous-work"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    tracked = {}
    for raw in completed.stdout.split(b"\0"):
        if raw:
            metadata, path = raw.split(b"\t", 1)
            tracked[path.decode()] = metadata.split(b" ", 1)[0].decode()
    return tracked


def safe_relative(value: object) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = PurePosixPath(value)
    return (
        not path.is_absolute()
        and value == path.as_posix()
        and all(part not in {"", ".", ".."} for part in path.parts)
    )


def regular_archive_file(relative: str, mode: str) -> bool:
    path = ROOT / relative
    if mode not in {"100644", "100755"} or path.is_symlink():
        return False
    try:
        path.resolve(strict=True).relative_to(ROOT.resolve(strict=True))
    except (OSError, ValueError):
        return False
    return stat.S_ISREG(path.lstat().st_mode)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_version_groups(relative: str) -> dict[str, tuple[str, ...]]:
    with (ROOT / relative).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle, delimiter="\t"))
    assert rows and rows[0] == ["source_sha256", "copy_count", "tracked_paths"], (
        f"{relative}: unexpected header"
    )
    groups: dict[str, tuple[str, ...]] = {}
    for number, row in enumerate(rows[1:], 2):
        assert len(row) == 3, f"{relative}:{number}: expected three columns"
        source_hash, copy_count, joined_paths = row
        assert SHA256_RE.fullmatch(source_hash), f"{relative}:{number}: invalid source hash"
        assert source_hash not in groups, f"{relative}:{number}: duplicate source hash"
        paths = tuple(joined_paths.split(";"))
        assert paths == tuple(sorted(set(paths))), f"{relative}:{number}: paths are not sorted and unique"
        assert copy_count.isdecimal() and int(copy_count) == len(paths), (
            f"{relative}:{number}: copy count mismatch"
        )
        groups[source_hash] = paths
    return groups


def expected_version_groups(entries: list[dict[str, object]], archive_class: str) -> dict[str, tuple[str, ...]]:
    grouped: defaultdict[str, list[str]] = defaultdict(list)
    for entry in entries:
        if entry["archive_class"] == archive_class:
            grouped[str(entry["source_sha256"])].append(str(entry["path"]))
    return {source_hash: tuple(sorted(paths)) for source_hash, paths in grouped.items()}


def synthetic_hardware_identifier(value: str) -> bool:
    compact = re.sub(r"[:-]", "", value).lower()
    return compact == "0" * 12 or compact.startswith("02000000")


def safe_secret(value: str) -> bool:
    return bool(
        not value
        or re.fullmatch(r"(?i)(?:<REDACTED_SECRET>|\$\{[A-Z_][A-Z0-9_]*\}|placeholder|dummy)", value)
    )


def content_findings(paths: set[str]) -> list[tuple[str, str]]:
    findings = set()
    for relative in sorted(paths):
        raw = (ROOT / relative).read_bytes()
        if b"\0" in raw:
            findings.add((relative, "non-text content"))
            continue
        try:
            text = raw.decode()
        except UnicodeDecodeError:
            findings.add((relative, "non-text content"))
            continue
        if Path(relative).suffix.lower() == ".json":
            structured = json.loads(text, object_pairs_hook=reject_duplicate_keys)
            if has_unsafe_structured_secret(structured):
                findings.add((relative, "hard-coded secret"))
        elif Path(relative).suffix.lower() in {".py", ".sh"}:
            if KNOWN_DEFAULT_CREDENTIAL_RE.search(text):
                findings.add((relative, "hard-coded secret"))
        if has_operational_ipv4(text):
            findings.add((relative, "operational network value"))
        hardware = list(MAC_RE.finditer(text))
        for line in text.splitlines():
            if "mac" in line.lower():
                hardware.extend(MAC_KEY_RE.finditer(line))
        if any(not synthetic_hardware_identifier(match.group()) for match in hardware):
            findings.add((relative, "customer or hardware identifier"))
        for match in URL_RE.finditer(text):
            parsed = urlsplit(match.group())
            host = (parsed.hostname or "").lower()
            if parsed.username or parsed.password or any(
                key.lower() in SENSITIVE_URL_QUERY_KEYS
                for key, _ in parse_qsl(parsed.query, keep_blank_values=True)
            ):
                findings.add((relative, "credential-bearing URL"))
            if parsed.scheme.lower().startswith("stratum") and not host.endswith("example.invalid"):
                findings.add((relative, "live pool"))
            if host in {"drive.google.com", "docs.google.com"}:
                findings.add((relative, "private source link"))
            if (
                parsed.scheme.lower() in {"http", "https"}
                and host not in SAFE_URL_HOSTS
                and not host.endswith(".example.invalid")
                and FIRMWARE_PATH_RE.search(parsed.path + "?" + parsed.query)
            ):
                findings.add((relative, "private firmware URL"))
        if ACCOUNT_RE.search(text):
            findings.add((relative, "cryptocurrency account"))
        if any(
            match.group(1).lower() not in SAFE_EMAIL_DOMAINS
            and not match.group(1).lower().endswith(".example.invalid")
            for match in EMAIL_RE.finditer(text)
        ):
            findings.add((relative, "customer email"))
        if any(not safe_secret(match.group(2)) for match in SECRET_ASSIGNMENT_RE.finditer(text)):
            findings.add((relative, "hard-coded secret"))
        if any(not safe_secret(match.group("value")) for match in PASSWORD_MANAGER_RE.finditer(text)):
            findings.add((relative, "hard-coded secret"))
    return sorted(findings)

def audit() -> list[tuple[str, str]]:
    tracked_modes = tracked_previous_work()
    for relative, mode in tracked_modes.items():
        assert safe_relative(relative), f"{relative}: unsafe tracked path"
        assert regular_archive_file(relative, mode), f"{relative}: unsafe tracked file"
    tracked = set(tracked_modes)

    manifest = json.loads(
        MANIFEST.read_text(encoding="utf-8"),
        object_pairs_hook=reject_duplicate_keys,
    )
    assert set(manifest) == MANIFEST_KEYS, "manifest top-level keys differ from schema"
    assert manifest["schema"] == "asic-testbench.sanitized-archive-manifest.v1", "manifest schema differs"
    assert isinstance(manifest["sanitizer_version"], str) and manifest["sanitizer_version"], "sanitizer version missing"
    assert manifest["source_script_count"] == 86, "source script count differs"
    assert manifest["archive_counts"] == ARCHIVE_COUNTS, "archive counts differ"

    entries = manifest["entries"]
    assert isinstance(entries, list) and len(entries) == 191, "manifest entry count differs"
    assert all(isinstance(entry, dict) for entry in entries), "manifest entries must be objects"
    assert Counter(entry.get("archive_class") for entry in entries) == ARCHIVE_COUNTS, "entry class counts differ"

    paths: list[str] = []
    for index, entry in enumerate(entries):
        assert isinstance(entry, dict) and set(entry) == ENTRY_KEYS, f"entry {index}: keys differ from schema"
        assert safe_relative(entry["path"]), f"entry {index}: unsafe tracked path"
        assert safe_relative(entry["logical_source_path"]), f"entry {index}: unsafe logical source path"
        relative = str(entry["path"])
        expected_root = GENERATED_ROOTS[0] if entry["archive_class"] == "script" else GENERATED_ROOTS[1]
        assert relative.startswith(expected_root), f"entry {index}: path outside class root"
        assert SHA256_RE.fullmatch(str(entry["source_sha256"])), f"entry {index}: invalid source hash"
        assert SHA256_RE.fullmatch(str(entry["sanitized_sha256"])), f"entry {index}: invalid sanitized hash"
        replacements = entry["replacement_counts"]
        assert isinstance(replacements, dict), f"entry {index}: replacement counts must be an object"
        assert all(
            isinstance(category, str)
            and category
            and isinstance(count, int)
            and not isinstance(count, bool)
            and count >= 0
            for category, count in replacements.items()
        ), f"entry {index}: invalid replacement count"
        assert relative in tracked, f"entry {index}: tracked file missing"
        assert sha256(ROOT / relative) == entry["sanitized_sha256"], f"entry {index}: sanitized hash mismatch"
        if relative in REMEDIATED_SOURCE_HASHES:
            assert entry["source_sha256"] == REMEDIATED_SOURCE_HASHES[relative], f"entry {index}: source provenance changed"
            assert entry["replacement_counts"].get("cli_secret") == 1, f"entry {index}: password remediation missing"
            assert 'default="<REDACTED_SECRET>"' in (ROOT / relative).read_text(), f"entry {index}: password default not sanitized"
        if relative in DEFAULT_CREDENTIAL_REPLACEMENT_COUNTS:
            expected_secret_count = DEFAULT_CREDENTIAL_REPLACEMENT_COUNTS[relative]
            assert replacements.get("secret_assignment") == expected_secret_count, (
                f"entry {index}: default credential replacement count differs"
            )
            assert (ROOT / relative).read_text().count("<REDACTED_SECRET>") == expected_secret_count, (
                f"entry {index}: default credential placeholder count differs"
            )
        paths.append(relative)
    assert len(paths) == len(set(paths)), "manifest paths are not unique"

    manifest_paths = set(paths)
    generated_tracked = {path for path in tracked if path.startswith(GENERATED_ROOTS)}
    assert generated_tracked - GENERATED_METADATA == manifest_paths, "generated archive coverage differs from manifest"
    assert tracked - manifest_paths == OUTSIDE_MANIFEST, "intentional files outside manifest differ"

    assert load_version_groups(
        "previous-work/scripts/full-sanitized/VERSION-GROUPS.tsv"
    ) == expected_version_groups(entries, "script"), "script version-group index differs"
    assert load_version_groups(
        "previous-work/skills/history/full-sanitized/PROPOSAL-VERSION-GROUPS.tsv"
    ) == expected_version_groups(entries, "skill_proposal"), "proposal version-group index differs"

    proposal_index = ROOT / "previous-work/skills/history/skill-workshop-index.tsv"
    with proposal_index.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        assert reader.fieldnames == ["proposal_id", "status", "created_at", "goal"], "proposal index header differs"
        rows = list(reader)
    assert len(rows) == 61, "proposal index entry count differs"
    proposal_ids = [row["proposal_id"] for row in rows]
    assert len(proposal_ids) == len(set(proposal_ids)), "proposal index IDs are not unique"
    assert all(re.fullmatch(r"[a-z0-9][a-z0-9-]*", proposal_id) for proposal_id in proposal_ids), "proposal index contains unsafe ID"
    assert Counter(row["status"] for row in rows) == {
        "applied": 40,
        "quarantined": 4,
        "rejected": 12,
        "stale": 5,
    }, "proposal status totals differ"
    assert all(row["created_at"] and row["goal"] for row in rows), "proposal index contains an empty field"
    manifest_proposal_ids = {
        PurePosixPath(str(entry["path"])).parent.name
        for entry in entries
        if entry["archive_class"] == "skill_proposal"
    }
    assert set(proposal_ids) == manifest_proposal_ids, "proposal index coverage differs from manifest"

    return content_findings(tracked)


class PreviousWorkArchiveTests(unittest.TestCase):
    def test_archive_audit(self) -> None:
        self.assertEqual(audit(), [])

    def test_rejects_duplicate_manifest_keys(self) -> None:
        duplicate = MANIFEST.read_text().replace(
            '{\n  "schema":',
            '{\n  "schema": "discarded-first-value",\n  "schema":',
            1,
        )
        with tempfile.NamedTemporaryFile("w", suffix=".json") as handle:
            handle.write(duplicate)
            handle.flush()
            with patch(f"{__name__}.MANIFEST", Path(handle.name)):
                with self.assertRaisesRegex(ValueError, "duplicate manifest key"):
                    audit()

    def test_rejects_known_default_credential_in_structured_content(self) -> None:
        cases = {
            "sample.json": '{"pw": "admin"}',
            "sample.py": 'credentials = {"pw": "admin"}',
            "sample.sh": 'DEFAULT_PW="admin"',
        }
        for relative, content in cases.items():
            with self.subTest(relative=relative), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / relative).write_text(content)
                with patch(f"{__name__}.ROOT", root):
                    self.assertEqual(content_findings({relative}), [(relative, "hard-coded secret")])


def main() -> int:
    try:
        findings = audit()
    except (
        AssertionError,
        csv.Error,
        json.JSONDecodeError,
        OSError,
        subprocess.CalledProcessError,
        ValueError,
    ) as exc:
        print(f"FAIL: archive structure: {exc}")
        return 1
    if findings:
        for path, category in findings:
            print(f"FAIL: {path}: {category}")
        return 1
    print("PASS: previous-work archive structure, provenance, and tracked content")
    return 0


if __name__ == "__main__":
    sys.exit(main())
