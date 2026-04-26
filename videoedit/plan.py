"""Cut planner.

Given a `Transcript` plus a `PlanOptions`, produce:
  - a list of `Segment`s in source-file space (what the renderer should keep)
  - a list of `KeptWord`s in *final-timeline* space (what subtitles should show)

The planner removes:
  - filler words (configurable list; default conservative)
  - long silences between words (configurable threshold)
  - false starts (heuristic: short opener followed by a longer reformulation
    of the same concept, detected via word repetition near a pause)
"""

from __future__ import annotations

import dataclasses
import typing as t

from .transcribe import Transcript, Word

DEFAULT_FILLERS: tuple[str, ...] = (
    "um", "uh", "er", "erm", "ah", "uhh", "umm",
    "like", "you know", "i mean", "kind of", "sort of",
    "basically", "literally", "actually",
)


@dataclasses.dataclass
class PlanOptions:
    fillers: tuple[str, ...] = DEFAULT_FILLERS
    max_silence: float = 0.6        # gaps longer than this get tightened
    keep_silence: float = 0.15      # leave this much pad inside kept gaps
    edge_pad: float = 0.05          # pad each kept span by this much (seconds)
    detect_false_starts: bool = True
    min_segment_dur: float = 0.20   # drop kept spans shorter than this


@dataclasses.dataclass(frozen=True)
class Segment:
    """A range to extract from a single source file."""
    file: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclasses.dataclass(frozen=True)
class KeptWord:
    """A word that survived planning, mapped to final-timeline time."""
    text: str
    final_start: float
    final_end: float


@dataclasses.dataclass
class Plan:
    segments: list[Segment]
    kept_words: list[KeptWord]

    @property
    def total_duration(self) -> float:
        return sum(s.duration for s in self.segments)


# ---------------------------------------------------------------------------
# helpers


def _is_filler(word: Word, fillers: t.Sequence[str], lookahead: list[Word]) -> int:
    """Return the number of words consumed if `word` (+ optionally `lookahead`)
    forms a filler. 0 if no match.

    Multi-word fillers ("you know") are matched by joining lowercased tokens.
    """
    text = word.normalized
    if not text:
        return 0
    if text in fillers:
        return 1
    # Try multi-word fillers (currently up to length 3).
    for n in (3, 2):
        if len(lookahead) + 1 < n:
            continue
        joined = " ".join([text] + [w.normalized for w in lookahead[: n - 1]])
        if joined in fillers:
            return n
    return 0


def _detect_false_start_drops(words: list[Word], pause_threshold: float = 0.5) -> set[int]:
    """Return indices of words to drop because they're a short false start
    immediately followed (after a pause) by a phrase that starts with the
    same word.

    Heuristic, deliberately conservative:
      * Look for a pause >= pause_threshold between word[i] and word[i+1].
      * If word[i+1].normalized == word[i - k].normalized for the start of a
        recent short opener (<=4 words back from the pause), drop the opener.
    """
    drops: set[int] = set()
    n = len(words)
    for i in range(n - 1):
        gap = words[i + 1].start - words[i].end
        if gap < pause_threshold:
            continue
        # words[i+1] is the start of the new phrase. Look up to 4 words back
        # for a matching opener that starts the prior short phrase.
        next_w = words[i + 1].normalized
        if not next_w:
            continue
        # find start of prior phrase: walk backward until we hit the previous pause
        start_of_prior = i
        for j in range(i, -1, -1):
            if j == 0:
                start_of_prior = 0
                break
            prev_gap = words[j].start - words[j - 1].end
            if prev_gap >= pause_threshold:
                start_of_prior = j
                break
        prior_len = i - start_of_prior + 1
        if prior_len > 4:
            continue
        if words[start_of_prior].normalized == next_w:
            for k in range(start_of_prior, i + 1):
                drops.add(k)
    return drops


# ---------------------------------------------------------------------------
# main


def plan(transcript: Transcript, opts: PlanOptions | None = None) -> Plan:
    opts = opts or PlanOptions()
    words = list(transcript.words)
    if not words:
        return Plan(segments=[], kept_words=[])

    fillers = tuple(f.lower() for f in opts.fillers)

    # Pass 1: mark words to drop (fillers + false starts).
    drops: set[int] = set()
    if opts.detect_false_starts:
        drops |= _detect_false_start_drops(words)

    i = 0
    while i < len(words):
        if i in drops:
            i += 1
            continue
        consumed = _is_filler(words[i], fillers, words[i + 1 : i + 3])
        if consumed:
            for k in range(i, i + consumed):
                drops.add(k)
            i += consumed
        else:
            i += 1

    kept = [w for idx, w in enumerate(words) if idx not in drops]
    if not kept:
        return Plan(segments=[], kept_words=[])

    # Pass 2: build segments. Group consecutive kept words on the same file
    # whose internal gaps are < max_silence; tighten longer gaps to keep_silence.
    segments: list[Segment] = []
    current: list[Word] = [kept[0]]
    for prev, cur in zip(kept, kept[1:]):
        same_file = prev.file == cur.file
        gap = cur.start - prev.end
        if same_file and gap <= opts.max_silence:
            current.append(cur)
            continue
        segments.append(_segment_from_words(current, opts))
        current = [cur]
    segments.append(_segment_from_words(current, opts))

    # Drop segments shorter than min_segment_dur.
    segments = [s for s in segments if s.duration >= opts.min_segment_dur]

    # Pass 3: map kept words onto the final timeline by walking through segments.
    kept_words: list[KeptWord] = _project_to_final(kept, segments)
    return Plan(segments=segments, kept_words=kept_words)


def _segment_from_words(group: list[Word], opts: PlanOptions) -> Segment:
    start = max(0.0, group[0].start - opts.edge_pad)
    end = group[-1].end + opts.edge_pad
    return Segment(file=group[0].file, start=start, end=end)


def _project_to_final(kept: list[Word], segments: list[Segment]) -> list[KeptWord]:
    """Map source-time words onto final-timeline coordinates by walking the
    chosen segments in order. Words outside any segment are skipped (this
    happens for words that fell into a span we trimmed below min_segment_dur).
    """
    out: list[KeptWord] = []
    final_offset = 0.0
    seg_iter = iter(segments)
    seg = next(seg_iter, None)
    for w in kept:
        # advance to the segment containing this word
        while seg is not None and (w.file != seg.file or w.start >= seg.end):
            final_offset += seg.duration
            seg = next(seg_iter, None)
        if seg is None:
            break
        if w.file != seg.file or w.start < seg.start:
            continue
        rel_start = max(0.0, w.start - seg.start)
        rel_end = min(seg.duration, w.end - seg.start)
        out.append(KeptWord(
            text=w.text,
            final_start=final_offset + rel_start,
            final_end=final_offset + rel_end,
        ))
    return out
