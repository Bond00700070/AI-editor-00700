from __future__ import annotations

import dataclasses

from videoedit.chat import (
    ChatStep,
    ToolCall,
    apply_tool_call,
    chat_apply,
    view_config,
)
from videoedit.chat_backends import echo_backend
from videoedit.grade import resolve_preset
from videoedit.plan import PlanOptions
from videoedit.render import RenderConfig


def _empty_state():
    return PlanOptions(), RenderConfig()


def test_apply_set_grade_preset():
    po, rc = _empty_state()
    po, rc, subs, summary = apply_tool_call(
        ToolCall("set_grade_preset", {"name": "punchy"}),
        plan_opts=po, render_cfg=rc, subtitles_enabled=True,
    )
    assert rc.grade is not None
    assert rc.grade.contrast == resolve_preset("punchy").contrast
    assert "punchy" in summary


def test_apply_set_subtitles_off():
    po, rc = _empty_state()
    po, rc, subs, summary = apply_tool_call(
        ToolCall("set_subtitles", {"enabled": False}),
        plan_opts=po, render_cfg=rc, subtitles_enabled=True,
    )
    assert subs is False


def test_apply_set_fillers_replaces_list():
    po, rc = _empty_state()
    po, rc, subs, _ = apply_tool_call(
        ToolCall("set_fillers", {"fillers": ["um", "ah"]}),
        plan_opts=po, render_cfg=rc, subtitles_enabled=True,
    )
    assert po.fillers == ("um", "ah")


def test_apply_add_overlay_appends():
    po, rc = _empty_state()
    po, rc, subs, _ = apply_tool_call(
        ToolCall("add_overlay", {"text": "Take 3", "start": 0.0, "end": 2.0,
                                  "font_size": 96}),
        plan_opts=po, render_cfg=rc, subtitles_enabled=True,
    )
    assert len(rc.overlays) == 1
    assert rc.overlays[0].text == "Take 3"
    assert rc.overlays[0].font_size == 96


def test_apply_set_resolution():
    po, rc = _empty_state()
    po, rc, _, _ = apply_tool_call(
        ToolCall("set_resolution", {"width": 1280, "height": 720, "fps": 24}),
        plan_opts=po, render_cfg=rc, subtitles_enabled=True,
    )
    assert (rc.width, rc.height, rc.fps) == (1280, 720, 24)


def test_view_config_is_jsonable():
    import json
    po, rc = _empty_state()
    rc.grade = resolve_preset("cinematic")
    json.dumps(view_config(po, rc, subtitles_enabled=True))


class _ScriptedBackend:
    def __init__(self, scripted_steps):
        self._steps = list(scripted_steps)

    def step(self, **_kwargs):
        return self._steps.pop(0)


def test_chat_loop_applies_calls_until_final():
    backend = _ScriptedBackend([
        ChatStep(tool_calls=[ToolCall("set_grade_preset", {"name": "muted"})]),
        ChatStep(tool_calls=[ToolCall("add_overlay", {"text": "Hi", "start": 0,
                                                       "end": 1})]),
        ChatStep(final_text="done"),
    ])
    po, rc, subs, log = chat_apply("apply edits", backend)
    assert rc.grade.contrast == resolve_preset("muted").contrast
    assert any(o.text == "Hi" for o in rc.overlays)
    assert "done" in log


def test_chat_loop_respects_max_steps():
    # Backend that never finalizes — we should hit max_steps and bail.
    looping = _ScriptedBackend([
        ChatStep(tool_calls=[ToolCall("set_subtitles", {"enabled": True})])
        for _ in range(20)
    ])
    _, _, _, log = chat_apply("loop forever", looping, max_steps=3)
    assert "(max_steps reached)" in log


def test_echo_backend_recognises_grade_and_subtitles():
    backend = echo_backend()
    po, rc, subs, log = chat_apply(
        "give it a punchy grade and burn in subtitles, output 1080p", backend)
    assert rc.grade is not None
    assert rc.grade.contrast == resolve_preset("punchy").contrast
    assert subs is True
    assert (rc.width, rc.height) == (1920, 1080)


def test_echo_backend_extracts_title_card():
    backend = echo_backend()
    po, rc, subs, log = chat_apply('drop a title "Take 3" at the start', backend)
    assert any(o.text == "Take 3" and o.start == 0.0 for o in rc.overlays)


def test_echo_backend_no_match_returns_message():
    backend = echo_backend()
    _, rc, _, log = chat_apply("just leave it as-is", backend)
    assert any("no actionable" in line for line in log)
