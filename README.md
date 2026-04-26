# videoedit

Chat-driven AI video editor. Drop a folder of raw takes, tell it what you want in plain English, get a `final.mp4`.

The pipeline is small enough to read end to end:

```
takes/  →  whisper (word-level timestamps)
        →  cut planner (filler removal, silence trim, false-start drop)
        →  2-word ASS subtitles (uppercase, bottom-third, fade)
        →  ffmpeg filter_complex (trim → concat → grade → subs → overlays)
        →  final.mp4
```

There's no timeline UI and no project file. The two surfaces are:

- `videoedit edit` — deterministic, all flags
- `videoedit chat --instruction "…"` — an LLM (or the built-in keyword backend) translates the instruction into the same flags `edit` would have used.

## Requirements

- Python 3.10+
- `ffmpeg` ≥ 4.4 on `$PATH`
- Disk space for the whisper model on first run (`base.en` ≈ 150 MB, `medium.en` ≈ 1.5 GB)

## Install

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Quick start

```bash
# Drop your takes in a folder:
mkdir takes && cp ~/recordings/*.mp4 takes/

# Deterministic edit, all defaults:
python run.py edit --takes takes/ -o final.mp4

# Same thing in chat mode (built-in keyword backend, no API key needed):
python run.py chat --takes takes/ \
  --instruction 'cinematic grade, burn in subtitles, drop a title "Take 3" at the start, 1080p'
```

## What the planner does

- Removes filler words. Default list: `um, uh, er, erm, ah, uhh, umm, like, you know, i mean, kind of, sort of, basically, literally, actually`. Override with `--filler` (repeatable) or `--filler ''` to disable.
- Tightens silences > `--max-silence` (default 0.6 s) by trimming to `--keep-silence` (default 0.15 s) on each side.
- Detects short false starts (≤ 4 words) immediately followed by a reformulation that starts with the same word, and drops the opener. Disable with `--no-false-starts`.
- Drops segments shorter than 200 ms after trimming.

## Subtitles

- Two words at a time, uppercase, white-on-semi-transparent-black, bottom-third, ~80 ms fade in/out.
- Generated as an ASS file and burned in with ffmpeg's `subtitles=` filter.
- Style is in `videoedit/subtitles.py:SubtitleStyle` if you want to tweak the look.
- Skip with `--no-subtitles`.

## Color grading

Four presets: `off`, `cinematic` (default), `punchy`, `muted`. Each is a small `eq` + `colorbalance` filter graph — gentle by default; nothing crushed or oversaturated. The chat backend can also push custom grade values via the `set_grade_custom` tool.

## Overlays

Title cards / lower thirds / arbitrary text are rendered with `drawtext` over the final timeline. From chat mode the LLM can call `add_overlay`; from `edit` mode they aren't currently exposed as flags (file an issue / open a PR if you want that).

## Chat backend

Default backend is `echo` — a deterministic keyword-rule "AI" that handles common asks (`grade <preset>`, `(no )?subtitles`, `1080p|720p|4k`, `title "..."`). Useful as a no-API-key fallback and as a stable target for tests.

To plug in a real LLM, point the CLI at a function that returns a `ChatBackend`:

```bash
python run.py chat --takes takes/ \
  --backend my_module:my_backend \
  --instruction "tighten this up and add a teal-orange grade"
```

The backend protocol is in `videoedit/chat.py:ChatBackend`. A backend gets the user message, the running `config_view` (JSON), and the `tools` schema; it returns either a final string or a list of `ToolCall`s.

## Tests

```bash
pytest -v
```

Coverage:
- `tests/test_plan.py` — filler removal (single + multi-word), silence splitting, false-start detection, length filtering, multi-file plans
- `tests/test_subtitles.py` — 2-word grouping, gap-aware breaks, min-duration extension, ASS structure, custom resolution
- `tests/test_grade.py` — presets, only-changed-fields emission, off/punchy/cinematic comparison
- `tests/test_render.py` — filter_complex graph (one input per file, concat=n, scale, optional grade/subs/overlay), full ffmpeg argv shape
- `tests/test_chat.py` — every tool's apply behavior, JSON-able config view, full chat loop with scripted backend, max-steps cap, echo backend keyword grammar

## What's *not* tested in CI

- Real whisper transcription (the model download is too big for CI)
- An actual ffmpeg render (depends on your local ffmpeg build)

The `--print-cmd` flag dumps the ffmpeg command without running it, which is what you'd verify locally:

```bash
python run.py edit --takes takes/ --transcript example_transcript.json --print-cmd
```

## License

MIT.
