#!/usr/bin/env python3
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN = "d0398a831126594bd305a2cce39f1ce99841a84d"
CHECKOUT = "9c091bb21b7c1c1d1991bb908d89e4e9dddfe3e0"
APPROVED_DOCKERIGNORE = """*
!.dockerignore
!Dockerfile.ci
!compose.ci.yaml
!README.md
!REPORT.md
!FEATURES.md
!MANIFESTO.md
!PROJECT_SPEC.md
!ROADMAP.md
!THIRD_PARTY.md
!docs/
!docs/**
!scripts/
!scripts/ci/
!scripts/ci/**
!tests/
!tests/**
!.github/
!.github/workflows/
!.github/workflows/ci-fleet-experimental.yml""".splitlines()
APPROVED_DOCKER_FILE_INSTRUCTIONS = (
    "COPY .dockerignore /workspace/.dockerignore",
    "COPY scripts/ci/check-repository.py /workspace/scripts/ci/check-repository.py",
    "COPY scripts/ci/test-contract.py /workspace/scripts/ci/test-contract.py",
    "COPY scripts/ci/plan.json /workspace/scripts/ci/plan.json",
    "COPY scripts/ci/plan.schema.json /workspace/scripts/ci/plan.schema.json",
    "COPY scripts/ci/run.sh /workspace/scripts/ci/run.sh",
    "COPY compose.ci.yaml /workspace/compose.ci.yaml",
    "COPY .github/workflows/ci-fleet-experimental.yml /workspace/.github/workflows/ci-fleet-experimental.yml",
    "COPY README.md REPORT.md MANIFESTO.md FEATURES.md ROADMAP.md PROJECT_SPEC.md THIRD_PARTY.md /workspace/",
    "COPY docs /workspace/docs",
    "COPY tests /workspace/tests",
)
REQUIRED = [
    "README.md", "MANIFESTO.md", "FEATURES.md", "ROADMAP.md", "PROJECT_SPEC.md", "THIRD_PARTY.md",
    "docs/operations/current-workflow.md",
    "docs/architecture/configuration-profiles.md",
    "docs/architecture/migration-decisions.md",
    "docs/migration/previous-work-inventory.md",
    "docs/migration/replay-fixture-plan.md",
    "docs/migration/legacy-script-catalog.md",
    "docs/migration/legacy-miner-testing-lessons.md",
    "scripts/ci/plan.json", "scripts/ci/plan.schema.json", "scripts/ci/run.sh",
    "scripts/ci/test-contract.py",
    "tests/scripts/validate-fixtures.py",
    "tests/fixtures/scripts/validate-fixtures.py",
    "tests/fixtures/schema.json",
    "tests/fixtures/manifest.json",
    "tests/test_fixture_corpus.py",
    "tests/test_previous_work_archive.py",
    "tests/test_build_sanitized_archive.py",
    "compose.ci.yaml", ".dockerignore",
    "Dockerfile.ci", ".github/workflows/ci-fleet-experimental.yml",
]

errors = []

def top_level_block(text: str, header: str) -> list[str]:
    lines = text.splitlines()
    try:
        start = lines.index(header)
    except ValueError:
        return []
    block = [header]
    for line in lines[start + 1:]:
        if line and not line.startswith(" "):
            break
        if line.strip():
            block.append(line.rstrip())
    return block

for rel in REQUIRED:
    if not (ROOT / rel).is_file():
        errors.append(f"missing required file: {rel}")

try:
    plan = json.loads((ROOT / "scripts/ci/plan.json").read_text())
    expected_task = {"id": "repository-contract", "groups": ["fast", "full"], "shards": 1, "estimated_minutes_per_shard": 2}
    if plan.get("schema_version") != 1 or plan.get("target_wall_clock_minutes") != 5 or plan.get("max_job_minutes") != 5:
        errors.append("plan must use schema v1 and the five-minute scheduling objective")
    if not 1 <= plan.get("shard_target_minutes", 0) <= 4:
        errors.append("plan shard target must be between one and four minutes")
    if plan.get("tasks") != [expected_task]:
        errors.append("planning-stage plan must contain only repository-contract 1/1")
except (OSError, json.JSONDecodeError) as exc:
    errors.append(f"invalid plan.json: {exc}")

try:
    schema = json.loads((ROOT / "scripts/ci/plan.schema.json").read_text())
    if schema.get("additionalProperties") is not False:
        errors.append("plan schema must reject additional properties")
    if schema.get("properties", {}).get("target_wall_clock_minutes") != {"const": 5}:
        errors.append("plan schema must require five-minute wall clock")
except (OSError, json.JSONDecodeError) as exc:
    errors.append(f"invalid plan.schema.json: {exc}")

