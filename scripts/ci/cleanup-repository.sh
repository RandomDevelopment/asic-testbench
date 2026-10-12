#!/usr/bin/env bash
set -uo pipefail
status=0
docker compose --env-file /dev/null -f compose.ci.yaml down --remove-orphans --volumes --rmi local --timeout 10 || status=1
for kind in container network volume; do
  options=(-q); [[ "$kind" != container ]] || options=(-a -q)
  remaining=$(docker "$kind" ls "${options[@]}" --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME") || status=1
  [[ -z "$remaining" ]] || { echo "Cleanup retained $kind resources" >&2; status=1; }
done
exit "$status"
