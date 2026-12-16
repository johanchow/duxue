"""Run the live Flutter journey on an isolated Android installation."""

import argparse
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

from evals.platform.edu_local import _guardian, _runtime, _ward

PACKAGE = "com.duxue.app.journey"
APP = Path(__file__).resolve().parents[3] / "duxue-app"


def sessions(base_url):
    from app.api.v1.common import _tokens
    from app.infrastructure.persistence.database import SessionLocal
    from app.infrastructure.persistence.models import Guardian
    from app.infrastructure.security.tokens import decode_access_token

    token = _guardian()  # Enforces APP_ENV=test and a local database.
    with SessionLocal() as db:
        owner = db.get(Guardian, decode_access_token(token)["sub"])
        data = {"guardian": _tokens(db, owner).model_dump()}
    with httpx.Client(
        base_url=base_url, headers={"Authorization": f"Bearer {token}"}, trust_env=False
    ) as client:
        for role in ("ward", "second"):
            wid, _ = _ward(client, role, signin=False)
            invite = client.post(f"/wards/{wid}/login-invite").raise_for_status().json()
            pair = (
                client.post(
                    "/ward-auth/bind", json={"invite_code": invite["invite_code"]}
                )
                .raise_for_status()
                .json()
            )
            data[role] = dict(pair, ward_id=wid)
    return json.dumps(data).encode()


def isolated_project(root):
    # Flutter resolves the package from namespace before the APK exists.
    # Keep namespace, launcher and applicationId identical, including on failures.
    for folder in ("lib", "assets", "android"):
        shutil.copytree(
            APP / folder,
            root / folder,
            ignore=shutil.ignore_patterns(
                "build", ".gradle", ".cxx", "local.properties"
            ),
        )
    (root / "integration_test").mkdir()
    shutil.copyfile(
        APP / "test_driver/education_journey.dart",
        root / "integration_test/education_journey_test.dart",
    )
    for name in ("pubspec.yaml", "pubspec.lock", "l10n.yaml"):
        shutil.copyfile(APP / name, root / name)
    gradle = root / "android/app/build.gradle.kts"
    activity = root / "android/app/src/main/kotlin/com/duxue/app/MainActivity.kt"
    for file, old, new in (
        (gradle, 'namespace = "com.duxue.app"', f'namespace = "{PACKAGE}"'),
        (gradle, 'applicationId = "com.duxue.app"', f'applicationId = "{PACKAGE}"'),
        (gradle, 'applicationIdSuffix = ".debug"', ""),
        (activity, "package com.duxue.app\n", f"package {PACKAGE}\n"),
    ):
        source = file.read_text()
        if source.count(old) != 1:
            raise RuntimeError("Android package configuration changed")
        file.write_text(source.replace(old, new))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", required=True)
    parser.add_argument("--port", type=int, default=8127)
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    port = f"tcp:{args.port}"
    adb = ["adb", "-s", args.device]
    if subprocess.check_output(adb + ["get-state"]).strip() != b"device":
        raise RuntimeError("Device unavailable")
    if port in subprocess.check_output(adb + ["reverse", "--list"], text=True).split():
        raise RuntimeError("Use a free ADB port")
    _runtime(url)
    with tempfile.TemporaryDirectory(prefix="edu-journey-") as tmp:
        isolated_project(Path(tmp))
        subprocess.run(["flutter", "pub", "get", "--offline"], cwd=tmp, check=True)
        payload = sessions(url)
        subprocess.run(adb + ["reverse", "--no-rebind", port, port], check=True)
        try:
            subprocess.run(adb + ["shell", "am", "force-stop", PACKAGE], check=True)
            with subprocess.Popen(
                [
                    "flutter",
                    "test",
                    "--no-uninstall",
                    "--no-pub",
                    "-d",
                    args.device,
                    f"--dart-define=API_BASE_URL={url}",
                    "--dart-define=APP_TELEMETRY_ENABLED=false",
                    "-r",
                    "expanded",
                    "integration_test/education_journey_test.dart",
                ],
                cwd=tmp,
            ) as test:
                try:
                    deadline = time.monotonic() + 300
                    while test.poll() is None and time.monotonic() < deadline:
                        if (
                            subprocess.run(
                                adb + ["shell", "pidof", PACKAGE],
                                stdout=subprocess.DEVNULL,
                                check=False,
                            ).returncode
                            == 0
                        ):
                            subprocess.run(
                                adb
                                + [
                                    "shell",
                                    "-T",
                                    f'run-as {PACKAGE} sh -c "mkdir -p files && cat > files/pending && mv files/pending files/journey.json"',
                                ],
                                input=payload,
                                check=True,
                            )
                            break
                        time.sleep(1)
                    else:
                        raise RuntimeError("Journey package did not start")
                    return test.wait(timeout=540)
                finally:
                    if test.poll() is None:
                        test.terminate()
        finally:
            subprocess.run(adb + ["reverse", "--remove", port], check=False)
            subprocess.run(
                adb
                + [
                    "shell",
                    "run-as",
                    PACKAGE,
                    "rm",
                    "-f",
                    "files/pending",
                    "files/journey.json",
                ],
                check=False,
            )


if __name__ == "__main__":
    raise SystemExit(main())
