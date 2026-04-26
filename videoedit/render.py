"""ffmpeg pipeline: trim segments, concat, grade, burn subs, overlay text.

We build a single ffmpeg command with a `filter_complex` graph so the whole
edit happens in one re-encode pass. Each input file is added once; for each
kept segment we use `trim=start=A:end=B,setpts=PTS-STARTPTS`. All segments
are concatenated, then the grade and subtitle filters run on the concatenated
stream.
"""

from __future__ import annotations

import dataclasses
import pathlib
import shlex
import subprocess
import tempfile
import typing as t

from .grade import GradeOptions, build_grade_filter
from .plan import Plan, Segment


@dataclasses.dataclass
class TextOverlay:
    """A drawtext overlay rendered for a window of the final timeline."""
    text: str
    start: float
    end: float
    font_size: int = 72
    font_color: str = "white"
    box: bool = True
    box_color: str = "black@0.55"
    x: str = "(w-text_w)/2"
    y: str = "h*0.12"


@dataclasses.dataclass
class RenderConfig:
    output: pathlib.Path = pathlib.Path("final.mp4")
    width: int = 1920
    height: int = 1080
    fps: int = 30
    video_codec: str = "libx264"
    crf: int = 18
    preset: str = "medium"
    audio_codec: str = "aac"
    audio_bitrate: str = "192k"
    grade: GradeOptions | None = None
    subtitles_path: pathlib.Path | None = None
    overlays: list[TextOverlay] = dataclasses.field(default_factory=list)


def _ordered_inputs(segments: t.Sequence[Segment]) -> list[str]:
    """Stable list of unique input file paths, preserving order of first use."""
    seen: dict[str, None] = {}
    for s in segments:
        if s.file not in seen:
            seen[s.file] = None
    return list(seen.keys())


def build_filter_complex(
    plan: Plan,
    cfg: RenderConfig,
    *,
    input_index: dict[str, int] | None = None,
) -> str:
    """Construct the filter_complex string for the full render."""
    if not plan.segments:
        raise ValueError("plan has no segments to render")

    inputs = _ordered_inputs(plan.segments)
    idx = input_index or {f: i for i, f in enumerate(inputs)}

    seg_labels_v: list[str] = []
    seg_labels_a: list[str] = []
    parts: list[str] = []

    for n, seg in enumerate(plan.segments):
        i = idx[seg.file]
        v_label = f"v{n}"
        a_label = f"a{n}"
        # Frame-accurate trim + reset PTS so concat lines up.
        parts.append(
            f"[{i}:v]trim=start={seg.start:.3f}:end={seg.end:.3f},"
            f"setpts=PTS-STARTPTS,"
            f"scale={cfg.width}:{cfg.height}:force_original_aspect_ratio=decrease,"
            f"pad={cfg.width}:{cfg.height}:(ow-iw)/2:(oh-ih)/2,"
            f"fps={cfg.fps}[{v_label}]"
        )
        parts.append(
            f"[{i}:a]atrim=start={seg.start:.3f}:end={seg.end:.3f},"
            f"asetpts=PTS-STARTPTS[{a_label}]"
        )
        seg_labels_v.append(f"[{v_label}]")
        seg_labels_a.append(f"[{a_label}]")

    n = len(plan.segments)
    parts.append(
        "".join(seg_labels_v) + "".join(seg_labels_a) +
        f"concat=n={n}:v=1:a=1[vc][ac]"
    )

    # Post-concat video filters: grade, subtitles, overlays.
    post: list[str] = []
    if cfg.grade is not None:
        gf = build_grade_filter(cfg.grade)
        if gf:
            post.append(gf)
    if cfg.subtitles_path is not None:
        # ffmpeg's subtitles= filter wants a single-quoted, escaped path.
        sp = str(cfg.subtitles_path).replace("\\", "\\\\").replace(":", "\\:")
        post.append(f"subtitles='{sp}'")
    for ov in cfg.overlays:
        post.append(_drawtext_for(ov))

    if post:
        parts.append("[vc]" + ",".join(post) + "[vout]")
        v_out = "[vout]"
    else:
        v_out = "[vc]"

    return ";".join(parts), v_out, "[ac]"


def _drawtext_for(ov: TextOverlay) -> str:
    """Build a single drawtext filter for a TextOverlay."""
    text = ov.text.replace("\\", "\\\\").replace(":", "\\:").replace("'", r"\'")
    parts = [
        f"text='{text}'",
        f"fontsize={ov.font_size}",
        f"fontcolor={ov.font_color}",
        f"x={ov.x}",
        f"y={ov.y}",
        f"enable='between(t,{ov.start:.3f},{ov.end:.3f})'",
    ]
    if ov.box:
        parts.append("box=1")
        parts.append(f"boxcolor={ov.box_color}")
        parts.append("boxborderw=20")
    return "drawtext=" + ":".join(parts)


def build_ffmpeg_cmd(plan: Plan, cfg: RenderConfig,
                     *, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """Return the full ffmpeg argv. Caller can subprocess.run it."""
    inputs = _ordered_inputs(plan.segments)
    cmd: list[str] = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
    for f in inputs:
        cmd.extend(["-i", f])
    fc, v_out, a_out = build_filter_complex(plan, cfg)
    cmd.extend([
        "-filter_complex", fc,
        "-map", v_out, "-map", a_out,
        "-c:v", cfg.video_codec, "-crf", str(cfg.crf), "-preset", cfg.preset,
        "-pix_fmt", "yuv420p",
        "-c:a", cfg.audio_codec, "-b:a", cfg.audio_bitrate,
        "-movflags", "+faststart",
        str(cfg.output),
    ])
    return cmd


def render(plan: Plan, cfg: RenderConfig, *, ffmpeg_bin: str = "ffmpeg",
           runner: t.Callable[[list[str]], int] | None = None) -> int:
    """Run the full ffmpeg pipeline. Returns the ffmpeg return code."""
    cmd = build_ffmpeg_cmd(plan, cfg, ffmpeg_bin=ffmpeg_bin)
    if runner is not None:
        return runner(cmd)
    proc = subprocess.run(cmd, check=False)
    return proc.returncode


def quote_cmd(cmd: list[str]) -> str:
    """Pretty print an ffmpeg command for logs."""
    return " ".join(shlex.quote(c) for c in cmd)
