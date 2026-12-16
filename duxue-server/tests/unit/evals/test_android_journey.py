from pathlib import Path

import pytest

from evals.platform import android_journey as journey


def test_journey_uses_a_separate_application_even_before_build(tmp_path, monkeypatch):
    source = tmp_path / "app"
    for name in ("lib", "assets", "android/app", "test_driver"):
        (source / name).mkdir(parents=True)
    for name in (
        "pubspec.yaml",
        "pubspec.lock",
        "l10n.yaml",
        "test_driver/education_journey.dart",
    ):
        (source / name).touch()
    gradle = Path("android/app/build.gradle.kts")
    activity = Path("android/app/src/main/kotlin/com/duxue/app/MainActivity.kt")
    (source / activity).parent.mkdir(parents=True)
    (source / activity).write_text("package com.duxue.app\n")
    (source / gradle).write_text(
        'namespace = "com.duxue.app"\napplicationId = "com.duxue.app"\n'
        'applicationIdSuffix = ".debug"'
    )
    monkeypatch.setattr(journey, "APP", source)
    dest = tmp_path / "copy"
    journey.isolated_project(dest)
    assert (dest / gradle).read_text().count('"com.duxue.app.journey"') == 2
    assert "applicationIdSuffix" not in (dest / gradle).read_text()
    assert (dest / activity).read_text() == "package com.duxue.app.journey\n"
    assert (source / activity).read_text() == "package com.duxue.app\n"
    (source / gradle).write_text("unknown package")
    with pytest.raises(RuntimeError, match="configuration changed"):
        journey.isolated_project(tmp_path / "bad")
