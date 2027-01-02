"""Tests for generic Open Graph + oEmbed video probing and black-box Review payload."""
from __future__ import annotations

import asyncio
import json

from app.contexts.tutoring.domain.mentor_courseware import VerificationBaseline
from app.infrastructure.ai import video_metadata
from app.infrastructure.ai.mentor_courseware_adapters import (
    _blackbox_evidence_sufficient,
)


def test_derive_and_validate_verified_embed_urls():
    embed = video_metadata.derive_verified_embed_url("https://www.bilibili.com/video/BV157HfzaEDL?p=2")
    assert embed == "https://player.bilibili.com/player.html?bvid=BV157HfzaEDL&page=2&high_quality=1&danmaku=0&autoplay=0"
    assert video_metadata.is_valid_embed_url(embed) is True
    # Reject unexpected path, bad bvid, or extra query params
    assert video_metadata.is_valid_embed_url("https://player.bilibili.com/other.html?bvid=BV157HfzaEDL") is False
    assert video_metadata.is_valid_embed_url("https://player.bilibili.com/player.html?bvid=BAD") is False
    assert video_metadata.is_valid_embed_url("https://player.bilibili.com/player.html?bvid=BV157HfzaEDL&evil=1") is False
    assert video_metadata.derive_verified_embed_url("https://tv.cctv.com/2026/11/09/VIDEabc.shtml") is None
    assert video_metadata.classify_known_video_url("https://tv.cctv.com/news.html") is False


def test_probe_video_filters_plain_articles_and_marks_403_not_inline_playable(monkeypatch):
    async def fake_get(url: str, *, max_bytes: int = 65536):
        if "404" in url:
            return 404, {}, b"Not Found"
        if "403" in url:
            return 403, {}, b"Forbidden"
        if "plain-article" in url:
            return 200, {"content-type": "text/html"}, b"<html><head><title>Plain Blog</title><meta property='og:type' content='article'/></head><body>Hello</body></html>"
        if "oembed" in url:
            body = json.dumps({"type": "video", "title": "TED-Ed 地球公转原理"}).encode()
            return 200, {"content-type": "application/json"}, body
        html = (
            '<html><head>'
            '<meta property="og:title" content="TED-Ed 地球公转"/>'
            '<meta property="og:site_name" content="TED-Ed"/>'
            '<link rel="alternate" type="application/json+oembed" href="https://ed.ted.com/oembed?url=x"/>'
            '</head></html>'
        ).encode()
        return 200, {"content-type": "text/html"}, html

    monkeypatch.setattr(video_metadata, "_safe_get_bytes", fake_get)

    # Plain article without video metadata must be filtered out
    res_article = asyncio.run(video_metadata.probe_video_url("https://blog.example.edu/plain-article"))
    assert res_article.is_video is False

    # Known Bilibili video returning HTTP 403 -> playable_inline MUST be False (unknown playability)
    res_403 = asyncio.run(video_metadata.probe_video_url("https://www.bilibili.com/video/BV157HfzaEDL?from=403"))
    assert res_403.is_video is True
    assert res_403.playable_inline is False
    assert res_403.embed_url is None

    # Open-web video verified via oEmbed type=video -> accepted as external video link (non-Bilibili stays playable_inline=False)
    res_ted = asyncio.run(video_metadata.probe_video_url("https://ed.ted.com/lessons/earth-orbit"))
    assert res_ted.reachable is True and res_ted.is_video is True
    assert res_ted.playable_inline is False

    # 404 -> unreachable
    res_404 = asyncio.run(video_metadata.probe_video_url("https://video.example.edu/404"))
    assert res_404.reachable is False


def test_blackbox_evidence_sufficiency_by_scene_type():
    empty_bl = VerificationBaseline(
        baseline_hash="h0", confidence="low", summary_answer="", stem_text="test"
    )
    solved_bl = VerificationBaseline(
        baseline_hash="h1", confidence="high", summary_answer="x=2", stem_text="test", final_answers=("2",)
    )
    obs_2 = (
        {"label": "initial", "parameters": {"a": 1}, "visible_readouts": {"y": "1"}},
        {"label": "slider=3", "parameters": {"a": 3}, "visible_readouts": {"y": "9"}},
    )

    # 3D scene with only initial screenshot -> insufficient (must keep source)
    ok, reason = _blackbox_evidence_sufficient(
        teaching_mode="concept_exploration",
        runtime_libs=("three", "shell"),
        baseline=empty_bl,
        screenshot_data_url="data:image/jpeg;base64,a",
        storyboard_data_url=None,
        frame_labels=(),
        frame_observations=(),
        stage_checks=(),
        runtime_inventory={"has_three": True, "controls": [{"id": "a"}]},
    )
    assert ok is False and "3d" in reason

    # 3D scene with multistate storyboard + 1:1 frame readouts -> sufficient
    ok, reason = _blackbox_evidence_sufficient(
        teaching_mode="concept_exploration",
        runtime_libs=("three", "shell"),
        baseline=empty_bl,
        screenshot_data_url="data:image/jpeg;base64,a",
        storyboard_data_url="data:image/jpeg;base64,b",
        frame_labels=("initial", "slider=3"),
        frame_observations=obs_2,
        stage_checks=(),
        runtime_inventory={"has_three": True, "used_3d_primitives": ["MathStage3D.earthSunFrame"]},
    )
    assert ok is True and reason == "3d_multistate_and_readouts"

    # Walkthrough without baseline or multistate -> insufficient
    ok, _ = _blackbox_evidence_sufficient(
        teaching_mode="problem_walkthrough",
        runtime_libs=("shell", "kit"),
        baseline=empty_bl,
        screenshot_data_url="data:image/jpeg;base64,a",
        storyboard_data_url="data:image/jpeg;base64,b",
        frame_labels=("initial", "step 2"),
        frame_observations=(),
        stage_checks=(),
        runtime_inventory={},
    )
    assert ok is False

    # Walkthrough with baseline + multistate -> sufficient
    ok, reason = _blackbox_evidence_sufficient(
        teaching_mode="problem_walkthrough",
        runtime_libs=("shell", "kit"),
        baseline=solved_bl,
        screenshot_data_url="data:image/jpeg;base64,a",
        storyboard_data_url="data:image/jpeg;base64,b",
        frame_labels=("initial", "step 2"),
        frame_observations=(),
        stage_checks=(),
        runtime_inventory={},
    )
    assert ok is True and reason == "walkthrough_baseline_and_steps"

    # Static illustrative diagram with no controls -> initial screenshot sufficient
    ok, reason = _blackbox_evidence_sufficient(
        teaching_mode=None,
        runtime_libs=("geom",),
        baseline=empty_bl,
        screenshot_data_url="data:image/jpeg;base64,a",
        storyboard_data_url=None,
        frame_labels=(),
        frame_observations=(),
        stage_checks=(),
        runtime_inventory={"controls": []},
    )
    assert ok is True and reason == "static_screenshot_sufficient"
