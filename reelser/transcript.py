"""자막(json3) 파싱, 음성 인식 폴백, 쇼츠용 자막 나누기."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from . import config
from .models import Caption, Segment, Transcript, Word


class TranscriptUnavailable(RuntimeError):
    pass


# ---------------------------------------------------------------- json3


def _event_text(ev: dict[str, Any]) -> str:
    return "".join(s.get("utf8", "") for s in ev.get("segs") or [])


def parse_json3(data: dict[str, Any]) -> list[Segment]:
    """YouTube json3 자막을 세그먼트로 바꾼다.

    자동 자막은 이벤트 표시 시간이 겹치고(롤링), 단어마다 tOffsetMs가 있다.
    그래서 세그먼트 끝은 '다음 이벤트 시작'과 '자기 표시 끝' 중 빠른 쪽으로 잡는다.
    """
    events = []
    for ev in data.get("events") or []:
        if "segs" not in ev:
            continue
        text = _event_text(ev)
        if not text.strip():
            continue  # aAppend 줄바꿈 이벤트
        events.append(ev)

    segments: list[Segment] = []
    for i, ev in enumerate(events):
        start = ev.get("tStartMs", 0) / 1000
        own_end = start + ev.get("dDurationMs", 0) / 1000
        next_start = events[i + 1].get("tStartMs", 0) / 1000 if i + 1 < len(events) else None
        end = own_end
        if next_start is not None and next_start > start:
            end = min(own_end, next_start) if own_end > start else next_start
        if end <= start:
            end = start + 0.5

        words: list[Word] = []
        segs = ev.get("segs") or []
        if len(segs) > 1 or any("tOffsetMs" in s for s in segs):
            starts = [start + s.get("tOffsetMs", 0) / 1000 for s in segs]
            for j, s in enumerate(segs):
                raw = s.get("utf8", "").replace("\n", " ")
                w = raw.strip()
                if not w:
                    continue
                w_end = starts[j + 1] if j + 1 < len(segs) else end
                words.append(Word(
                    start=starts[j], end=max(w_end, starts[j] + 0.05), text=w,
                    # 이벤트(줄)의 첫 단어는 앞 줄과 띄운다
                    space_before=not words or raw[:1].isspace(),
                ))

        text = re.sub(r"\s+", " ", _event_text(ev).replace("\n", " ")).strip()
        segments.append(Segment(start=start, end=end, text=text, words=words))
    return segments


# ---------------------------------------------------------------- 음성 인식


def transcribe_audio(path: Path, language: str | None = None) -> Transcript:
    try:
        import mlx_whisper  # type: ignore
    except ImportError as e:
        raise TranscriptUnavailable(
            "이 영상은 자막을 받을 수 없습니다. 음성 인식을 쓰려면 "
            "`uv sync --extra asr`로 mlx-whisper를 설치한 뒤 다시 시도하세요."
        ) from e
    result = mlx_whisper.transcribe(
        str(path),
        path_or_hf_repo=config.ASR_MODEL,
        word_timestamps=True,
        language=language,
    )
    segments = []
    for s in result.get("segments", []):
        words = [
            Word(start=w["start"], end=w["end"], text=w["word"].strip(),
                 space_before=w["word"][:1].isspace())
            for w in s.get("words", [])
            if w.get("word", "").strip()
        ]
        segments.append(
            Segment(start=s["start"], end=s["end"], text=s["text"].strip(), words=words)
        )
    return Transcript(language=result.get("language") or language, source="asr", segments=segments)


# ---------------------------------------------------------------- 쇼츠용 자막

_SOUND_TAG = re.compile(r"[\[(][^\])]{1,40}[\])]")
_SENTENCE_END = re.compile(r"[.!?。！？…]$|[다요죠까네]\.?$")


def display_len(text: str) -> float:
    """화면 폭 기준 글자 수. 한글·한자 같은 전각 글자는 1, 라틴 문자는 0.55로 센다."""
    n = 0.0
    for ch in text:
        if ch.isspace():
            n += 0.3
        elif unicodedata.east_asian_width(ch) in ("W", "F"):
            n += 1
        else:
            n += 0.55
    return n


def join_words(words: list[Word]) -> str:
    """원문의 띄어쓰기를 살려 단어를 잇는다."""
    out = ""
    for i, w in enumerate(words):
        if i and w.space_before:
            out += " "
        out += w.text
    return out


def clean_caption_text(text: str) -> str:
    text = _SOUND_TAG.sub("", text)
    text = text.replace("&gt;&gt;", " ").replace(">>", " ")  # 자동 자막의 화자 바뀜 표시
    return re.sub(r"\s+", " ", text).strip()


def _words_in_range(segments: list[Segment], start: float, end: float) -> list[Word]:
    out: list[Word] = []
    for seg in segments:
        if seg.end <= start or seg.start >= end:
            continue
        if seg.words:
            words = seg.words
        else:
            # 수동 자막처럼 단어 시각이 없으면 글자 수 비례로 나눈다
            tokens = seg.text.split()
            total = sum(max(display_len(t), 0.5) for t in tokens) or 1
            t = seg.start
            words = []
            for tok in tokens:
                d = (seg.end - seg.start) * max(display_len(tok), 0.5) / total
                words.append(Word(start=t, end=t + d, text=tok))
                t += d
        for w in words:
            mid = (w.start + w.end) / 2
            if start <= mid < end:
                out.append(w)
    return out


def make_captions(
    segments: list[Segment],
    start: float,
    end: float,
    max_chars: float = 14,
    max_lines: int = 2,
    max_duration: float = 3.2,
) -> list[Caption]:
    """클립 구간[start, end]의 대본을 짧은 자막 덩어리로 나눈다. 시각은 클립 시작 기준."""
    words = [w for w in _words_in_range(segments, start, end) if clean_caption_text(w.text)]
    limit = max_chars * max_lines
    chunks: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        if cur:
            text = join_words(cur + [w])
            gap = w.start - cur[-1].end
            too_long = display_len(clean_caption_text(text)) > limit
            too_slow = w.end - cur[0].start > max_duration
            if too_long or too_slow or gap > 0.8:
                chunks.append(cur)
                cur = []
        cur.append(w)
        if _SENTENCE_END.search(w.text) and display_len(join_words(cur)) > max_chars * 0.6:
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)

    dur = end - start
    caps: list[Caption] = []
    for ch in chunks:
        text = clean_caption_text(join_words(ch))
        if not text:
            continue
        s = max(0.0, ch[0].start - start)
        e = min(dur, ch[-1].end - start)
        if e - s < 0.3:
            e = min(dur, s + 0.3)
        caps.append(Caption(start=round(s, 3), end=round(e, 3), text=text))

    # 짧은 틈은 앞 자막을 늘려 메운다 (깜빡임 방지)
    for a, b in zip(caps, caps[1:]):
        if 0 < b.start - a.end < 0.35:
            a.end = b.start
        if a.end > b.start:
            a.end = b.start
    return [c for c in caps if c.end > c.start]


def segments_text(segments: list[Segment], start: float, end: float) -> str:
    return " ".join(s.text for s in segments if s.end > start and s.start < end)
