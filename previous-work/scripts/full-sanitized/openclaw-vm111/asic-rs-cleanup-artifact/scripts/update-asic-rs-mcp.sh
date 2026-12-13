#!/usr/bin/env bash
set -euo pipefail

repo=${ASIC_RS_REPO:-redacted-location/151ce6b9fa164125}
bin=${ASIC_RS_MCP_BIN:-redacted-location/59546f534601cb32}
config=${ASIC_RS_MCP_CONFIG:-redacted-location/9cfa34b8089140d3}

if [[ ! -d "$repo/.git" ]]; then
  echo "ERROR: missing asic-rs git checkout at $repo" >&2
  exit 1
fi

cd "$repo"
git status --short
git fetch --all --prune
git pull --ff-only
cargo build --release --bin asic-rs-mcp
install -m 0755 target/release/asic-rs-mcp "$bin"
"$bin" --help >/dev/null
[[ -f "$config" ]] || { echo "ERROR: missing MCP config at $config" >&2; exit 1; }
echo "Installed $bin from $repo"
