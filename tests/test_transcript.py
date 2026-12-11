import json
from pathlib import Path

import pytest

from reelser.models import Segment, Word
from reelser.transcript import clean_caption_text, display_len, make_captions, parse_json3
from reelser.youtube import pick_subtitle_track, video_id_from_url

FIX = Path(__file__).parent / "fixtures"  # 지어낸 자막 (fixtures/make_fixtures.py로 만든다)


def load(name):
    return json.loads((FIX / name).read_text())


def test_parse_manual_json3_segments():
    segs = parse_json3(load("manual.en.json3"))
    assert len(segs) == 40
    assert segs[0].text == "Hi everyone, thanks for coming."
    assert segs[0].start == 27.103
    assert not segs[0].words
    for s in segs:
        assert s.end > s.start


def test_parse_auto_json3_words_and_no_overlap():
    segs = parse_json3(load("auto.en-orig.json3"))
    assert segs, "자동 자막 세그먼트가 있어야 한다"
    assert all("\n" not in s.text for s in segs)
    worded = [s for s in segs if s.words]
    assert worded, "자동 자막은 단어 시각을 가져야 한다"
    for a, b in zip(segs, segs[1:]):
        assert a.end <= b.start + 1e-6, "롤링 자막이 겹치면 안 된다"
    for s in worded:
        for w in s.words:
            assert s.start - 1e-6 <= w.start < w.end
        assert s.words[0].text == s.text.split()[0]


def test_make_captions_relative_times_and_limits():
    segs = parse_json3(load("auto.en-orig.json3"))
    start, end = 30.0, 60.0
    caps = make_captions(segs, start, end, max_chars=14, max_lines=2)
    assert caps
    for c in caps:
        assert 0 <= c.start < c.end <= end - start + 1e-6
        assert display_len(c.text) <= 28 + 6  # 마지막 단어 하나만큼 넘을 수 있다
    for a, b in zip(caps, caps[1:]):
        assert a.end <= b.start + 1e-6


def test_make_captions_without_word_timing_korean():
    segs = [
        Segment(start=0, end=4, text="오늘은 쇼츠 만드는 법을 알려드릴게요"),
        Segment(start=4, end=8, text="첫 번째는 후킹 문구입니다"),
    ]
    caps = make_captions(segs, 0, 8, max_chars=8, max_lines=1)
    assert len(caps) >= 3
    assert "".join(c.text.replace(" ", "") for c in caps) == "오늘은쇼츠만드는법을알려드릴게요첫번째는후킹문구입니다"


def test_clean_caption_text_removes_sound_tags():
    assert clean_caption_text("[Music] hello (Laughter) world") == "hello world"


def test_display_len_weights():
    assert display_len("가나다") == 3
    assert display_len("abc") < 2


def test_pick_subtitle_track_prefers_manual_then_orig():
    info = {
        "language": None,
        "subtitles": {"ko": [{"ext": "vtt", "url": "v"}, {"ext": "json3", "url": "manual-ko"}]},
        "automatic_captions": {
            "ko-orig": [{"ext": "json3", "url": "auto-ko-orig"}],
            "en": [{"ext": "json3", "url": "auto-en"}],
        },
    }
    assert pick_subtitle_track(info) == ("ko", "manual", "manual-ko")
    info["subtitles"] = {}
    assert pick_subtitle_track(info) == ("ko", "auto", "auto-ko-orig")
    info["automatic_captions"] = {}
    assert pick_subtitle_track(info) is None


def test_video_id_from_url():
    assert video_id_from_url("https://www.youtube.com/watch?v=AbC_dEf-123&t=10") == "AbC_dEf-123"
    assert video_id_from_url("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert video_id_from_url("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert video_id_from_url("not a url") is None
    assert video_id_from_url("youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert video_id_from_url("https://m.youtube.com/watch?v=dQw4w9WgXcQ&feature=share") == "dQw4w9WgXcQ"
    assert video_id_from_url("dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_video_id_rejects_non_youtube_hosts():
    for bad in [
        "https://evil.example/watch?v=dQw4w9WgXcQ",  # 다른 호스트
        "http://169.254.169.254/latest?v=dQw4w9WgXcQ",  # 내부 주소
        "https://www.youtube.com@evil.example/watch?v=dQw4w9WgXcQ",  # 사용자 정보로 속이기
        "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "file:///etc/passwd?v=dQw4w9WgXcQ",
        "javascript:alert(1)//youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=short",
    ]:
        assert video_id_from_url(bad) is None, bad


def test_canonical_url_is_built_from_id_only():
    from reelser.youtube import YoutubeError, canonical_url
    assert canonical_url("dQw4w9WgXcQ") == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    with pytest.raises(YoutubeError):
        canonical_url("../../etc/x")


def test_word_model_roundtrip():
    w = Word(start=1, end=2, text="hi")
    assert Word.model_validate(w.model_dump()) == w


def _norm(text):
    return " ".join(clean_caption_text(text).split())


def test_korean_auto_captions_keep_source_text():
    segs = parse_json3(load("auto.ko-orig.json3"))
    assert segs and sum(bool(s.words) for s in segs) > len(segs) * 0.8
    start, end = segs[0].start, segs[-1].end
    caps = make_captions(segs, start, end, max_chars=14, max_lines=2)
    joined = " ".join(c.text for c in caps)
    source = " ".join(s.text for s in segs)
    assert _norm(joined) == _norm(source)
    for c in caps:
        assert display_len(c.text) <= 28 + 8


def test_japanese_words_without_spaces_are_not_spaced():
    data = {"events": [
        {"tStartMs": 0, "dDurationMs": 3000, "segs": [
            {"utf8": "今日は"}, {"utf8": "いい", "tOffsetMs": 600}, {"utf8": "天気", "tOffsetMs": 1200},
            {"utf8": "ですね", "tOffsetMs": 1800}]},
    ]}
    segs = parse_json3(data)
    assert segs[0].text == "今日はいい天気ですね"
    caps = make_captions(segs, 0, 3)
    assert "".join(c.text for c in caps) == "今日はいい天気ですね"
    assert all(" " not in c.text for c in caps)


def test_clean_caption_text_removes_speaker_marks():
    assert clean_caption_text(">> 안녕하세요. >> 네.") == "안녕하세요. 네."
