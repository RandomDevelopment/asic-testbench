#!/usr/bin/env python3
"""Scan tracked files or a release artifact for project-specific private data."""

import argparse
from collections import Counter
import gzip
import hashlib
import io
from itertools import chain
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tarfile
from urllib.parse import parse_qsl, unquote, urlsplit
import zlib


VERSION = '1.0.0'
ALLOWLIST = 'scripts/release/sanitize-allowlist.json'
DOCUMENTATION_NETWORKS = tuple(map(ipaddress.IPv4Network, (
    '192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24', '127.0.0.0/8',
)))
IPV4 = re.compile(r'(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?!\w|\.[0-9])')
MAC = re.compile(
    r'(?<![\w:-])(?:[0-9a-f]{2}(?::[0-9a-f]{2}){5}|[0-9a-f]{2}(?:-[0-9a-f]{2}){5}|'
    r'[0-9a-f]{4}(?:\.[0-9a-f]{4}){2})(?![\w:-])', re.I,
)
COMPACT_MAC_KEY = r'(?<![A-Za-z0-9])mac(?:[_-]?address)?'
COMPACT_MAC_LABEL = re.compile(rf'{COMPACT_MAC_KEY}\Z', re.I)
COMPACT_MAC = re.compile(rf'{COMPACT_MAC_KEY}["\x27]?[ \t]*(?:=>|[:=])[ \t]*["\x27]?([0-9a-f]{{12}})\b', re.I)
HOST = re.compile(
    r'(?<![\w.-])(?:[a-z0-9][a-z0-9-]*\.)+(?:internal|local(?:domain)?|lan|corp|home\.arpa)(?![\w-]|\.[\w-])',
    re.I,
)
USER_PATH = re.compile(
    r'(?<![\w.])(?:/(?:home|Users|root|Volumes|mnt)/|/opt/t3code/|[A-Z]:(?:/+|\\+)Users(?:/+|\\+))'
    r'[\w.-]+(?:(?:/+|\\+)[\w.-]+)*', re.I,
)
URL = re.compile(r"""\b(?:stratum(?:\+[a-z0-9]+)?|https?)://[^\s"'\x60<>),;\\]+""", re.I)
STRATUM_URL = re.compile(r'\bstratum(?:\+[a-z0-9]+)?://', re.I)
FIRMWARE_WORD = re.compile(r'firmware|(?:^|/)(?:fw|vnish|braiins|bitmain|whatsminer)(?:[/.?_-]|$)', re.I)
FIRMWARE_NAME = re.compile(r'(?:\.(?:fw|bin|img|itb|ubi|ubifs|nand|trx)|'
                           r'firmware[^/]*\.(?:tar(?:\.gz)?|tgz|zip|gz))$', re.I)
FIRMWARE_MAGIC = (b'\x27\x05\x19\x56', b'UBI#', b'hsqs', b'\xd0\x0d\xfe\xed')
TOKEN_KEYS = frozenset({
    'token', 'download_token', 'firmware_token', 'access_token', 'signature', 'sig',
    'x-amz-signature', 'x-goog-signature', 'x-amz-credential', 'x-goog-credential',
})
FIELD_KEY = (
    r'pool[_-]?(?:[123][_-]?)?(?:user(?:name)?|worker(?:[_-]?name)?)|'
    r'worker(?:[_-]?name)?|(?:payout|wallet)[_-]?address|'
    r'(?:miner[_-]?)?serial(?:[_-]?number)?|'
    r'(?:firmware[_-]?)?download[_-]?token|firmware[_-]?token|'
    r'customer(?:[_-]?(?:id|name|email|phone|address|record|data))?'
)
FIELD_LABEL = re.compile(FIELD_KEY, re.I)
PAYLOAD = re.compile(
    rf'(?<![\w@])(?:"|\x27)?(?P<key>{FIELD_KEY})(?:"|\x27)?'
    r'[ \t]*(?:=>|[:=])[ \t]*(?:"(?P<double>[^"\r\n]+)"|\x27(?P<single>[^\x27\r\n]+)\x27|'
    r'(?P<bare>[\w][\w.@-]+))', re.I,
)
POOL_USER = re.compile(
    r'(?<![\w@-])["\x27]?user(?:name)?["\x27]?[ \t]*(?:=>|[:=])[ \t]*'
    r'(?:"([^"\r\n]+)"|\x27([^\x27\r\n]+)\x27)', re.I,
)
PAYOUT_ADDRESS = re.compile(
    r'(?<![\w-])(?:[13LMD][1-9A-HJ-NP-Za-km-z]{25,34}|(?:bc|ltc)1[02-9ac-hj-np-z]{14,71}|'
    r'0x[0-9a-f]{40})(?![\w-])', re.I,
)
BASE58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
BECH32 = 'qpzry9x8gf2tvdw0s3jn54khce6mua7l'
REVIEW = ('review', 'Verify provenance and replace private data with a documentation value.')
OPERATOR = ('high', 'Stop editing this item and refer the fingerprint to the operator.')
RULES = dict.fromkeys((
    'pool_endpoint', 'pool_worker', 'mac_address', 'serial_number', 'ipv4_address',
    'internal_hostname', 'absolute_user_path',
), REVIEW) | dict.fromkeys((
    'payout_address', 'private_firmware_url', 'firmware_download_token', 'customer_data', 'firmware_blob',
), OPERATOR)


