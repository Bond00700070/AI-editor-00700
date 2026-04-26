from __future__ import annotations

from videoedit.plan import PlanOptions, plan
from videoedit.transcribe import Transcript, Word


def _w(text: str, start: float, end: float, file: str = "a.mp4") -> Word:
    return Word(text=text, start=start, end=end, file=file)


def test_filler_words_are_dropped():
    t = Transcript(words=[
        _w("hello", 0.0, 0.4),
        _w("um", 0.5, 0.7),
        _w("world", 0.8, 1.2),
    ])
    p = plan(t, PlanOptions(detect_false_starts=False))
    kept = [k.text for k in p.kept_words]
    assert "hello" in kept
    assert "world" in kept
    assert "um" not in kept


def test_multi_word_filler():
    t = Transcript(words=[
        _w("the", 0.0, 0.2),
        _w("you", 0.21, 0.35),
        _w("know", 0.36, 0.55),
        _w("answer", 0.6, 1.0),
    ])
    p = plan(t, PlanOptions(detect_false_starts=False))
    kept = [k.text for k in p.kept_words]
    assert kept == ["the", "answer"]


def test_long_silence_splits_into_segments():
    t = Transcript(words=[
        _w("first", 0.0, 0.5),
        _w("phrase", 0.6, 1.0),
        _w("second", 5.0, 5.5),  # 4-second silence
        _w("phrase", 5.6, 6.0),
    ])
    p = plan(t, PlanOptions(detect_false_starts=False, max_silence=0.4))
    assert len(p.segments) == 2
    assert p.segments[0].end < p.segments[1].start


def test_short_internal_pauses_stay_in_one_segment():
    t = Transcript(words=[
        _w("a", 0.0, 0.2),
        _w("b", 0.4, 0.6),  # 0.2s gap
        _w("c", 0.8, 1.0),
    ])
    p = plan(t, PlanOptions(detect_false_starts=False, max_silence=0.5))
    assert len(p.segments) == 1


def test_false_start_drops_short_opener():
    t = Transcript(words=[
        # short opener
        _w("the", 0.0, 0.2),
        _w("answer", 0.3, 0.7),
        # 0.7s pause, then a reformulation that starts with the same word
        _w("the", 1.4, 1.6),
        _w("answer", 1.7, 2.1),
        _w("is", 2.2, 2.4),
        _w("forty", 2.5, 2.9),
    ])
    p = plan(t, PlanOptions())
    kept = [k.text for k in p.kept_words]
    # Opener "the answer" is dropped; the reformulation survives.
    assert kept.count("answer") == 1
    assert kept[0] == "the"


def test_kept_words_are_in_final_timeline_space():
    t = Transcript(words=[
        _w("hello", 10.0, 10.4),
        _w("world", 10.5, 10.9),
    ])
    p = plan(t, PlanOptions(detect_false_starts=False))
    # First kept word should land near time 0 in final timeline (after edge_pad).
    assert p.kept_words[0].final_start < 0.2
    # Total final duration is approximately segment duration.
    assert abs(p.kept_words[1].final_end - p.total_duration) < 0.2


def test_empty_transcript_yields_empty_plan():
    p = plan(Transcript(words=[]))
    assert p.segments == []
    assert p.kept_words == []


def test_min_segment_dur_drops_tiny_spans():
    t = Transcript(words=[
        _w("hi", 0.0, 0.05),  # 50ms — below default min_segment_dur of 200ms
        _w("longer", 5.0, 5.8),
        _w("phrase", 5.9, 6.4),
    ])
    p = plan(t, PlanOptions(detect_false_starts=False, max_silence=0.5,
                            min_segment_dur=0.2))
    # The tiny first word is dropped; only the longer segment survives.
    assert len(p.segments) == 1
    assert all(k.text != "hi" for k in p.kept_words)


def test_multiple_files_produce_segments_per_file():
    t = Transcript(words=[
        _w("first", 0.0, 0.5, file="a.mp4"),
        _w("clip", 0.6, 1.0, file="a.mp4"),
        _w("second", 0.0, 0.5, file="b.mp4"),
        _w("clip", 0.6, 1.0, file="b.mp4"),
    ])
    p = plan(t, PlanOptions(detect_false_starts=False))
    assert {s.file for s in p.segments} == {"a.mp4", "b.mp4"}
