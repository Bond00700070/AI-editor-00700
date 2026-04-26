"""Built-in chat backends.

`echo_backend` is a deterministic, no-LLM backend that interprets a small
keyword grammar — useful as a default for offline use and for tests.
Real LLM-driven backends should live in user-provided modules and are
referenced via `--backend module:function` in the CLI.
"""

from __future__ import annotations

import re
import typing as t

from .chat import ChatBackend, ChatStep, ToolCall


class _EchoBackend:
    """A tiny rule-based 'AI' that maps keywords in the user message to tool
    calls. Keeps the chat command useful out of the box even without an API
    key, and gives the test suite something deterministic to drive."""

    def step(self, *, user_message: str, history, config_view, tools) -> ChatStep:
        if history:
            # Anything that's run already; emit the final.
            return ChatStep(final_text="ok, applied your instruction.", tool_calls=[])

        msg = user_message.lower()
        original = user_message
        calls: list[ToolCall] = []

        for preset in ("cinematic", "punchy", "muted", "off"):
            if re.search(rf"\b{preset}\b", msg) and "grade" in msg or \
                    re.search(rf"\b{preset} grade\b", msg):
                calls.append(ToolCall("set_grade_preset", {"name": preset}))
                break
        if "no subtitle" in msg or "without subtitle" in msg or "remove subtitle" in msg:
            calls.append(ToolCall("set_subtitles", {"enabled": False}))
        elif "subtitle" in msg or "captions" in msg:
            calls.append(ToolCall("set_subtitles", {"enabled": True}))

        m = re.search(r"\b(4k|2160p|1080p|720p)\b", msg)
        if m:
            mapping = {"4k": (3840, 2160), "2160p": (3840, 2160),
                       "1080p": (1920, 1080), "720p": (1280, 720)}
            w, h = mapping[m.group(1)]
            calls.append(ToolCall("set_resolution", {"width": w, "height": h}))

        m = re.search(r'title (?:card )?["\']([^"\']+)["\']', original,
                      flags=re.IGNORECASE)
        if m:
            calls.append(ToolCall("add_overlay",
                                  {"text": m.group(1), "start": 0.0, "end": 2.5,
                                   "font_size": 96}))

        if not calls:
            return ChatStep(final_text="no actionable directives found.", tool_calls=[])
        return ChatStep(tool_calls=calls)


def echo_backend() -> ChatBackend:
    return _EchoBackend()