class ScanError(Exception):
    pass


class JsonObject(tuple):
    """Keep duplicate object members available for scanning."""


class ScanTarInfo(tarfile.TarInfo):
    def _proc_member(self, archive):
        # PAX can replace owner names before iteration returns the member.
        self.header_owners = (self.uname, self.gname)
        return super()._proc_member(archive)


def fingerprint(value):
    return hashlib.sha256(value.encode('utf-8', 'surrogateescape')).hexdigest()[:16]


def ipv4_finding(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        return False
    return not any(address in network for network in DOCUMENTATION_NETWORKS)


def documentation_host(host):
    return (host in {'localhost', 'example.com', 'example.org', 'example.net'}
            or host.endswith(('.invalid', '.example', '.localhost', '.example.com', '.example.org', '.example.net'))
            or bool(re.fullmatch(IPV4, host) and not ipv4_finding(host)))


def is_placeholder(value):
    value = value.casefold()
    return (value in {'redacted', 'none', 'null', 'false', 'true', 'unknown', 'n/a'}
            or value.startswith(('<redacted', 'redacted_', 'synthetic-', 'example-', 'fixture-'))
            or documentation_host(value)
            or bool(re.fullmatch(r'[^@\s]+@(?:example\.(?:com|org|net)|[^@\s]+\.invalid)', value)))


def valid_payout(value):
    if value[:2].lower() == '0x':
        return True
    if value.lower().startswith(('bc1', 'ltc1')):
        if not (value.islower() or value.isupper()):
            return False
        prefix, data = value.lower().split('1', 1)
        if not all(char in BECH32 for char in data):
            return False
        checksum = 1
        digits = [ord(char) >> 5 for char in prefix] + [0] + [ord(char) & 31 for char in prefix]
        for digit in digits + [BECH32.index(char) for char in data]:
            top = checksum >> 25
            checksum = (checksum & 0x1ffffff) << 5 ^ digit
            for bit, generator in enumerate((0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3)):
                if top & (1 << bit):
                    checksum ^= generator
        return checksum in {1, 0x2bc830a3}
    number = 0
    for digit in value:
        if digit not in BASE58:
            return False
        number = number * 58 + BASE58.index(digit)
    leading_zeroes = len(value) - len(value.lstrip('1'))
    decoded = b'\0' * leading_zeroes + number.to_bytes((number.bit_length() + 7) // 8, 'big')
    return len(decoded) == 25 and hashlib.sha256(hashlib.sha256(decoded[:-4]).digest()).digest()[:4] == decoded[-4:]


def url_matches(value):
    try:
        url = urlsplit(value)
        host = url.hostname
    except ValueError:
        return
    if not host or not re.fullmatch(r'[a-zA-Z0-9.:-]+', host):
        return
    documented = documentation_host(host)
    if url.scheme.startswith('stratum'):
        if not documented:
            yield 'pool_endpoint', value
        if url.username and not is_placeholder(unquote(url.username)):
            yield 'pool_worker', url.username
    elif FIRMWARE_WORD.search(host + unquote(url.path)) or FIRMWARE_NAME.search(url.path):
        tokens = [token for key, token in parse_qsl(url.query) if key.lower() in TOKEN_KEYS and token]
        if url.password or tokens or (not documented and (
            HOST.fullmatch(host) or IPV4.fullmatch(host)
            or re.search(r'(?:^|[./_-])(?:private|internal|customer|signed)(?:$|[./_-])', host + url.path, re.I)
        )):
            yield 'private_firmware_url', value
        for token in tokens:
            if not is_placeholder(token):
                yield 'firmware_download_token', token


def field_finding(key, value):
    value = value.strip()
    if not value or is_placeholder(value):
        return None
    key = re.sub(r'[_-]', '', key.lower())
    if key.startswith('customer'):
        return 'customer_data', value
    if key.endswith('address'):
        return 'payout_address', value
    if key.endswith('token'):
        return 'firmware_download_token', value
    if 'serial' in key:
        return 'serial_number', value
    return 'pool_worker', value


def reportable_mac(value):
    compact = re.sub(r'[:.-]', '', value).lower()
    return not compact.startswith('00005e0053') and compact not in {'0' * 12, 'f' * 12}


def text_matches(line, *, pool_record=False):
    for match in IPV4.finditer(line):
        value = match[0]
        if ipv4_finding(value):
            yield 'ipv4_address', value
    for match in MAC.finditer(line):
        value = match[0]
        if reportable_mac(value):
            yield 'mac_address', value
    for category, pattern in (('internal_hostname', HOST), ('absolute_user_path', USER_PATH)):
        for match in pattern.finditer(line):
            yield category, match[0]
    for match in URL.finditer(line):
        yield from url_matches(match[0].rstrip('.'))
    for match in PAYOUT_ADDRESS.finditer(line):
        if valid_payout(match[0]):
            yield 'payout_address', match[0]
    for value in COMPACT_MAC.findall(line):
        if reportable_mac(value):
            yield 'mac_address', value
    if pool_record or STRATUM_URL.search(line):
        for match in POOL_USER.finditer(line):
            if finding := field_finding('user', match[1] or match[2]):
                yield finding
    for match in PAYLOAD.finditer(line):
        value = match['double'] or match['single'] or match['bare']
        if match['bare'] and (
            value in {'if', 'Option', 'self', 'str', 'string', 'match'}
            or line[match.end():].startswith(('::', '\\', '(', '<', '[', ')'))
        ):
            continue
        if finding := field_finding(match['key'], value):
            yield finding


def relative_name(path):
    clean = PurePosixPath(path)
    if (clean.is_absolute() or '..' in clean.parts or not clean.parts or '\\' in path
            or re.match(r'^[A-Za-z]:', path) or any(ord(char) < 32 for char in path)):
        raise ScanError('Invalid relative path.')
    return clean.as_posix()


def report_path(path):
    return 'path-sha256-' + fingerprint(path)


def read_allowlist(path):
    if path is None:
        return set()
    try:
        rows = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_fields)
    except (OSError, ValueError, RecursionError):
        raise ScanError('Unable to read allowlist.') from None
    if not isinstance(rows, list):
        raise ScanError('Allowlist must be an array.')
    entries = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {'path', 'category', 'fingerprint', 'reason'}
                or not all(isinstance(value, str) for value in row.values())):
            raise ScanError('Allowlist entry must have four string fields.')
        path, category, digest, reason = (row[key] for key in ('path', 'category', 'fingerprint', 'reason'))
        if (relative_name(path) != path or any(char in path for char in '*?[]')
                or category not in RULES or not re.fullmatch(r'[a-f0-9]{16}', digest) or not reason.strip()):
            raise ScanError('Invalid exact allowlist entry.')
        entry = (path, category, digest)
        if entry in entries:
            raise ScanError('Duplicate allowlist entry.')
        entries.add(entry)
    return entries


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('Duplicate JSON field.')
    return fields


