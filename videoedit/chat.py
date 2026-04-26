"""Optional LLM control surface.

Translates plain-English instructions into mutations on a `RenderConfig`
plus optional `PlanOptions`. Designed to be backend-agnostic: tests use a
`FakeBackend`, real use plugs in Anthropic / OpenAI / etc.

The contract: backend receives the user message + a JSON description of
the current config + the available "tools" (named, with arg schemas) and
returns either a final string answer or a list of tool calls. The chat
loop applies those tool calls and asks the backend to continue until it
emits a final answer or hits a step limit.
"""

from __future__ import annotations

import dataclasses
import json
import typing as t

from .grade import PRESETS, GradeOptions, resolve_preset
from .plan import DEFAULT_FILLERS, PlanOptions
from .render import RenderConfig, TextOverlay


# ---------------------------------------------------------------------------
# Tool catalog


@dataclasses.dataclass
class ToolCall:
    name: str
    args: dict[str, t.Any]


@dataclasses.dataclass
class ChatStep:
    """Backend response: either a final message or one or more tool calls."""
    final_text: str | None = None
    tool_calls: list[ToolCall] = dataclasses.field(default_factory=list)


class ChatBackend(t.Protocol):
    def step(
        self,
        *,
        user_message: str,
        history: list[dict[str, t.Any]],
        config_view: dict[str, t.Any],
        tools: list[dict[str, t.Any]],
    ) -> ChatStep: ...


TOOLS: list[dict[str, t.Any]] = [
    {
        "name": "set_grade_preset",
        "description": (
            "Apply a named color grade preset to the final render. "
            f"Available presets: {sorted(PRESETS)}."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "set_grade_custom",
        "description": (
            "Set custom color grade values. All fields optional; only "
            "provided fields are changed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "contrast": {"type": "number"},
                "saturation": {"type": "number"},
                "gamma": {"type": "number"},
                "warmth": {"type": "number",
                           "description": ("shortcut: positive warms shadows "
                                           "and cools highlights, negative reverses")},
            },
        },
    },
    {
        "name": "set_subtitles",
        "description": "Enable or disable burned-in subtitles.",
        "input_schema": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
        },
    },
    {
        "name": "set_fillers",
        "description": (
            "Replace the filler word list. Pass an empty list to disable "
            "filler removal."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"fillers": {"type": "array",
                                       "items": {"type": "string"}}},
            "required": ["fillers"],
        },
    },
    {
        "name": "set_silence",
        "description": "Tighten or relax silence trimming.",
        "input_schema": {
            "type": "object",
            "properties": {
                "max_silence": {"type": "number",
                                "description": "gaps above this are tightened"},
                "keep_silence": {"type": "number",
                                 "description": "padding kept inside tightened gaps"},
            },
        },
    },
    {
        "name": "add_overlay",
        "description": "Add a text overlay rendered for a time window.",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "start": {"type": "number"},
                "end": {"type": "number"},
                "font_size": {"type": "integer"},
            },
            "required": ["text", "start", "end"],
        },
    },
    {
        "name": "set_resolution",
        "description": "Set output width/height/fps.",
        "input_schema": {
            "type": "object",
            "properties": {
                "width": {"type": "integer"},
                "height": {"type": "integer"},
                "fps": {"type": "integer"},
            },
        },
    },
]


# ---------------------------------------------------------------------------
# Apply a tool call


