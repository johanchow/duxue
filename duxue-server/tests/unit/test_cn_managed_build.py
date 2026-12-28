"""Regression checks for the managed CN publication gate."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/cn-managed-build.sh"


@pytest.mark.parametrize(
    ("candidate", "smoke", "published"),
    [
        ("stale", "pass", False),
        ("current", "fail", False),
        ("current", "pass", True),
    ],
)
def test_only_the_verified_candidate_can_receive_a_release_tag(
    tmp_path, candidate, smoke, published
):
    digest = "sha256:" + "d" * 64
    sha = "a" * 40
    docker = tmp_path / "docker"
    docker.write_text("""#!/bin/bash
case "$3" in
  inspect)
    if [[ $* == *'.Image'* ]]; then
      printf '{"os":"linux","architecture":"amd64","config":{"Labels":{"org.opencontainers.image.revision":"%s","io.duxue.cn-build":"%s"}}}\n' "$GITHUB_SHA" "$CANDIDATE"
    else
      printf 'Digest: %s\n' "$DIGEST"
    fi
    ;;
  create) printf '%s\n' "$*" >> "$PUBLISHED" ;;
  *) exit 2 ;;
esac
""")
    docker.chmod(0o700)
    smoke_script = tmp_path / "duxue-web/tests/image-smoke.sh"
    smoke_script.parent.mkdir(parents=True)
    smoke_script.write_text('[[ $SMOKE == pass && $1 == *"@$DIGEST" ]]\n')
    marker = tmp_path / "published"
    result = subprocess.run(
        ["bash", str(SCRIPT), "publish", "web"],
        cwd=tmp_path,
        env=os.environ
        | {
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "GITHUB_SHA": sha,
            "GITHUB_RUN_ID": "1",
            "GITHUB_RUN_ATTEMPT": "1",
            "ACR_REGISTRY": "example.cn-shenzhen.personal.cr.aliyuncs.com",
            "ACR_NAMESPACE": "duxue-server",
            "CN_BUILD_WAIT_SECONDS": "0",
            "CANDIDATE": "1-1" if candidate == "current" else "0-1",
            "DIGEST": digest,
            "SMOKE": smoke,
            "PUBLISHED": str(marker),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) is published, result.stderr
    assert marker.exists() is published
    if published:
        assert f"duxue-guardian-web:{sha}" in marker.read_text()
        assert f"duxue-guardian-web@{digest}" in marker.read_text()


def test_trigger_pushes_the_tested_tree_with_acr_compatible_recipes(tmp_path):
    work = tmp_path / "work"
    origin = tmp_path / "origin.git"
    work.mkdir()
    subprocess.run(
        ["git", "init", "--bare", str(origin)], check=True, capture_output=True
    )

    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=CI", "-c", "user.email=ci@example.com", *args],
            cwd=work,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init")
    git("remote", "add", "origin", str(origin))
    for path, version in (
        ("duxue-server/Dockerfile", "3.12"),
        ("duxue-server/math_executor/Dockerfile", "3.12"),
        ("duxue-server/html_sandbox_executor/Dockerfile", "3.13"),
    ):
        recipe = work / path
        recipe.parent.mkdir(parents=True, exist_ok=True)
        recipe.write_text(f"FROM python:{version}-slim\nCOPY . .\n")
    git("add", ".")
    git("commit", "-m", "Tested source")
    sha = git("rev-parse", "HEAD")

    subprocess.run(
        ["bash", str(SCRIPT), "trigger", "server"],
        cwd=work,
        check=True,
        capture_output=True,
        text=True,
        env=os.environ
        | {"GITHUB_SHA": sha, "GITHUB_RUN_ID": "8", "GITHUB_RUN_ATTEMPT": "2"},
    )
    git("fetch", "origin", "acr-build-cn-server")
    assert git("rev-parse", "FETCH_HEAD^") == sha
    sandbox = git("show", "FETCH_HEAD:duxue-server/Dockerfile.cn-sandbox")
    assert sandbox.startswith(
        "FROM m.daocloud.io/docker.io/library/python@sha256:493c6c74"
    )
    assert (
        f'org.opencontainers.image.revision="{sha}" io.duxue.cn-build="8-2"' in sandbox
    )
    assert git("show", "HEAD:duxue-server/html_sandbox_executor/Dockerfile").startswith(
        "FROM python:3.13-slim"
    )