def decode_json(text):
    try:
        # Keep the spelling of numeric IDs and avoid converting huge integers.
        return json.loads(text, object_pairs_hook=JsonObject, parse_int=str, parse_float=str)
    except json.JSONDecodeError:
        return None
    except RecursionError:
        raise ScanError('JSON nesting exceeds the scanner limit.') from None


def json_matches(root):
    pending = [(root, False)]
    while pending:
        node, pool_record = pending.pop()
        if isinstance(node, JsonObject):
            pool_record = pool_record or any(
                isinstance(item, str) and STRATUM_URL.search(item)
                for _, value in node
                for item in (value if isinstance(value, list) else (value,))
            )
            for key, value in node:
                yield from text_matches(key)
                if key == 'pools' and isinstance(value, list):
                    pending.extend(
                        (item, isinstance(item, JsonObject) or (pool_record and isinstance(item, str)))
                        for item in value
                    )
                    continue
                if not isinstance(value, str):
                    pending.append((value, pool_record and isinstance(value, list)))
                    continue
                labeled = None
                if FIELD_LABEL.fullmatch(key) or (pool_record and key.lower() in {'user', 'username'}):
                    labeled = field_finding(key, value)
                elif (COMPACT_MAC_LABEL.search(key)
                      and re.fullmatch(r'[0-9a-f]{12}', value, re.I) and reportable_mac(value)):
                    labeled = ('mac_address', value)
                if labeled:
                    yield labeled
                for line in value.splitlines():
                    for finding in text_matches(line, pool_record=pool_record):
                        if finding != labeled:
                            yield finding
        elif isinstance(node, list):
            pending.extend((item, pool_record and isinstance(item, str)) for item in node)
        elif isinstance(node, str):
            pool_record = pool_record or STRATUM_URL.search(node) is not None
            for line in node.splitlines():
                yield from text_matches(line, pool_record=pool_record)