def apply_tool_call(
    call: ToolCall,
    *,
    plan_opts: PlanOptions,
    render_cfg: RenderConfig,
    subtitles_enabled: bool,
) -> tuple[PlanOptions, RenderConfig, bool, str]:
    """Apply a tool call. Returns (new_plan_opts, new_render_cfg,
    subtitles_enabled, human_summary)."""
    a = call.args
    if call.name == "set_grade_preset":
        render_cfg.grade = resolve_preset(a["name"])
        return plan_opts, render_cfg, subtitles_enabled, f"grade preset → {a['name']}"

    if call.name == "set_grade_custom":
        g = render_cfg.grade or resolve_preset("cinematic")
        if "contrast" in a: g.contrast = float(a["contrast"])
        if "saturation" in a: g.saturation = float(a["saturation"])
        if "gamma" in a: g.gamma = float(a["gamma"])
        if "warmth" in a:
            w = float(a["warmth"])
            g.rs = max(-0.5, min(0.5, w * 0.05))
            g.bs = -g.rs
            g.bh = max(-0.5, min(0.5, w * 0.05))
            g.rh = -g.bh
        render_cfg.grade = g
        return plan_opts, render_cfg, subtitles_enabled, f"custom grade applied: {a}"

    if call.name == "set_subtitles":
        return plan_opts, render_cfg, bool(a["enabled"]), \
            f"subtitles {'on' if a['enabled'] else 'off'}"

    if call.name == "set_fillers":
        plan_opts.fillers = tuple(str(x).lower() for x in a["fillers"])
        return plan_opts, render_cfg, subtitles_enabled, \
            f"filler list set ({len(plan_opts.fillers)} entries)"

    if call.name == "set_silence":
        if "max_silence" in a:
            plan_opts.max_silence = float(a["max_silence"])
        if "keep_silence" in a:
            plan_opts.keep_silence = float(a["keep_silence"])
        return plan_opts, render_cfg, subtitles_enabled, \
            f"silence: max={plan_opts.max_silence:g} keep={plan_opts.keep_silence:g}"

    if call.name == "add_overlay":
        ov = TextOverlay(
            text=str(a["text"]),
            start=float(a["start"]),
            end=float(a["end"]),
            font_size=int(a.get("font_size", 72)),
        )
        render_cfg.overlays.append(ov)
        return plan_opts, render_cfg, subtitles_enabled, \
            f"overlay added: {ov.text!r} {ov.start:g}-{ov.end:g}s"

    if call.name == "set_resolution":
        if "width" in a: render_cfg.width = int(a["width"])
        if "height" in a: render_cfg.height = int(a["height"])
        if "fps" in a: render_cfg.fps = int(a["fps"])
        return plan_opts, render_cfg, subtitles_enabled, \
            f"resolution set to {render_cfg.width}x{render_cfg.height}@{render_cfg.fps}"

    raise KeyError(f"unknown tool: {call.name}")


# ---------------------------------------------------------------------------
# Loop


def view_config(plan_opts: PlanOptions, render_cfg: RenderConfig,
                subtitles_enabled: bool) -> dict[str, t.Any]:
    return {
        "plan": {
            "fillers": list(plan_opts.fillers),
            "max_silence": plan_opts.max_silence,
            "keep_silence": plan_opts.keep_silence,
            "detect_false_starts": plan_opts.detect_false_starts,
        },
        "render": {
            "output": str(render_cfg.output),
            "width": render_cfg.width,
            "height": render_cfg.height,
            "fps": render_cfg.fps,
            "grade": dataclasses.asdict(render_cfg.grade) if render_cfg.grade else None,
            "subtitles_enabled": subtitles_enabled,
            "overlays": [dataclasses.asdict(o) for o in render_cfg.overlays],
        },
    }


def chat_apply(
    user_message: str,
    backend: ChatBackend,
    *,
    plan_opts: PlanOptions | None = None,
    render_cfg: RenderConfig | None = None,
    subtitles_enabled: bool = True,
    max_steps: int = 6,
) -> tuple[PlanOptions, RenderConfig, bool, list[str]]:
    """Run the chat loop until backend emits a final answer or we hit max_steps.

    Returns (plan_opts, render_cfg, subtitles_enabled, log)
    where `log` is the per-step human summaries.
    """
    plan_opts = plan_opts or PlanOptions(fillers=DEFAULT_FILLERS)
    render_cfg = render_cfg or RenderConfig()
    history: list[dict[str, t.Any]] = []
    log: list[str] = []

    for _ in range(max_steps):
        step = backend.step(
            user_message=user_message,
            history=history,
            config_view=view_config(plan_opts, render_cfg, subtitles_enabled),
            tools=TOOLS,
        )
        if step.final_text is not None and not step.tool_calls:
            log.append(step.final_text)
            return plan_opts, render_cfg, subtitles_enabled, log

        for call in step.tool_calls:
            plan_opts, render_cfg, subtitles_enabled, summary = apply_tool_call(
                call, plan_opts=plan_opts, render_cfg=render_cfg,
                subtitles_enabled=subtitles_enabled,
            )
            log.append(summary)
            history.append({"tool": call.name, "args": call.args, "result": summary})

        if step.final_text:
            log.append(step.final_text)
            return plan_opts, render_cfg, subtitles_enabled, log

    log.append("(max_steps reached)")
    return plan_opts, render_cfg, subtitles_enabled, log
