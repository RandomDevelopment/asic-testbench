#!/bin/bash
set -eu
instance=/var/lib/testbench/instance
{
  echo 'ASIC Testbench development appliance'
  echo "Appliance host name: $(hostname)"
  echo 'Open a browser on the same trusted LAN:'
  addresses=$(python3 - "$instance/bench-config" <<'PYADDR'
import fcntl, ipaddress, json, os, pathlib, socket, struct, sys, tempfile, time

links = []
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
    for _, name in socket.if_nameindex():
        if name == 'lo' or name.startswith(('docker', 'br-', 'veth')):
            continue
        try:
            interface = struct.pack('256s', name.encode()[:15])
            flags = struct.unpack_from('H', fcntl.ioctl(connection.fileno(), 0x8913, interface), 16)[0]
            if flags & 0x41 != 0x41:
                continue
            address = socket.inet_ntoa(fcntl.ioctl(connection.fileno(), 0x8915, interface)[20:24])
            mask = socket.inet_ntoa(fcntl.ioctl(connection.fileno(), 0x891b, interface)[20:24])
            prefix = ipaddress.IPv4Network('0.0.0.0/' + mask).prefixlen
            if not ipaddress.IPv4Address(address).is_link_local and prefix > 0:
                links.append({'address': address, 'prefix': prefix})
                print(address)
        except (OSError, ValueError):
            pass

directory = pathlib.Path(sys.argv[1])
if directory.is_dir():
    temporary = None
    try:
        gateways = sorted({socket.inet_ntoa(bytes.fromhex(row[2])[::-1])
                           for line in pathlib.Path('/proc/net/route').read_text().splitlines()[1:]
                           if (row := line.split()) and int(row[3], 16) & 2})
        with tempfile.NamedTemporaryFile(mode='w', dir=directory, delete=False) as snapshot:
            temporary = pathlib.Path(snapshot.name)
            os.fchown(snapshot.fileno(), -1, directory.stat().st_gid)
            os.fchmod(snapshot.fileno(), 0o640)
            json.dump({'recorded_at': int(time.time()), 'links': links, 'gateways': gateways}, snapshot)
        temporary.replace(directory / 'network.json')
    except (OSError, ValueError):
        print('Unable to refresh appliance network status.', file=sys.stderr)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
PYADDR
)
  if [[ -z "$addresses" ]]; then echo 'Network: waiting for an IPv4 address.'; else echo 'Network: IPv4 address available.'; fi
  for address in $addresses; do
    echo "  http://$address/"
  done
  echo 'Use bridged networking in VirtualBox for access to your miner LAN.'
  if [[ -f "$instance/instance.env" && -f "$instance/compose.json" ]]; then
    if ! container=$(timeout 5s docker ps --filter "label=com.docker.compose.project.config_files=$instance/compose.json" --filter 'label=com.docker.compose.service=web' --format '{{.ID}}'); then
      echo 'The console could not list running Docker containers.' >&2
      status=''
    elif [[ ! "$container" =~ ^[0-9a-f]{12,64}$ ]]; then
      echo 'The console could not identify one running appliance web container.' >&2
      status=''
    elif status=$(timeout 10s docker exec --workdir /workspace "$container" php artisan app:setup-status --no-ansi --no-interaction 2>/dev/null); then
      :
    else
      echo "The console setup status command exited with status $?." >&2
      status=''
    fi
    if [[ "$status" == 'Setup complete.' || "$status" == 'Setup incomplete. Open the browser wizard.' ]]; then
      echo 'Service: application and database available.'
      echo "$status"
    else
      echo 'Service: could not check setup and database status from the console.'
      echo 'Check the web address or the testbench-console service journal.'
    fi
  else
    echo 'Application initialization is still in progress.'
  fi
  echo 'Open the browser to configure access or sign in.'
} > /etc/issue
cat /etc/issue > /dev/tty1
cat /etc/issue > /dev/ttyS0