def file_matches(path, stream, size):
    if stream is None:
        return
    prefix = stream.peek(8192)[:8192]
    if size >= 1 << 20 and (FIRMWARE_NAME.search(path) or prefix.startswith(FIRMWARE_MAGIC)):
        yield 'file', 'firmware_blob', hashlib.file_digest(stream, 'sha256').hexdigest()[:16]
        return
    if prefix.startswith((b'\xff\xfe', b'\xfe\xff')):
        encoding = 'utf-16'
    elif b'\0' not in prefix:
        encoding = 'utf-8-sig'
    else:
        return
    with io.TextIOWrapper(stream, encoding=encoding, errors='replace') as text:
        decoded = None
        if path.lower().endswith('.json') or prefix.decode(encoding, errors='replace').lstrip().startswith(('{', '[')):
            body = text.read()
            decoded = decode_json(body)
            lines = io.StringIO(body)
        else:
            lines = text
        if decoded is not None:
            for category, value in json_matches(decoded):
                yield 'json-field', category, fingerprint(value)
            return
        for line_number, line in enumerate(lines, 1):
            record = decode_json(line) if line.lstrip().startswith(('{', '[', '"')) else None
            matches = json_matches(record) if record is not None else text_matches(line)
            for category, value in matches:
                yield line_number, category, fingerprint(value)


def path_entries(root, paths, *, directories=False):
    checked_parents = set()
    for name in paths:
        path = root / name
        # A tracked parent replaced by a symlink must not redirect the scan outside the tree.
        if path.parent not in checked_parents:
            if path.parent.resolve() != path.parent:
                raise ScanError('A parent directory is a symbolic link.')
            checked_parents.add(path.parent)
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            target = os.readlink(path).encode('utf-8', 'surrogateescape')
            with io.BufferedReader(io.BytesIO(target)) as stream:
                yield name, stream, len(target), ()
        elif stat.S_ISREG(info.st_mode):
            with path.open('rb') as stream:
                yield name, stream, info.st_size, ()
        elif directories and stat.S_ISDIR(info.st_mode):
            yield name, None, 0, ()
        else:
            raise ScanError('Unsupported filesystem entry.')


def tracked_entries():
    root = Path(os.fsdecode(subprocess.check_output(
        ['git', 'rev-parse', '--show-toplevel'], stderr=subprocess.DEVNULL,
    ).removesuffix(b'\n'))).resolve()
    paths = subprocess.check_output(
        ['git', 'ls-files', '--cached', '-z'], cwd=root, stderr=subprocess.DEVNULL,
    )
    return root, path_entries(root, sorted({relative_name(os.fsdecode(name))
                                           for name in paths.split(b'\0') if name}))


