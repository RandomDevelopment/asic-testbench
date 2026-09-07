#!/usr/bin/env python3
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/ci-fleet-experimental.yml"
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
APPROVED_PREVIOUS_WORK = (
    "previous-work/scripts/full-sanitized/openclaw-vm111/workspace-scripts/miner_provision_pyasic.py",
    "previous-work/scripts/full-sanitized/openclaw-vm111/workspace-scripts/miner_scan.sh",
    "previous-work/scripts/full-sanitized/openclaw-vm111/workspace-scripts/pool_fix.py",
)

workflow = WORKFLOW.read_text()
assert f"RandomDevelopment/ci-fleet/.github/actions/plan@{PIN}" in workflow
assert f"actions/checkout@{CHECKOUT}" in workflow
assert "runs-on: ubuntu-latest" in workflow
assert "matrix: ${{ fromJSON(needs.plan.outputs.matrix) }}" in workflow
assert "runs-on: [self-hosted, linux, x64, ci-fleet-experimental]" in workflow
assert "docker-ci" not in workflow
assert "nickfost/ci-fleet-plan-action" not in workflow
assert "upload-artifact" not in workflow
assert "download-artifact" not in workflow
assert "pull_request:" not in workflow and "push:" not in workflow

plan = json.loads((ROOT / "scripts/ci/plan.json").read_text())
assert plan["target_wall_clock_minutes"] == 5
assert plan["max_job_minutes"] == 5
assert plan["shard_target_minutes"] <= 4
assert plan["tasks"] == [{
    "id": "repository-contract",
    "groups": ["fast", "full"],
    "shards": 1,
    "estimated_minutes_per_shard": 2,
}]

schema = json.loads((ROOT / "scripts/ci/plan.schema.json").read_text())
assert schema["additionalProperties"] is False
assert schema["properties"]["target_wall_clock_minutes"] == {"const": 5}
assert schema["properties"]["max_job_minutes"] == {"const": 5}
assert schema["properties"]["shard_target_minutes"]["maximum"] == 4
assert schema["properties"]["tasks"]["items"]["additionalProperties"] is False

Dockerfile = (ROOT / "Dockerfile.ci").read_text()
file_instructions = tuple(
    line.strip()
    for line in Dockerfile.splitlines()
    if line.lstrip().upper().startswith(("COPY ", "ADD "))
)
assert file_instructions == APPROVED_DOCKER_FILE_INSTRUCTIONS
assert "@sha256:" in Dockerfile

validator = (ROOT / "scripts/ci/check-repository.py").read_text()
assert "scripts/ci/test-contract.py" in validator
assert "tests/scripts/validate-fixtures.py" in validator
assert "tests/test_fixture_corpus.py" in validator
assert "tests/test_previous_work_archive.py" in validator
assert "tests/test_build_sanitized_archive.py" in validator
assert "tests/test_validate_fixtures.py" not in validator
assert '"unittest"' in validator and '"discover"' in validator
assert "subprocess.run" in validator
for unsafe in [
    "pull_request_target:", "schedule:", "repository_dispatch:", "workflow_call:",
    "privileged:", "devices:", "cap_add:", "/var/run/docker.sock", "pid: host", "ipc: host",
]:
    assert unsafe in validator, f"validator must reject {unsafe}"

dockerignore_lines = (ROOT / ".dockerignore").read_text().splitlines()
assert dockerignore_lines == APPROVED_DOCKERIGNORE
assert (ROOT / "previous-work/SANITIZATION-MANIFEST.json").is_file()
assert all((ROOT / relative).is_file() for relative in APPROVED_PREVIOUS_WORK)

compose = (ROOT / "compose.ci.yaml").read_text()
expected_volume_block = '''    volumes:
      - type: bind
        source: "${CI_BUILD_CONTEXT:?CI_BUILD_CONTEXT is required}/previous-work"
        target: /workspace/previous-work
        read_only: true
    networks:'''
assert compose.count(expected_volume_block) == 1
assert len(re.findall(r'''(?m)^[ \t]*(?:volumes|["']volumes["'])[ \t]*:''', compose.lower())) == 1

readme = (ROOT / "README.md").read_text()
assert "git revert <merge-commit-for-this-pr>" in readme
assert "git rm .dockerignore" not in readme

report = (ROOT / "REPORT.md").read_text()
assert "python3 -m unittest discover -s tests -v" in report
assert "tests.test_validate_fixtures" not in report

runner = (ROOT / "scripts/ci/run.sh").read_text()
assert "python3" not in runner, "run.sh must not require a host project runtime"

with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    fake_docker = tmpdir / "docker"
    fake_git = tmpdir / "git"
    log = tmpdir / "docker.log"
    previous_work_setup = "".join(
        f'mkdir -p "$context/{Path(relative).parent}"\n: > "$context/{relative}"\n'
        for relative in APPROVED_PREVIOUS_WORK
    )
    previous_work_checks = "".join(
        f'test -f "$CI_BUILD_CONTEXT/{relative}"\n'
        for relative in APPROVED_PREVIOUS_WORK
    )
    fake_git.write_text(
        "#!/bin/sh\n"
        "set -eu\n"
        "test \"$1\" = checkout-index\n"
        "test \"$2\" = --all\n"
        "context=${3#--prefix=}\n"
        "mkdir -p \"$context/previous-work\"\n"
        ": > \"$context/previous-work/SANITIZATION-MANIFEST.json\"\n"
        + previous_work_setup
    )
    fake_docker.write_text(
        "#!/bin/sh\n"
        "set -eu\n"
        "test -n \"${CI_BUILD_CONTEXT:-}\"\n"
        "test -d \"$CI_BUILD_CONTEXT\"\n"
        "test ! -e \"$CI_BUILD_CONTEXT/.git\"\n"
        "test ! -e \"$CI_BUILD_CONTEXT/$CI_PRIVATE_FIXTURE\"\n"
        "test -f \"$CI_BUILD_CONTEXT/previous-work/SANITIZATION-MANIFEST.json\"\n"
        + previous_work_checks
        + "printf '%s\\n' \"$COMPOSE_PROJECT_NAME\" >> \"$CI_FAKE_DOCKER_LOG\"\n"
    )
    fake_git.chmod(0o755)
    fake_docker.chmod(0o755)
    env = os.environ.copy()
    env.update({
        "PATH": f"{tmpdir}:{env['PATH']}",
        "CI_FAKE_DOCKER_LOG": str(log),
        "CI_PRIVATE_FIXTURE": "previous-work/private-input",
        "GITHUB_REPOSITORY": "RandomDevelopment/asic-testbench",
        "GITHUB_RUN_ID": "123456789012345678901234567890",
        "GITHUB_RUN_ATTEMPT": "12",
    })
    for args in (
        ["fast"],
        ["full"],
        ["repository-contract", "--shard", "1/1"],
    ):
        subprocess.run(
            [str(ROOT / "scripts/ci/run.sh"), *args],
            cwd=ROOT,
            env=env,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    names = [line for line in log.read_text().splitlines() if line]
    assert names
    assert len(set(names)) == 1
    name = names[0]
    assert len(name) <= 63
    assert re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name), name

print("asic-ci-contract-regression-test: all assertions passed")
