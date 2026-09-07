#!/usr/bin/env python3
"""Audit the tracked previous-work archive for Issue #4."""

from __future__ import annotations

import ast
import csv
import hashlib
import ipaddress
import json
import re
import stat
import subprocess
import tempfile
import sys
import unittest
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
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
IPV4_CANDIDATE_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?:\d{1,3}\.){3}\d{1,3}(?![A-Za-z0-9_.])"
)
DOCUMENTATION_IPV4 = tuple(
    ipaddress.ip_network(value)
    for value in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")
)
CGNAT_IPV4 = ipaddress.ip_network("100.64.0.0/10")


def has_private_ipv4(text: str) -> bool:
    for match in IPV4_CANDIDATE_RE.finditer(text):
        try:
            address = ipaddress.ip_address(match.group(0))
        except ValueError:
            continue
        if (
            isinstance(address, ipaddress.IPv4Address)
            and not any(address in network for network in DOCUMENTATION_IPV4)
            and (
                address.is_private
                or address.is_link_local
                or address in CGNAT_IPV4
            )
        ):
            return True
    return False

IPV6_CANDIDATE_RE = re.compile(
    r"(?<![0-9A-Za-z_.:])(?:[0-9A-Fa-f]{0,4}:){2,7}"
    r"[0-9A-Fa-f]{0,4}(?![0-9A-Za-z_.:])"
)
DOCUMENTATION_IPV6 = ipaddress.ip_network("2001:db8::/32")


def has_private_ipv6(text: str) -> bool:
    for match in IPV6_CANDIDATE_RE.finditer(text):
        try:
            address = ipaddress.ip_address(match.group(0))
        except ValueError:
            continue
        if (
            isinstance(address, ipaddress.IPv6Address)
            and address not in DOCUMENTATION_IPV6
            and (address.is_private or address.is_link_local)
        ):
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
    r'''(?imx)^\s*(?:\{\s*)?(?:export\s+)?
    (?P<name>['"]?\$?[A-Z_][A-Z0-9_.-]*['"]?)\s*(?P<delimiter>=|:)\s*
    (?:(?P<quote>['"])(?P<quoted>[^'"\r\n]+)(?P=quote)|
    (?P<unquoted>[^\s#;\r\n]+))
    '''
)
SENSITIVE_SECRET_NAME_RE = re.compile(
    r"(?i)(?:password|passwd|secret|token|api[_-]?key)"
)
CLI_SECRET_RE = re.compile(
    r'''(?ix)(?<![A-Z0-9_-])--(?P<name>[A-Z][A-Z0-9_-]*)
    (?:=|\s+)
    (?:(?P<quote>['"])(?P<quoted>[^'"\r\n]+)(?P=quote)|
    (?P<unquoted>[^\s#;\r\n]+))
    '''
)
PASSWORD_MANAGER_RE = re.compile(
    r'''(?ix)\badd_password\s*\(
    [^,\r\n]*,\s*[^,\r\n]*,\s*[^,\r\n]*,\s*
    (?P<quote>['"])(?P<value>[^'"\r\n]+)(?P=quote)\s*\)
    '''
)
SENSITIVE_URL_QUERY_KEYS = {
    "access_token",
    "api_key",
    "apikey",
    "auth",
    "authorization",
    "credential",
    "key",
    "pass",
    "passwd",
    "password",
    "secret",
    "signature",
    "token",
    "user",
    "username",
    "worker",
}
SAFE_URL_HOSTS = {
    "example.com",
    "example.net",
    "example.org",
    "example.test",
    "example.invalid",
}
FIRMWARE_PATH_RE = re.compile(
    r"(?i)(?:firmware|vnish|braiins|luxos|hashcore|\.(?:bin|img|tar|tar\.gz|zip)(?:$|[/?]))"
)
SAFE_EMAIL_DOMAINS = {
    "example.com",
    "example.net",
    "example.org",
    "example.test",
    "example.invalid",
}


