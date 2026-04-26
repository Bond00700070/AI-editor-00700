from __future__ import annotations

import pathlib

from videoedit.grade import resolve_preset
from videoedit.plan import KeptWord, Plan, Segment
from videoedit.render import RenderConfig, TextOverlay, build_ffmpeg_cmd, build_filter_complex


def _plan() -> Plan:
    return Plan(
        segments=[
            Segment(file="a.mp4", start=1.0, end=2.5),
            Segment(file="a.mp4", start=4.0, end=5.0),
            Segment(file="b.mp4", start=0.5, end=1.5),
        ],
        kept_words=[KeptWord("hi", 0.0, 0.5)],
    )


def test_filter_complex_uses_each_input_once():
    cfg = RenderConfig(grade=resolve_preset("off"))
    fc, v_out, a_out = build_filter_complex(_plan(), cfg)
    # Two unique files -> indices 0 and 1.
    assert fc.count("[0:v]trim=") == 2
    assert fc.count("[1:v]trim=") == 1
    assert "concat=n=3" in fc
    # No grade -> no eq= in post-concat
    assert "eq=" not in fc


def test_filter_complex_includes_grade_when_set():
    cfg = RenderConfig(grade=resolve_preset("cinematic"))
    fc, v_out, _ = build_filter_complex(_plan(), cfg)
    assert "eq=" in fc
    assert "colorbalance=" in fc
    assert v_out == "[vout]"


def test_filter_complex_includes_subtitles():
    cfg = RenderConfig(grade=resolve_preset("off"),
                       subtitles_path=pathlib.Path("/tmp/x.ass"))
    fc, _, _ = build_filter_complex(_plan(), cfg)
    assert "subtitles='" in fc


def test_filter_complex_includes_overlays():
    cfg = RenderConfig(grade=resolve_preset("off"))
    cfg.overlays.append(TextOverlay(text="Take 3", start=0.0, end=2.0))
    fc, _, _ = build_filter_complex(_plan(), cfg)
    assert "drawtext=" in fc
    assert "Take 3" in fc
    assert "between(t,0.000,2.000)" in fc


def test_build_ffmpeg_cmd_has_one_input_per_file():
    cfg = RenderConfig(grade=resolve_preset("cinematic"))
    cmd = build_ffmpeg_cmd(_plan(), cfg)
    assert cmd[:5] == ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    # Two -i flags for the two unique files.
    assert cmd.count("-i") == 2
    assert "-filter_complex" in cmd
    assert "-c:v" in cmd
    assert "libx264" in cmd
    assert "-movflags" in cmd
    assert cmd[-1].endswith("final.mp4") or cmd[-1].endswith(str(cfg.output))


def test_filter_complex_scales_to_configured_resolution():
    cfg = RenderConfig(width=1280, height=720, grade=resolve_preset("off"))
    fc, _, _ = build_filter_complex(_plan(), cfg)
    assert "scale=1280:720" in fc
    assert "fps=30" in fc
