#!/usr/bin/env python3
"""Install the vendor-supplied HashCore CLI on an appliance."""
import argparse
import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request
import zipfile

SHA256 = '6bd5b07965ab08ef692b4b2cdcbd7e7b726ebe4084b5e378000413caad3ca32d'
CLI_SHA256 = 'c294da73f28c78bb3af2270828097d372a3967da46d9ef3d57694ec50891111e'
URL = 'https://hashcore.s3.eu-central-1.amazonaws.com/toolkit/release/HashcoreToolkit-1.7.5-Linux_x64.zip'
MAX_ARCHIVE = 50 * 1024 * 1024


def install(archive, destination):
    with archive.open('rb') as source, tempfile.TemporaryFile() as snapshot:
        digest = hashlib.sha256()
        size = 0
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_ARCHIVE:
                raise ValueError('HashCore archive exceeds size limit')
            digest.update(chunk)
            snapshot.write(chunk)
        if digest.hexdigest() != SHA256:
            raise ValueError('HashCore archive checksum does not match version 1.7.5')
        snapshot.seek(0)
        with zipfile.ZipFile(snapshot) as package:
            binary = package.read('lib/toolkit_cli')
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
    if destination.is_file() and not destination.is_symlink():
        with destination.open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() == CLI_SHA256:
                destination.chmod(0o755)
                return
    with tempfile.TemporaryDirectory(prefix='testbench-hashcore-') as directory:
        archive = Path(directory) / 'hashcore.zip'
        with urllib.request.urlopen(URL, timeout=30) as response, archive.open('wb') as output:
            size = 0
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_ARCHIVE:
                    raise ValueError('HashCore download exceeds size limit')
                output.write(chunk)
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