def tracked_previous_work() -> dict[str, str]:
    if not (ROOT / ".git").exists():
        tracked: dict[str, str] = {}
        for path in (ROOT / "previous-work").rglob("*"):
            file_mode = path.lstat().st_mode
            if stat.S_ISDIR(file_mode):
                continue
            mode = "120000" if stat.S_ISLNK(file_mode) else (
                "100755" if file_mode & stat.S_IXUSR else "100644"
            )
            tracked[path.relative_to(ROOT).as_posix()] = mode
        return tracked

    completed = subprocess.run(
        ["git", "ls-files", "--stage", "-z", "--", "previous-work"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    tracked: dict[str, str] = {}
    for raw in completed.stdout.split(b"\0"):
        if not raw:
            continue
        metadata, encoded_path = raw.split(b"	", 1)
        tracked[encoded_path.decode("utf-8")] = metadata.split(b" ", 1)[0].decode("ascii")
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


def regular_tracked_path(path: Path, mode: str, root: Path) -> bool:
    if mode not in {"100644", "100755"}:
        return False
    try:
        resolved_root = root.resolve(strict=True)
        path.resolve(strict=True).relative_to(resolved_root)
    except (OSError, ValueError):
        return False
    return not path.is_symlink() and stat.S_ISREG(path.lstat().st_mode)


def synthetic_probes() -> None:
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        root = base / "repo"
        root.mkdir()
        outside = base / "outside"
        outside.write_text("synthetic", encoding="utf-8")
        link = root / "tracked"
        link.symlink_to(outside)
        assert not regular_tracked_path(
            link, "120000", root
        ), "synthetic/path: non-regular tracked path"
        assert not regular_tracked_path(
            link, "100644", root
        ), "synthetic/path: repository escape"
    assert (
        "synthetic/binary", "non-text content"
    ) in content_findings_for(
        "synthetic/binary", b"text\0binary"
    ), "synthetic/binary: non-text content"

    assert (
        "synthetic/password-manager", "hard-coded secret"
    ) in content_findings_for(
        "synthetic/password-manager",
        b'opener.add_password(None, "https://example.invalid/", "operator", "s3cr3t")',
    ), "synthetic/password-manager: hard-coded secret"

    assert (
        "synthetic/unquoted-assignment", "hard-coded secret"
    ) in content_findings_for(
        "synthetic/unquoted-assignment", b"SERVICE_TOKEN=s3cr3t"
    ), "synthetic/unquoted-assignment: hard-coded secret"

    assert (
        "synthetic/placeholder-substring", "hard-coded secret"
    ) in content_findings_for(
        "synthetic/placeholder-substring",
        b'SERVICE_PASSWORD="production-example-secret"',
    ), "synthetic/placeholder-substring: hard-coded secret"
    assert (
        "synthetic/exact-placeholder", "hard-coded secret"
    ) not in content_findings_for(
        "synthetic/exact-placeholder", b'SERVICE_PASSWORD="<REDACTED_SECRET>"'
    ), "synthetic/exact-placeholder: placeholder classification"

    assert (
        "synthetic/link-local-ipv4", "private IPv4 address"
    ) in content_findings_for(
        "synthetic/link-local-ipv4", b"address=169.254.10.20"
    ), "synthetic/link-local-ipv4: private IPv4 address"

    assert (
        "synthetic/private-ipv6", "private IPv6 address"
    ) in content_findings_for(
        "synthetic/private-ipv6", b"address=fd00::1"
    ), "synthetic/private-ipv6: private IPv6 address"

    assert (
        "synthetic/valid-private-ipv4", "private IPv4 address"
    ) in content_findings_for(
        "synthetic/valid-private-ipv4", b"address=10.1.2.3"
    ), "synthetic/valid-private-ipv4: private IPv4 address"
    assert (
        "synthetic/malformed-ipv4", "private IPv4 address"
    ) not in content_findings_for(
        "synthetic/malformed-ipv4", b"address=10.999.999.999"
    ), "synthetic/malformed-ipv4: malformed IPv4 classification"

    assert (
        "synthetic/url-userinfo", "credential-bearing URL"
    ) in content_findings_for(
        "synthetic/url-userinfo", b"url=https://operator:s3cr3t@example.invalid/status"
    ), "synthetic/url-userinfo: credential-bearing URL"

    assert (
        "synthetic/url-query", "credential-bearing URL"
    ) in content_findings_for(
        "synthetic/url-query", b"url=https://example.invalid/status?api_key=s3cr3t"
    ), "synthetic/url-query: credential-bearing URL"

    assert (
        "synthetic/private-firmware-url", "private firmware URL"
    ) in content_findings_for(
        "synthetic/private-firmware-url",
        b"firmware=https://firmware.internal/releases/device-image.bin",
    ), "synthetic/private-firmware-url: private firmware URL"

    assert (
        "synthetic/invalid-utf8", "non-text content"
    ) in content_findings_for(
        "synthetic/invalid-utf8", bytes((255, 254, 253))
    ), "synthetic/invalid-utf8: non-text content"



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


SAFE_SECRET_RE = re.compile(
    r"(?i)(?:redacted|placeholder|example|dummy|"
    r"<(?:redacted|placeholder|example|dummy)"
    r"(?:[_ -](?:secret|password|passwd|token|api[_-]?key))?>|"
    r"\$\{[A-Z_][A-Z0-9_]*\})"
)


def safe_secret(value: str) -> bool:
    return not value or SAFE_SECRET_RE.fullmatch(value) is not None


def unique_json_object(members: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in members:
        if name in result:
            raise ValueError
        result[name] = value
    return result


def reject_json_constant(_: str) -> object:
    raise ValueError


def json_has_hard_coded_secret(
    value: object,
    sensitive: bool = False,
    skip_replacement_counts: bool = False,
) -> bool:
    if isinstance(value, dict):
        return any(
            not (skip_replacement_counts and name == "replacement_counts")
            and json_has_hard_coded_secret(
                member,
                sensitive or SENSITIVE_SECRET_NAME_RE.search(name) is not None,
                skip_replacement_counts,
            )
            for name, member in value.items()
        )
    if isinstance(value, list):
        return any(
            json_has_hard_coded_secret(
                member, sensitive, skip_replacement_counts
            )
            for member in value
        )
    return sensitive and (
        not isinstance(value, str) or not safe_secret(value)
    )


def json_string_leaves(value: object):
    if isinstance(value, dict):
        for member in value.values():
            yield from json_string_leaves(member)
    elif isinstance(value, list):
        for member in value:
            yield from json_string_leaves(member)
    elif isinstance(value, str):
        yield value


def python_has_argparse_secret_default(text: str) -> bool:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_argument"
            and any(
                isinstance(argument, ast.Constant)
                and isinstance(argument.value, str)
                and SENSITIVE_SECRET_NAME_RE.search(argument.value.lstrip("-"))
                for argument in node.args
            )
        ):
            continue
        for keyword in node.keywords:
            if (
                keyword.arg == "default"
                and isinstance(keyword.value, ast.Constant)
                and isinstance(keyword.value.value, str)
                and not safe_secret(keyword.value.value)
            ):
                return True
    return False


def text_findings_for(relative: str, text: str) -> set[tuple[str, str]]:
    findings: set[tuple[str, str]] = set()
    if has_private_ipv4(text):
        findings.add((relative, "private IPv4 address"))
    if has_private_ipv6(text):
        findings.add((relative, "private IPv6 address"))
    hardware = list(MAC_RE.finditer(text))
    for line in text.splitlines():
        if "mac" in line.lower():
            hardware.extend(MAC_KEY_RE.finditer(line))
    if any(not synthetic_hardware_identifier(match.group(0)) for match in hardware):
        findings.add((relative, "non-synthetic hardware identifier"))
    for match in URL_RE.finditer(text):
        try:
            parsed = urlsplit(match.group(0))
            host = (parsed.hostname or "").lower()
        except ValueError:
            findings.add((relative, "malformed URL"))
            continue
        if parsed.scheme.lower() in {"http", "https"} and (
            parsed.username is not None
            or parsed.password is not None
            or any(
                key.lower() in SENSITIVE_URL_QUERY_KEYS
                for key, _ in parse_qsl(parsed.query, keep_blank_values=True)
            )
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
    for match in EMAIL_RE.finditer(text):
        domain = match.group(1).lower()
        if domain not in SAFE_EMAIL_DOMAINS and not domain.endswith(".example.invalid"):
            findings.add((relative, "non-placeholder email"))
    for match in PASSWORD_MANAGER_RE.finditer(text):
        if not safe_secret(match.group("value")):
            findings.add((relative, "hard-coded secret"))
    if PurePosixPath(relative).suffix.lower() == ".py" and python_has_argparse_secret_default(text):
        findings.add((relative, "hard-coded secret"))
    for match in CLI_SECRET_RE.finditer(text):
        value = match.group("quoted") or match.group("unquoted")
        if (
            SENSITIVE_SECRET_NAME_RE.search(match.group("name"))
            and not safe_secret(value)
        ):
            findings.add((relative, "hard-coded secret"))
    for match in SECRET_ASSIGNMENT_RE.finditer(text):
        unquoted = match.group("unquoted")
        value = match.group("quoted") or unquoted
        shell_source = (
            PurePosixPath(relative).suffix in {".sh", ".bash", ".zsh", ".ksh", ".env"}
            or not PurePosixPath(relative).suffix
            or text.startswith("#!/bin/sh")
            or "bash" in text[:80]
        )
        if (
            SENSITIVE_SECRET_NAME_RE.search(match.group("name"))
            and not safe_secret(value)
            and (
                unquoted is None
                or (
                    match.group("delimiter") == ":"
                    and PurePosixPath(relative).suffix in {".yaml", ".yml"}
                )
                or (
                    shell_source
                    and not unquoted.startswith("$")
                    and not any(char in unquoted for char in "([{")
                )
            )
        ):
            findings.add((relative, "hard-coded secret"))
    return findings


def content_findings_for(relative: str, raw: bytes) -> set[tuple[str, str]]:
    findings: set[tuple[str, str]] = set()
    suffix = PurePosixPath(relative).suffix.lower()
    if suffix in {".yaml", ".yml"}:
        findings.add((relative, "unsupported structured content"))
    if b"\0" in raw:
        findings.add((relative, "non-text content"))
        if suffix == ".json":
            findings.add((relative, "invalid structured content"))
        return findings
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        findings.add((relative, "non-text content"))
        if suffix == ".json":
            findings.add((relative, "invalid structured content"))
        return findings

    decoded_strings: tuple[str, ...] = ()
    if suffix == ".json":
        try:
            structured = json.loads(
                text,
                object_pairs_hook=unique_json_object,
                parse_constant=reject_json_constant,
            )
        except (json.JSONDecodeError, ValueError):
            findings.add((relative, "invalid structured content"))
        else:
            if json_has_hard_coded_secret(
                structured,
                skip_replacement_counts=(
                    relative == "previous-work/SANITIZATION-MANIFEST.json"
                ),
            ):
                findings.add((relative, "hard-coded secret"))
            decoded_strings = tuple(json_string_leaves(structured))

    findings.update(text_findings_for(relative, text))
    for decoded in decoded_strings:
        findings.update(text_findings_for(relative, decoded))
    return findings


def content_findings(paths: set[str]) -> list[tuple[str, str]]:
    findings: set[tuple[str, str]] = set()
    for relative in sorted(paths):
        findings.update(content_findings_for(relative, (ROOT / relative).read_bytes()))
    return sorted(findings)


def audit() -> list[tuple[str, str]]:
    synthetic_probes()
    tracked_modes = tracked_previous_work()
    for relative, mode in tracked_modes.items():
        assert safe_relative(relative), f"{relative}: unsafe tracked path"
        assert regular_tracked_path(
            ROOT / relative, mode, ROOT
        ), f"{relative}: non-regular tracked path or repository escape"
    tracked = set(tracked_modes)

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
        assert relative in tracked, f"entry {index}: tracked file missing"
        tracked_path = ROOT / relative
        assert sha256(tracked_path) == entry["sanitized_sha256"], f"entry {index}: sanitized hash mismatch"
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
    def assert_finding(self, relative: str, raw: bytes, category: str) -> None:
        self.assertIn(
            (relative, category),
            content_findings_for(relative, raw),
            f"{relative}: {category}",
        )

    def test_ci_inventory_without_git_metadata(self) -> None:
        global ROOT
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "previous-work"
            archive.mkdir()
            (archive / "public.txt").write_text("public", encoding="utf-8")
            original_root = ROOT
            try:
                ROOT = root
                self.assertEqual(
                    tracked_previous_work(),
                    {"previous-work/public.txt": "100644"},
                )
            finally:
                ROOT = original_root

    def test_archive_audit(self) -> None:
        findings = audit()
        self.assertFalse(
            findings,
            "archive findings: "
            + ", ".join(f"{path}: {category}" for path, category in findings),
        )

    def test_json_api_key_assignment(self) -> None:
        self.assert_finding(
            "synthetic/config.json", b'{"api_key": "s3cr3t"}', "hard-coded secret"
        )

    def test_json_later_member(self) -> None:
        self.assert_finding(
            "synthetic/config.json",
            b'{"safe":"ok","api_key":"s3cr3t"}',
            "hard-coded secret",
        )

    def test_json_nested_list_member(self) -> None:
        self.assert_finding(
            "synthetic/nested.json",
            b'{"safe":[{"api_token":"s3cr3t"}]}',
            "hard-coded secret",
        )

    def test_json_sensitive_values_reject_unsupported_shapes(self) -> None:
        for raw in (b'{"password": 71}', b'{"api_token": ["s3cr3t"]}'):
            with self.subTest(raw=raw):
                self.assert_finding(
                    "synthetic/config.json", raw, "hard-coded secret"
                )

    def test_json_safe_string_is_not_a_secret(self) -> None:
        self.assertNotIn(
            ("synthetic/config.json", "hard-coded secret"),
            content_findings_for("synthetic/config.json", b'{"safe": "ok"}'),
        )

    def test_json_replacement_counts_does_not_bypass_scanning(self) -> None:
        self.assert_finding(
            "synthetic/config.json",
            b'{"replacement_counts": {"password": 71}}',
            "hard-coded secret",
        )

    def test_json_decoded_string_leaves_are_scanned(self) -> None:
        self.assert_finding(
            "synthetic/config.json",
            b'{"address": "10\\u002e1\\u002e2\\u002e3"}',
            "private IPv4 address",
        )
        self.assert_finding(
            "synthetic/config.json",
            b'{"url": "https:\\u002f\\u002foperator:secret@example.invalid/status"}',
            "credential-bearing URL",
        )

    def test_malformed_url_finding_does_not_echo_input(self) -> None:
        sentinel = "DO_NOT_REPORT_71"
        findings = content_findings_for(
            "synthetic/config.txt", f"https://[{sentinel}".encode()
        )
        self.assertEqual(findings, {("synthetic/config.txt", "malformed URL")})
        diagnostics = "\n".join(
            f"FAIL: {path}: {category}" for path, category in findings
        )
        self.assertNotIn(sentinel, diagnostics)

    def test_argparse_password_default(self) -> None:
        self.assert_finding(
            "synthetic/tool.py",
            b'import argparse\nparser = argparse.ArgumentParser()\nparser.add_argument("--password", default="DO_NOT_REPORT_71")\n',
            "hard-coded secret",
        )

    def test_malformed_json_fails_closed(self) -> None:
        self.assert_finding(
            "synthetic/malformed.json",
            b'{"safe":',
            "invalid structured content",
        )

    def test_ambiguous_json_fails_closed(self) -> None:
        self.assert_finding(
            "synthetic/duplicate.json",
            b'{"safe":"ok","safe":"again"}',
            "invalid structured content",
        )
        self.assert_finding(
            "synthetic/constant.json",
            b'{"safe":NaN}',
            "invalid structured content",
        )

    def test_yaml_api_token_assignment(self) -> None:
        self.assert_finding(
            "synthetic/config.yaml", b"api_token: s3cr3t", "hard-coded secret"
        )

    def test_yaml_list_mapping_is_unsupported(self) -> None:
        self.assert_finding(
            "synthetic/config.yaml",
            b"- api_token: s3cr3t\n",
            "unsupported structured content",
        )

    def test_harmless_yaml_is_unsupported(self) -> None:
        self.assert_finding(
            "synthetic/harmless.yml",
            b"safe: ok\n",
            "unsupported structured content",
        )

    def test_cli_password_argument(self) -> None:
        self.assert_finding(
            "synthetic/cli-password", b"tool --password s3cr3t", "hard-coded secret"
        )

    def test_cli_password_equals_argument(self) -> None:
        self.assert_finding(
            "synthetic/cli-password-equals",
            b"tool --password=s3cr3t",
            "hard-coded secret",
        )

    def test_cgnat_ipv4(self) -> None:
        self.assert_finding(
            "synthetic/cgnat-ipv4", b"address=100.64.0.1", "private IPv4 address"
        )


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
