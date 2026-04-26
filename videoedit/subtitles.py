"""2-words-at-a-time uppercase subtitles, written as an ASS file.

The ASS format gives us proper styling (font, outline, drop shadow, fade)
that's painful with `subtitles=` over plain SRT and impossible with
`drawtext` chains. The output of `build_ass()` is meant to be passed to
ffmpeg's `subtitles=...` filter.
"""

from __future__ import annotations

import dataclasses
import re
import typing as t

from .plan import KeptWord


@dataclasses.dataclass
class SubtitleStyle:
    font: str = "Arial"
    font_size: int = 96
    primary_colour: str = "&H00FFFFFF"   # white  (ASS BGR)
    outline_colour: str = "&H00000000"   # black
    back_colour: str = "&H80000000"      # 50% black
    bold: bool = True
    border_style: int = 3                # 3 = opaque box
    outline: int = 4
    shadow: int = 0
    margin_v: int = 120                  # bottom margin
    fade_in_ms: int = 80
    fade_out_ms: int = 80
    play_res_x: int = 1920
    play_res_y: int = 1080


@dataclasses.dataclass(frozen=True)
class SubtitleCue:
    start: float
    end: float
    text: str


def group_two_words(words: t.Sequence[KeptWord], *, max_gap: float = 0.4,
                    min_dur: float = 0.25) -> list[SubtitleCue]:
    """Pair consecutive words. If a gap > max_gap occurs, end the current cue
    even if it only has one word. Cues shorter than min_dur are extended so
    they're still readable.
    """
    cues: list[SubtitleCue] = []
    pair: list[KeptWord] = []
    for w in words:
        if pair and (w.final_start - pair[-1].final_end) > max_gap:
            cues.append(_cue_from_pair(pair))
            pair = []
        pair.append(w)
        if len(pair) == 2:
            cues.append(_cue_from_pair(pair))
            pair = []
    if pair:
        cues.append(_cue_from_pair(pair))

    # Bump short cues up to min_dur, but never overlap the next cue.
    out: list[SubtitleCue] = []
    for i, c in enumerate(cues):
        if c.end - c.start >= min_dur:
            out.append(c)
            continue
        new_end = c.start + min_dur
        if i + 1 < len(cues):
            new_end = min(new_end, cues[i + 1].start - 0.01)
        out.append(SubtitleCue(start=c.start, end=max(new_end, c.end), text=c.text))
    return out


def _cue_from_pair(pair: list[KeptWord]) -> SubtitleCue:
    text = " ".join(_clean_word(w.text) for w in pair).upper()
    return SubtitleCue(start=pair[0].final_start, end=pair[-1].final_end, text=text)


_PUNCT_RE = re.compile(r"[^\w'’-]+", re.UNICODE)


def _clean_word(text: str) -> str:
    return _PUNCT_RE.sub("", text).strip()


def _ass_time(seconds: float) -> str:
    """ASS uses H:MM:SS.cs (centiseconds, two digits)."""
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds - h * 3600 - m * 60
    return f"{h:d}:{m:02d}:{s:05.2f}"


def build_ass(cues: t.Sequence[SubtitleCue], style: SubtitleStyle | None = None) -> str:
    s = style or SubtitleStyle()
    bold = -1 if s.bold else 0
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {s.play_res_x}\n"
        f"PlayResY: {s.play_res_y}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{s.font},{s.font_size},{s.primary_colour},"
        f"&H000000FF,{s.outline_colour},{s.back_colour},{bold},0,0,0,"
        f"100,100,0,0,{s.border_style},{s.outline},{s.shadow},2,30,30,"
        f"{s.margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )
    body_lines: list[str] = []
    for c in cues:
        # ASS \fad(in,out) gives a soft fade; values in milliseconds.
        prefix = f"{{\\fad({s.fade_in_ms},{s.fade_out_ms})}}"
        text = c.text.replace("\n", " ").replace(",", "\u201A")  # ASS uses comma in format
        body_lines.append(
            f"Dialogue: 0,{_ass_time(c.start)},{_ass_time(c.end)},"
            f"Default,,0,0,0,,{prefix}{text}"
        )
    return header + "\n".join(body_lines) + ("\n" if body_lines else "")