def artifact_entries(artifact):
    if artifact.is_dir():
        root = artifact.resolve()
        def raise_walk_error(error):
            raise error
        paths = (PurePosixPath(Path(directory).relative_to(root), name).as_posix()
                 for directory, dirs, files in os.walk(root, onerror=raise_walk_error)
                 for name in sorted(files + dirs))
        yield from path_entries(root, (relative_name(name) for name in paths), directories=True)
        return
    with gzip.open(artifact, 'rb') as compressed, tarfile.open(
        fileobj=compressed, mode='r:', tarinfo=ScanTarInfo,
    ) as archive:
        names = set()
        for member in archive:
            name = '.' if member.isdir() and member.name in {'.', './'} else relative_name(member.name)
            if name in names:
                raise ScanError('Duplicate archive path.')
            names.add(name)
            metadata = list(dict.fromkeys((*member.header_owners, member.uname, member.gname)))
            metadata.extend(f'{key}: {value}' for key, value in member.pax_headers.items()
                            if key not in {'path', 'linkpath', 'uname', 'gname'})
            if member.isdir():
                yield name, None, 0, metadata
            elif member.issym() or member.islnk():
                target = member.linkname.encode('utf-8', 'surrogateescape')
                with io.BufferedReader(io.BytesIO(target)) as stream:
                    yield name, stream, len(target), metadata
            elif member.isfile():
                with archive.extractfile(member) as stream:
                    yield name, stream, member.size, metadata
            else:
                raise ScanError('Unsupported archive entry.')
        # TarFile.next() also returns None after some invalid headers.
        compressed.seek(archive.offset)
        if compressed.read(2 * tarfile.BLOCKSIZE) != bytes(2 * tarfile.BLOCKSIZE):
            raise ScanError('Invalid archive terminator.')
        while chunk := compressed.read(65536):
            if chunk.strip(b'\0'):
                raise ScanError('Unexpected data after the archive.')


def scan(entries, location, allowed):
    seen = set()
    counts = Counter()
    blocked = Counter()
    for path, stream, size, metadata in entries:
        path_findings = (('path', category, fingerprint(value)) for category, value in text_matches(path))
        metadata_findings = (('tar-metadata', category, fingerprint(value))
                             for field in metadata for category, value in text_matches(field))
        for location_id, category, digest in chain(path_findings, metadata_findings, file_matches(path, stream, size)):
            counts[category] += 1
            entry = (path, category, digest)
            if entry in allowed:
                seen.add(entry)
                continue
            blocked[category] += 1
            severity, action = RULES[category]
            locator = 'line' if isinstance(location_id, int) else 'object'
            print(json.dumps({'path': report_path(path), locator: location_id,
                              'category': category, 'fingerprint': digest, 'location': location,
                              'severity': severity, 'action': action}))
    print(json.dumps({'location': location, 'counts': dict(sorted(counts.items())),
                      'unallowlisted': dict(sorted(blocked.items()))}))
    if stale := allowed - seen:
        for path, category, digest in sorted(stale):
            print(json.dumps({'path': report_path(path), 'object': 'allowlist', 'category': category,
                              'fingerprint': digest, 'location': location, 'severity': 'review',
                              'action': 'Remove the stale allowlist entry.'}), file=sys.stderr)
        return 2
    return int(bool(blocked))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument('--tree', action='store_true')
    selector.add_argument('--artifact', type=Path, metavar='DIR_OR_TAR_GZ')
    parser.add_argument('--allowlist', type=Path)
    parser.add_argument('--version', action='version', version=VERSION)
    args = parser.parse_args()
    try:
        if args.tree:
            root, entries = tracked_entries()
            return scan(entries, 'current', read_allowlist(args.allowlist or root / ALLOWLIST))
        return scan(artifact_entries(args.artifact), 'artifact', read_allowlist(args.allowlist))
    except ScanError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, EOFError, ValueError, tarfile.TarError, subprocess.SubprocessError, zlib.error):
        print('Scan could not read the input.', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
