#!/usr/bin/env python3
"""Audit the tracked previous-work archive for Issue #4."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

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
PRIVATE_IPV4_RE = re.compile(
    r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|"
    r"172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"
)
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
SAFE_EMAIL_DOMAINS = {
    "example.com",
    "example.net",
    "example.org",
    "example.test",
    "example.invalid",
}


def tracked_previous_work() -> set[str]:
    completed = subprocess.run(
        ["git", "ls-files", "-z", "--", "previous-work"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return {
        raw.decode("utf-8")
        for raw in completed.stdout.split(b"\0")
        if raw
    }


def safe_relative(value: object) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = PurePosixPath(value)
    return (
        not path.is_absolute()
        and value == path.as_posix()
        and all(part not in {"", ".", ".."} for part in path.parts)
    )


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
    lowered = value.lower()
    return (
        not value
        or "redacted" in lowered
        or "placeholder" in lowered
        or "example" in lowered
        or "dummy" in lowered
        or (value.startswith("<") and value.endswith(">"))
        or (value.startswith("${") and value.endswith("}"))
    )


def content_findings(paths: set[str]) -> list[tuple[str, str]]:
    findings: set[tuple[str, str]] = set()
    for relative in sorted(paths):
        path = ROOT / relative
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if b"\0" in raw:
            continue
        text = raw.decode("utf-8", errors="replace")
        if PRIVATE_IPV4_RE.search(text):
            findings.add((relative, "private IPv4 address"))
        hardware = list(MAC_RE.finditer(text))
        for line in text.splitlines():
            if "mac" in line.lower():
                hardware.extend(MAC_KEY_RE.finditer(line))
        if any(not synthetic_hardware_identifier(match.group(0)) for match in hardware):
            findings.add((relative, "non-synthetic hardware identifier"))
        for match in URL_RE.finditer(text):
            value = match.group(0)
            parsed = urlsplit(value)
            host = (parsed.hostname or "").lower()
            if parsed.scheme.lower().startswith("stratum") and not host.endswith("example.invalid"):
                findings.add((relative, "live pool"))
            if host in {"drive.google.com", "docs.google.com"}:
                findings.add((relative, "private source link"))
        if ACCOUNT_RE.search(text):
            findings.add((relative, "cryptocurrency account"))
        for match in EMAIL_RE.finditer(text):
            domain = match.group(1).lower()
            if domain not in SAFE_EMAIL_DOMAINS and not domain.endswith(".example.invalid"):
                findings.add((relative, "non-placeholder email"))
        for match in SECRET_ASSIGNMENT_RE.finditer(text):
            if not safe_secret(match.group(2)):
                findings.add((relative, "hard-coded secret"))
    return sorted(findings)


def audit() -> list[tuple[str, str]]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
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
        tracked_path = ROOT / relative
        assert tracked_path.is_file(), f"entry {index}: tracked file missing"
        assert sha256(tracked_path) == entry["sanitized_sha256"], f"entry {index}: sanitized hash mismatch"
        paths.append(relative)
    assert len(paths) == len(set(paths)), "manifest paths are not unique"

    tracked = tracked_previous_work()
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


def main() -> int:
    try:
        findings = audit()
    except (AssertionError, csv.Error, json.JSONDecodeError, OSError, subprocess.CalledProcessError) as exc:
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
