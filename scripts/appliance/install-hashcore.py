#!/usr/bin/env python3
"""Install the vendor-supplied HashCore CLI on an appliance."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import tempfile
import time
from urllib.parse import urlsplit
import zipfile

release_dir = Path('/usr/lib/testbench-release')
if not (release_dir / 'feed.py').is_file():
    release_dir = Path(__file__).resolve().parent
sys.path.insert(0, str(release_dir))
from feed import BoundedResponseReader, admit_destination, policy_command, public_addresses

METADATA = release_dir / 'hashcore-toolkit.json'
MAX_ARCHIVE = 50 * 1024 * 1024


def metadata():
    def unique(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError('Duplicate HashCore provenance field')
        return values

    record = json.loads(METADATA.read_bytes(), object_pairs_hook=unique)
    expected = {'id', 'vendor', 'product', 'version', 'platform', 'source_class', 'url', 'filename',
                'archive_sha256', 'cli_sha256', 'verification', 'license', 'reviewed_by', 'acquired_at'}
    if (set(record) != expected or record['id'] != 'hashcore-toolkit-linux-x64-1.7.5'
            or record['vendor'] != 'HashCore' or record['platform'] != 'linux-x64'
            or record['source_class'] != 'vendor-download' or record['version'] != '1.7.5+263'
            or any(not isinstance(record[key], str) or not record[key] for key in expected)
            or any(not re.fullmatch(r'[a-f0-9]{64}', record[key]) for key in ('archive_sha256', 'cli_sha256'))):
        raise ValueError('Invalid HashCore provenance record')
    parsed = urlsplit(record['url'])
    if (parsed.scheme != 'https' or parsed.netloc != 'hashcore.s3.eu-central-1.amazonaws.com'
            or parsed.path != '/toolkit/release/' + record['filename'] or parsed.query or parsed.fragment
            or record['filename'] != 'HashcoreToolkit-1.7.5-Linux_x64.zip'):
        raise ValueError('Invalid HashCore download URL')
    return record


def download(record, output):
    host = 'hashcore.s3.eu-central-1.amazonaws.com'
    deadline = time.monotonic() + 180

    def remaining():
        budget = deadline - time.monotonic()
        if budget <= 0:
            raise TimeoutError('HashCore download deadline exceeded')
        return min(budget, 20)

    addresses = public_addresses(host, 443, remaining())
    policy = policy_command(release_dir, Path('/var/lib/testbench/instance'))
    deadline, wire_limit = admit_destination('artifact_acquisition', host, 443, addresses, deadline, policy)
    address = min(addresses, key=lambda item: ':' in item)
    raw = socket.create_connection((address, 443), timeout=remaining())
    try:
        peer = raw.getpeername()
        if tuple(peer[:2]) != (address, 443):
            raise ValueError('HashCore peer mismatch')
        admit_destination('artifact_acquisition', host, 443, addresses, deadline, policy, list(peer[:2]))
        raw.settimeout(remaining())
        secured = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
    except Exception:
        raw.close()
        raise
    connection = http.client.HTTPSConnection(host, 443, timeout=remaining())
    connection.sock = secured
    try:
        secured.settimeout(remaining())
        connection.request('GET', urlsplit(record['url']).path, headers={'Accept-Encoding': 'identity', 'Connection': 'close'})
        reader = BoundedResponseReader(secured, min(wire_limit, MAX_ARCHIVE + 131072), remaining)
        with http.client.HTTPResponse(reader) as response:
            response.begin()
            if response.status != 200 or response.getheader('Content-Encoding', 'identity').lower() != 'identity':
                raise ValueError('HashCore download rejected')
            size = 0
            while block := response.read1(min(65536, MAX_ARCHIVE - size + 1)):
                remaining()
                size += len(block)
                if size > MAX_ARCHIVE:
                    raise ValueError('HashCore download exceeds size limit')
                output.write(block)
    finally:
        connection.close()


def install(archive, destination):
    record = metadata()
    with archive.open('rb') as source, tempfile.TemporaryFile() as snapshot:
        digest = hashlib.sha256()
        size = 0
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_ARCHIVE:
                raise ValueError('HashCore archive exceeds size limit')
            digest.update(chunk)
            snapshot.write(chunk)
        if digest.hexdigest() != record['archive_sha256']:
            raise ValueError('HashCore archive checksum does not match version 1.7.5')
        snapshot.seek(0)
        with zipfile.ZipFile(snapshot) as package:
            binary = package.read('lib/toolkit_cli')
        if hashlib.sha256(binary).hexdigest() != record['cli_sha256']:
            raise ValueError('HashCore CLI checksum does not match provenance record')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(binary)
            stream.flush()
            os.fchmod(stream.fileno(), 0o755)
            os.fsync(stream.fileno())
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)


def ensure_installed(destination):
    record = metadata()
    if destination.is_file() and not destination.is_symlink():
        with destination.open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() == record['cli_sha256']:
                destination.chmod(0o755)
                return
    with tempfile.TemporaryDirectory(prefix='testbench-hashcore-') as directory:
        archive = Path(directory) / 'hashcore.zip'
        with archive.open('wb') as output:
            download(record, output)
        install(archive, destination)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path, nargs='?', help='Optional HashcoreToolkit-1.7.5-Linux_x64.zip from HashCore')
    args = parser.parse_args()
    destination = Path('/usr/local/bin/hashcore-toolkit-cli')
    if args.archive:
        install(args.archive, destination)
    else:
        ensure_installed(destination)
    print('Installed HashCore Toolkit CLI 1.7.5 at /usr/local/bin/hashcore-toolkit-cli')
