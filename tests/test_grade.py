from __future__ import annotations

import pytest

from videoedit.grade import GradeOptions, build_grade_filter, resolve_preset


def test_default_grade_includes_eq_and_colorbalance():
    s = build_grade_filter(resolve_preset("cinematic"))
    assert "eq=" in s
    assert "colorbalance=" in s
    assert "contrast=1.06" in s
    assert "saturation=1.05" in s


def test_off_preset_produces_empty_filter():
    s = build_grade_filter(resolve_preset("off"))
    assert s == ""


def test_unknown_preset_raises():
    with pytest.raises(KeyError):
        resolve_preset("ultraviolet")


def test_only_changed_fields_are_emitted():
    g = GradeOptions(contrast=1.0, saturation=1.0, brightness=0.0, gamma=1.0,
                     rs=0, gs=0, bs=0, rm=0, gm=0, bm=0, rh=0.1, gh=0, bh=0)
    s = build_grade_filter(g)
    assert s == "colorbalance=rh=0.1"


def test_punchy_preset_has_higher_contrast_than_cinematic():
    a = resolve_preset("cinematic").contrast
    b = resolve_preset("punchy").contrast
    assert b > a
