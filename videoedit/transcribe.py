"""Transcription wrapper around faster-whisper.

Produces word-level timestamps so the planner can cut at word boundaries.
faster-whisper is used because it runs CPU-only out of the box and is
fast enough for the MVP. Model is loaded lazily so tests / planner-only
flows don't pay the cost.
"""

from __future__ import annotations

import dataclasses
import pathlib
import re
import typing as t


@dataclasses.dataclass(frozen=True)
class Word:
    """One transcribed word, anchored to a specific source file."""
    text: str
    start: float  # seconds within source file
    end: float
    file: str

    @property
    def normalized(self) -> str:
        """Lowercased, punctuation-stripped, for filler matching."""
        return re.sub(r"[^a-z0-9' ]", "", self.text.lower()).strip()


@dataclasses.dataclass
class Transcript:
    words: list[Word]
    language: str = "en"


def transcribe_files(
    files: t.Sequence[pathlib.Path],
    *,
    model_size: str = "base.en",
    device: str = "cpu",
    compute_type: str = "int8",
    language: str | None = "en",
) -> Transcript:
    """Transcribe a sequence of media files; return a flat list of Words.

    Caller is responsible for ordering the input files; words preserve their
    file association via `Word.file`.
    """
    # Lazy import: faster-whisper pulls in CTranslate2 + onnxruntime.
    from faster_whisper import WhisperModel  # type: ignore

    model = WhisperModel(model_size, device=device, compute_type=compute_type)
    out: list[Word] = []
    detected_lang = language or "en"

    for f in files:
        segments, info = model.transcribe(
            str(f), word_timestamps=True, vad_filter=False, language=language,
        )
        if info and info.language:
            detected_lang = info.language
        for seg in segments:
            for w in (seg.words or []):
                # Some whisper builds emit empty tokens; skip those.
                if not w.word or not w.word.strip():
                    continue
                out.append(Word(
                    text=w.word.strip(),
                    start=float(w.start),
                    end=float(w.end),
                    file=str(f),
                ))

    return Transcript(words=out, language=detected_lang)
