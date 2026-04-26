from __future__ import annotations

from videoedit.plan import KeptWord
from videoedit.subtitles import SubtitleStyle, build_ass, group_two_words


def _kw(text: str, s: float, e: float) -> KeptWord:
    return KeptWord(text=text, final_start=s, final_end=e)


def test_pairs_consecutive_words():
    cues = group_two_words([_kw("hello", 0, 0.4), _kw("world", 0.5, 0.9)])
    assert len(cues) == 1
    assert cues[0].text == "HELLO WORLD"
    assert cues[0].start == 0
    assert cues[0].end >= 0.9


def test_breaks_on_large_gap():
    cues = group_two_words([
        _kw("first", 0, 0.4),
        _kw("phrase", 0.5, 0.9),
        _kw("second", 3.0, 3.5),  # 2.1s gap
        _kw("phrase", 3.6, 4.0),
    ])
    texts = [c.text for c in cues]
    assert "FIRST PHRASE" in texts
    assert "SECOND PHRASE" in texts


def test_singleton_at_end_is_kept():
    cues = group_two_words([_kw("alone", 0, 0.4)])
    assert len(cues) == 1
    assert cues[0].text == "ALONE"


def test_min_dur_extends_short_cues_without_overlap():
    cues = group_two_words(
        [_kw("a", 0, 0.05), _kw("b", 0.06, 0.10), _kw("c", 0.6, 0.7)],
        min_dur=0.3,
    )
    # First cue (a b) gets extended but capped before next cue.
    assert cues[0].end <= cues[1].start


def test_uppercases_and_strips_punct():
    cues = group_two_words([_kw("Hello,", 0, 0.4), _kw("world!", 0.5, 0.9)])
    assert cues[0].text == "HELLO WORLD"


def test_build_ass_contains_expected_sections():
    cues = group_two_words([_kw("hi", 0, 0.4), _kw("there", 0.5, 0.9)])
    ass = build_ass(cues)
    assert "[Script Info]" in ass
    assert "[V4+ Styles]" in ass
    assert "[Events]" in ass
    assert "Dialogue:" in ass
    assert "HI THERE" in ass
    # Style line uses our defaults.
    assert "Style: Default,Arial,96" in ass


def test_build_ass_respects_custom_resolution():
    ass = build_ass([], SubtitleStyle(play_res_x=1280, play_res_y=720))
    assert "PlayResX: 1280" in ass
    assert "PlayResY: 720" in ass


def test_build_ass_empty_when_no_cues():
    ass = build_ass([])
    assert "Dialogue:" not in ass
