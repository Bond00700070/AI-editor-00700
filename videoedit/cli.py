"""Command-line entry point.

Two subcommands:
  edit  — deterministic: pass flags, get final.mp4
  chat  — natural-language: an LLM translates instructions into the same
          flag set that `edit` would have used, then runs the same pipeline.

The transcription step is on by default and uses faster-whisper. If you
already have a transcript JSON (Word list), pass --transcript to skip
running whisper.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile
import typing as t

from .grade import PRESETS, resolve_preset
from .plan import DEFAULT_FILLERS, PlanOptions, plan as build_plan
from .render import RenderConfig, render as do_render
from .subtitles import SubtitleStyle, build_ass, group_two_words
from .transcribe import Transcript, Word


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="videoedit")
    sub = p.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--takes", type=pathlib.Path, required=True,
                        help="folder of raw take files (mp4/mov/mkv) or a single file")
    common.add_argument("-o", "--output", type=pathlib.Path,
                        default=pathlib.Path("final.mp4"))
    common.add_argument("--width", type=int, default=1920)
    common.add_argument("--height", type=int, default=1080)
    common.add_argument("--fps", type=int, default=30)
    common.add_argument("--grade", default="cinematic", choices=sorted(PRESETS))
    common.add_argument("--no-subtitles", action="store_true")
    common.add_argument("--transcript", type=pathlib.Path,
                        help="path to a JSON transcript; skips whisper if provided")
    common.add_argument("--whisper-model", default="base.en")
    common.add_argument("--max-silence", type=float, default=0.6)
    common.add_argument("--keep-silence", type=float, default=0.15)
    common.add_argument("--no-false-starts", action="store_true")
    common.add_argument("--filler", action="append", default=None,
                        help="override filler list; repeat the flag for each entry")
    common.add_argument("--print-cmd", action="store_true",
                        help="print the ffmpeg command and exit without running")

    p_edit = sub.add_parser("edit", parents=[common], help="deterministic edit")

    p_chat = sub.add_parser("chat", parents=[common], help="natural-language edit")
    p_chat.add_argument("--instruction", required=True,
                        help="plain-English instruction for the editor")
    p_chat.add_argument("--backend", default="echo",
                        help="chat backend module:function (default: echo passthrough)")

    return p


def _gather_takes(takes: pathlib.Path) -> list[pathlib.Path]:
    if takes.is_file():
        return [takes]
    exts = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
    files = sorted(p for p in takes.iterdir() if p.suffix.lower() in exts)
    if not files:
        raise FileNotFoundError(f"no video files found in {takes}")
    return files


def _load_transcript(path: pathlib.Path) -> Transcript:
    data = json.loads(path.read_text(encoding="utf-8"))
    words = [Word(text=w["text"], start=float(w["start"]), end=float(w["end"]),
                  file=w["file"]) for w in data["words"]]
    return Transcript(words=words, language=data.get("language", "en"))


def _run_edit(args: argparse.Namespace, *, ffmpeg_bin: str = "ffmpeg") -> int:
    takes = _gather_takes(args.takes)

    if args.transcript:
        transcript = _load_transcript(args.transcript)
    else:
        from .transcribe import transcribe_files
        print(f"transcribing {len(takes)} file(s) with whisper "
              f"(model={args.whisper_model})…", file=sys.stderr)
        transcript = transcribe_files(takes, model_size=args.whisper_model)

    fillers = tuple(args.filler) if args.filler is not None else DEFAULT_FILLERS
    plan_opts = PlanOptions(
        fillers=fillers,
        max_silence=args.max_silence,
        keep_silence=args.keep_silence,
        detect_false_starts=not args.no_false_starts,
    )
    plan = build_plan(transcript, plan_opts)
    if not plan.segments:
        print("error: planner produced no segments to keep", file=sys.stderr)
        return 2
    print(f"planner: {len(plan.segments)} segments, "
          f"{plan.total_duration:.2f}s total, "
          f"{len(plan.kept_words)} kept words", file=sys.stderr)

    cfg = RenderConfig(
        output=args.output,
        width=args.width, height=args.height, fps=args.fps,
        grade=resolve_preset(args.grade),
    )

    subs_path: pathlib.Path | None = None
    if not args.no_subtitles and plan.kept_words:
        cues = group_two_words(plan.kept_words)
        ass = build_ass(cues, SubtitleStyle(play_res_x=args.width, play_res_y=args.height))
        tmp = tempfile.NamedTemporaryFile(prefix="videoedit-", suffix=".ass",
                                          delete=False, mode="w", encoding="utf-8")
        tmp.write(ass)
        tmp.close()
        subs_path = pathlib.Path(tmp.name)
        cfg.subtitles_path = subs_path
        print(f"subtitles: {len(cues)} cues -> {subs_path}", file=sys.stderr)

    if args.print_cmd:
        from .render import build_ffmpeg_cmd, quote_cmd
        cmd = build_ffmpeg_cmd(plan, cfg, ffmpeg_bin=ffmpeg_bin)
        print(quote_cmd(cmd))
        return 0

    rc = do_render(plan, cfg, ffmpeg_bin=ffmpeg_bin)
    if rc != 0:
        print(f"ffmpeg exited {rc}", file=sys.stderr)
    else:
        print(f"wrote {cfg.output}", file=sys.stderr)
    return rc


def _resolve_backend(spec: str):
    """Resolve `module:function` to a callable returning a ChatBackend."""
    if spec == "echo":
        from .chat_backends import echo_backend
        return echo_backend()
    mod_name, _, fn_name = spec.partition(":")
    if not fn_name:
        raise ValueError(f"backend spec must be 'module:function', got {spec!r}")
    import importlib
    mod = importlib.import_module(mod_name)
    return getattr(mod, fn_name)()


def _run_chat(args: argparse.Namespace, *, ffmpeg_bin: str = "ffmpeg") -> int:
    from .chat import chat_apply

    backend = _resolve_backend(args.backend)
    plan_opts = PlanOptions(
        fillers=tuple(args.filler) if args.filler is not None else DEFAULT_FILLERS,
        max_silence=args.max_silence,
        keep_silence=args.keep_silence,
        detect_false_starts=not args.no_false_starts,
    )
    cfg = RenderConfig(
        output=args.output,
        width=args.width, height=args.height, fps=args.fps,
        grade=resolve_preset(args.grade),
    )
    subs_enabled = not args.no_subtitles

    plan_opts, cfg, subs_enabled, log = chat_apply(
        args.instruction, backend,
        plan_opts=plan_opts, render_cfg=cfg, subtitles_enabled=subs_enabled,
    )
    for line in log:
        print(f"chat: {line}", file=sys.stderr)

    # Stash the resolved config back onto args and run the deterministic path.
    args.no_subtitles = not subs_enabled
    args.max_silence = plan_opts.max_silence
    args.keep_silence = plan_opts.keep_silence
    args.filler = list(plan_opts.fillers)
    args.width = cfg.width
    args.height = cfg.height
    args.fps = cfg.fps
    return _run_edit(args, ffmpeg_bin=ffmpeg_bin)


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.cmd == "edit":
        return _run_edit(args)
    if args.cmd == "chat":
        return _run_chat(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
