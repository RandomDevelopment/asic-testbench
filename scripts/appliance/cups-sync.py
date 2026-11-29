#!/usr/bin/env python3
"""Synchronize the appliance local CUPS IPP-Everywhere queue from queue.json."""
import argparse
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

DEFAULT_ENV_PATH = Path('/var/lib/testbench/instance/instance.env')
QUEUE_PATTERN = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
URI_PATTERN = re.compile(r'^(ipp|ipps)://([0-9]{1,3}(?:\.[0-9]{1,3}){3}):([1-9][0-9]{0,4})(/[A-Za-z0-9._~/-]{0,511})?$')
FORBIDDEN_PORTS = {22, 23, 2375, 2376, 3306, 5432, 6379, 6443, 11211}
DENIED_NETWORKS = (
    ipaddress.ip_network('0.0.0.0/8'),
    ipaddress.ip_network('127.0.0.0/8'),
    ipaddress.ip_network('169.254.0.0/16'),
    ipaddress.ip_network('100.64.0.0/10'),
    ipaddress.ip_network('168.63.129.16/32'),
    ipaddress.ip_network('224.0.0.0/4'),
    ipaddress.ip_network('240.0.0.0/4'),
    ipaddress.ip_network('172.30.88.0/24'),
)


class BridgeError(ValueError):
    pass


def require(condition, code='invalid_bridge_configuration'):
    if not condition:
        raise BridgeError(code)


def parse_env(path):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise BridgeError('invalid_printing_policy') from error
    with os.fdopen(descriptor, 'rb') as stream:
        metadata = os.fstat(stream.fileno())
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_size <= 65536, 'invalid_printing_policy')
        raw = stream.read(65537)
    require(len(raw) <= 65536, 'invalid_printing_policy')
    values = {}
    for line in raw.decode('utf-8', errors='strict').splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith('#') or '=' not in stripped:
            continue
        key, value = stripped.split('=', 1)
        key = key.strip()
        if key.startswith('export '):
            key = key[7:].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        values[key] = value
    return values


def load_printing_policy(env_path):
    env = parse_env(env_path)
    require(env.get('PRINT_LIVE_ENABLED') == 'true' and env.get('PRINT_TOPOLOGY_REVIEWED') == 'true', 'printing_disabled')
    raw_networks = [item.strip() for item in env.get('PRINT_DENIED_NETWORKS', '').split(',') if item.strip()]
    require(len(raw_networks) >= 1 and len(raw_networks) <= 64, 'invalid_printing_policy')
    denied_networks = list(DENIED_NETWORKS)
    for item in raw_networks:
        try:
            denied_networks.append(ipaddress.ip_network(item, strict=True))
        except ValueError as error:
            raise BridgeError('invalid_printing_policy') from error
    denied_hosts = {item.strip().lower() for item in env.get('PRINT_DENIED_HOSTS', '').split(',') if item.strip()}
    return tuple(denied_networks), denied_hosts


def write_status(path, payload):
    raw = (json.dumps(payload, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')
    temporary = path.with_suffix('.tmp')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            os.chmod(temporary, 0o644)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def read_config(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        metadata = os.fstat(stream.fileno())
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_size <= 4096)
        raw = stream.read(4097)
    require(len(raw) <= 4096)
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise BridgeError('invalid_bridge_configuration') from error
    require(isinstance(data, dict))
    return data


def validate_config(data, denied_networks=DENIED_NETWORKS, denied_hosts=()):
    if not data:
        return None, None
    require(set(data) == {'queue', 'target_uri'})
    queue = data['queue']
    target_uri = data['target_uri']
    require(isinstance(queue, str) and QUEUE_PATTERN.fullmatch(queue) is not None, 'invalid_queue_name')
    require(isinstance(target_uri, str) and len(target_uri) <= 1024, 'invalid_target_uri')
    match = URI_PATTERN.fullmatch(target_uri)
    require(match is not None and match[4] is not None and '..' not in match[4].split('/'), 'invalid_target_uri')
    try:
        address = ipaddress.ip_address(match[2])
    except ValueError as error:
        raise BridgeError('invalid_target_uri') from error
    require(address.version == 4 and str(address) == match[2], 'invalid_target_uri')
    require(str(address) not in denied_hosts, 'denied_target_network')
    require(not any(address in network for network in denied_networks), 'denied_target_network')
    port = int(match[3])
    require(1 <= port <= 65535 and port not in FORBIDDEN_PORTS, 'invalid_target_port')
    return queue, target_uri


def run_command(args):
    subprocess.run(args, check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def sync(config_path, status_path, env_path=DEFAULT_ENV_PATH):
    queue = None
    target_uri = None
    try:
        data = read_config(config_path)
        if not data:
            write_status(status_path, {
                'state': 'unconfigured',
                'queue': None,
                'target_uri': None,
                'updated_at': int(time.time()),
                'error': None,
            })
            return 0
        denied_networks, denied_hosts = load_printing_policy(env_path)
        queue, target_uri = validate_config(data, denied_networks, denied_hosts)
        if queue is None:
            write_status(status_path, {
                'state': 'unconfigured',
                'queue': None,
                'target_uri': None,
                'updated_at': int(time.time()),
                'error': None,
            })
            return 0
        run_command(['lpadmin', '-p', queue, '-E', '-v', target_uri, '-m', 'everywhere'])
        run_command(['cupsenable', queue])
        run_command(['cupsaccept', queue])
        write_status(status_path, {
            'state': 'ready',
            'queue': queue,
            'target_uri': target_uri,
            'updated_at': int(time.time()),
            'error': None,
        })
        return 0
    except BridgeError as error:
        write_status(status_path, {
            'state': 'error',
            'queue': queue,
            'target_uri': target_uri,
            'updated_at': int(time.time()),
            'error': str(error),
        })
        return 1
    except (OSError, subprocess.SubprocessError):
        write_status(status_path, {
            'state': 'error',
            'queue': queue,
            'target_uri': target_uri,
            'updated_at': int(time.time()),
            'error': 'cups_sync_failed',
        })
        return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('/var/lib/testbench/instance/printer-bridge/queue.json'))
    parser.add_argument('--status', type=Path, default=Path('/var/lib/testbench/instance/printer-bridge/status.json'))
    parser.add_argument('--env-file', type=Path, default=DEFAULT_ENV_PATH)
    args = parser.parse_args()
    raise SystemExit(sync(args.config, args.status, args.env_file))


if __name__ == '__main__':
    main()