dockerignore = (ROOT / ".dockerignore").read_text().splitlines()
if dockerignore != APPROVED_DOCKERIGNORE:
    errors.append(".dockerignore must match the approved deny-by-default allowlist")

workflow = (ROOT / ".github/workflows/ci-fleet-experimental.yml").read_text()
if top_level_block(workflow, "on:") != ["on:", "  workflow_dispatch:"]:
    errors.append("workflow triggers must be exactly workflow_dispatch")
if top_level_block(workflow, "permissions:") != ["permissions:", "  contents: read"]:
    errors.append("workflow permissions must be exactly contents: read")
for required in [
    "workflow_dispatch:", "permissions:", "contents: read", "runs-on: ubuntu-latest",
    f"actions/checkout@{CHECKOUT}", f"RandomDevelopment/ci-fleet/.github/actions/plan@{PIN}",
    "matrix: ${{ fromJSON(needs.plan.outputs.matrix) }}", "runs-on: [self-hosted, linux, x64, ci-fleet-experimental]",
]:
    if required not in workflow:
        errors.append(f"workflow missing: {required}")
for forbidden in [
    "nickfost/ci-fleet-plan-action", "upload-artifact", "download-artifact", "max-parallel",
    "pull_request:", "pull_request_target:", "push:", "schedule:", "repository_dispatch:", "workflow_call:",
    "docker-ci",
]:
    if forbidden in workflow:
        errors.append(f"workflow contains forbidden text: {forbidden}")

compose = (ROOT / "compose.ci.yaml").read_text().lower()
expected_volume_block = '''    volumes:
      - type: bind
        source: "${ci_build_context:?ci_build_context is required}/previous-work"
        target: /workspace/previous-work
        read_only: true
    networks:'''
if compose.count(expected_volume_block) != 1 or len(
    re.findall(r'''(?m)^[ \t]*(?:volumes|["']volumes["'])[ \t]*:''', compose)
) != 1:
    errors.append("compose service volumes must be exactly the read-only previous-work bind mount")
for forbidden in [
    "ports:", "container_name:", "network_mode: host", "postgres", "database:", "secrets:", "external:",
    "privileged:", "devices:", "cap_add:", "/var/run/docker.sock", "pid: host", "ipc: host",
]:
    if forbidden in compose:
        errors.append(f"compose contains forbidden text: {forbidden}")

Dockerfile = (ROOT / "Dockerfile.ci").read_text()
file_instructions = tuple(
    line.strip()
    for line in Dockerfile.splitlines()
    if line.lstrip().upper().startswith(("COPY ", "ADD "))
)
if file_instructions != APPROVED_DOCKER_FILE_INSTRUCTIONS:
    errors.append("Dockerfile file instructions must match the approved allowlist")
for required in [
    "@sha256:",
    "COPY .dockerignore /workspace/.dockerignore",
    "COPY docs /workspace/docs",
    "COPY tests /workspace/tests",
    "COPY .github/workflows/ci-fleet-experimental.yml",
    "COPY scripts/ci/test-contract.py",
    "USER 65534:65534",
]:
    if required not in Dockerfile:
        errors.append(f"Dockerfile missing: {required}")

runner = (ROOT / "scripts/ci/run.sh").read_text()
for required in ["fast|full", "COMPOSE_PROJECT_NAME", "trap cleanup EXIT INT TERM", "down --remove-orphans --volumes", "cut -c1-63", "tr '[:upper:]' '[:lower:]'"]:
    if required not in runner:
        errors.append(f"run.sh missing: {required}")
for forbidden in ["docker system prune", "container_name", "network_mode: host"]:
    if forbidden in runner:
        errors.append(f"run.sh contains forbidden text: {forbidden}")

if errors:
    print("Repository contract validation failed:", file=sys.stderr)
    for error in errors:
        print(f"- {error}", file=sys.stderr)
    raise SystemExit(1)

regression = subprocess.run(
    [sys.executable, str(ROOT / "scripts/ci/test-contract.py")],
    cwd=ROOT,
    text=True,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)
if regression.returncode != 0:
    sys.stdout.write(regression.stdout)
    sys.stderr.write(regression.stderr)
    raise SystemExit(regression.returncode)
sys.stdout.write(regression.stdout)

fixture_commands = (
    (
        [sys.executable, str(ROOT / "tests/scripts/validate-fixtures.py")],
        "fixture-validator",
    ),
    (
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            str(ROOT / "tests"),
            "-v",
        ],
        "fixture-regression-suite",
    ),
)
for command, label in fixture_commands:
    completed = subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    sys.stdout.write(completed.stdout)
    sys.stderr.write(completed.stderr)
    if completed.returncode != 0:
        print(f"{label}: failed", file=sys.stderr)
        raise SystemExit(completed.returncode)
    print(f"{label}: passed")

print("repository-contract: all validations passed")
