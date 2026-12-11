"""agy CLI로 대본을 분석해 쇼츠 후보 구간과 문구를 받는다.

agy에게는 줄 번호만 고르게 하고, 줄 번호를 실제 시각으로 바꾸는 일은 코드가 한다.
긴 대본에서 LLM이 '1:23:45'를 초로 바꾸다 틀리는 일을 막기 위해서다.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config, doctor
from .models import AnalyzeOptions, ClipCandidate, Segment, VideoMeta

PROMPT_BUDGET = 700_000  # bytes; macOS ARG_MAX(1MB) 아래로
EDGE_PAD = 0.15

LANG_NAMES = {
    "ko": "Korean", "en": "English", "ja": "Japanese", "zh": "Chinese", "es": "Spanish",
    "fr": "French", "de": "German", "pt": "Portuguese", "vi": "Vietnamese", "id": "Indonesian",
}

CLIP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"},
                    "score": {"type": "number"},
                    "title": {"type": "string"},
                    "hook_text": {"type": "string"},
                    "bottom_text": {"type": "string"},
                    "reason": {"type": "string"},
                    "post_caption": {"type": "string"},
                    "hashtags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["start_line", "end_line", "score", "title", "hook_text",
                             "bottom_text", "reason", "post_caption", "hashtags"],
            },
        }
    },
    "required": ["clips"],
}


class AnalysisError(RuntimeError):
    pass


@dataclass
class Line:
    index: int
    start: float
    end: float
    text: str


def fmt_ts(sec: float) -> str:
    s = int(sec)
    h, m, s = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def build_lines(segments: list[Segment], window: float = 0.0) -> list[Line]:
    """세그먼트를 번호 붙은 줄로 만든다. window>0이면 그 초 단위로 합친다."""
    lines: list[Line] = []
    cur: list[Segment] = []
    for seg in segments:
        if not seg.text.strip():
            continue
        if cur and (window <= 0 or seg.start - cur[0].start >= window):
            lines.append(Line(len(lines), cur[0].start, cur[-1].end, " ".join(s.text for s in cur)))
            cur = []
        cur.append(seg)
    if cur:
        lines.append(Line(len(lines), cur[0].start, cur[-1].end, " ".join(s.text for s in cur)))
    return lines


def render_transcript(lines: list[Line]) -> str:
    return "\n".join(f"#{ln.index} [{fmt_ts(ln.start)}] {ln.text}" for ln in lines)


def build_prompt(meta: VideoMeta, lines: list[Line], opts: AnalyzeOptions) -> str:
    lang = opts.copy_language or meta.language or ""
    lang_name = LANG_NAMES.get(lang.split("-")[0], lang) or "the same language as the transcript"
    chapters = "\n".join(f"- [{fmt_ts(c.start)}] {c.title}" for c in meta.chapters) or "(none)"
    desc = meta.description.strip()[:1500] or "(none)"
    extra = f"\nExtra instructions from the editor:\n{opts.instructions.strip()}\n" if opts.instructions.strip() else ""
    return f"""You are an expert short-form video editor. From the numbered transcript of a long YouTube video below, pick the {opts.clip_count} best self-contained moments to cut into vertical YouTube Shorts / Instagram Reels.

Rules:
- Do not use any tools. Do not read, search or write files. Answer only from the text in this message.
- Each clip is a contiguous range of transcript lines start_line..end_line (inclusive), using the # numbers. Each line's [time] is when that line starts.
- Clip length (from the start of start_line to the start of the line after end_line) must be between {opts.min_sec:g} and {opts.max_sec:g} seconds.
- A clip must make sense on its own: start at the beginning of a thought (a hook, question or bold claim is ideal) and end right after the payoff or punchline, never mid-sentence.
- Prefer strong hooks, surprising or controversial claims, emotional or funny moments, concrete tips, and complete mini-stories. Avoid intros, greetings, sponsor reads, outros and filler.
- Clips must not overlap. Order them best first. score is the estimated viral potential from 1 to 10.
- title: short internal label, at most 30 characters.
- hook_text: on-screen headline shown at the top for the whole clip. At most 2 short lines (about 14 Korean characters or 26 Latin characters per line), separated by "\\n". It must make viewers keep watching without spoiling the payoff.
- bottom_text: short fixed text for the bottom of the screen, such as a teaser or "full video on the channel". At most 30 characters. May be empty.
- post_caption: 1-2 sentence description to paste when uploading.
- hashtags: 3 to 6 hashtags, each starting with '#'.
- Never use emoji anywhere.
- Write title, hook_text, bottom_text, post_caption and hashtags in {lang_name}. Write reason in Korean, explaining to the editor in one or two sentences why this moment works.
{extra}
Video title: {meta.title}
Channel: {meta.channel}
Duration: {fmt_ts(meta.duration)}
Chapters:
{chapters}
Description (truncated):
{desc}

Transcript (#line [start time] text):
{render_transcript(lines)}
"""


def fit_prompt(meta: VideoMeta, segments: list[Segment], opts: AnalyzeOptions) -> tuple[str, list[Line]]:
    for window in (0, 10, 20, 40):
        lines = build_lines(segments, window)
        prompt = build_prompt(meta, lines, opts)
        if len(prompt.encode()) <= PROMPT_BUDGET:
            return prompt, lines
    raise AnalysisError("대본이 너무 깁니다. 영상 길이를 줄이거나 다른 영상을 써 주세요.")


def run_agy(prompt: str, model: str | None = None, timeout: int | None = None) -> dict[str, Any]:
    timeout = timeout or config.AGY_TIMEOUT_SEC
    with tempfile.TemporaryDirectory(prefix="reelser_agy_") as tmp:
        schema = Path(tmp) / "schema.json"
        schema.write_text(json.dumps(CLIP_SCHEMA))
        work = Path(tmp) / "empty"
        work.mkdir()
        args = [config.AGY_BIN, "-p=" + prompt, "--output-format", "json",
                "--json-schema", str(schema.resolve()), "--mode", "plan",
                "--print-timeout", f"{timeout}s"]
        if model or config.AGY_MODEL:
            args += ["--model", model or config.AGY_MODEL]
        try:
            proc = subprocess.run(args, cwd=work, capture_output=True, text=True,
                                  timeout=timeout + 60)
        except FileNotFoundError as e:
            raise AnalysisError("agy CLI를 찾지 못했습니다. agy가 설치되어 있고 PATH에 있는지 확인하세요.") from e
        except subprocess.TimeoutExpired as e:
            raise AnalysisError(f"agy가 {timeout}초 안에 답하지 않았습니다.") from e
    out = proc.stdout.strip()
    try:
        envelope = json.loads(out[out.find("{"):]) if "{" in out else {}
    except json.JSONDecodeError:
        envelope = {}
    if proc.returncode != 0 or envelope.get("status") != "SUCCESS":
        if doctor.agy_signed_in(config.AGY_BIN) is False:
            raise AnalysisError("agy가 로그인돼 있지 않습니다. " + doctor.AGY_LOGIN_HINT)
        detail = envelope.get("error") or envelope.get("response") or proc.stderr or out
        raise AnalysisError(f"agy 실행 실패: {str(detail).strip()[:800]}")
    return envelope


def extract_clips(envelope: dict[str, Any]) -> list[dict[str, Any]]:
    data = envelope.get("structured_output")
    if not isinstance(data, dict):
        # structured_output이 없으면 응답 본문의 마지막 JSON 객체를 찾아 본다
        text = envelope.get("response") or ""
        idx = text.rfind('{"clips"')
        if idx >= 0:
            try:
                data = json.loads(text[idx:].strip().splitlines()[0])
            except Exception:
                data = None
    if not isinstance(data, dict) or not isinstance(data.get("clips"), list):
        raise AnalysisError("agy 응답에서 후보 목록을 찾지 못했습니다.")
    return data["clips"]


def _strip_hash(tags: list[Any]) -> list[str]:
    out = []
    for t in tags:
        t = str(t).strip().replace(" ", "")
        if not t:
            continue
        out.append(t if t.startswith("#") else f"#{t}")
    return out[:8]


def to_candidates(
    raw: list[dict[str, Any]],
    lines: list[Line],
    duration: float,
    opts: AnalyzeOptions,
) -> list[ClipCandidate]:
    """줄 번호를 시각으로 바꾸고, 길이·겹침을 검사해 후보를 만든다."""
    n = len(lines)
    tolerance = 0.35  # 길이 범위를 이만큼 벗어나도 받아 준다 (비율)
    picked: list[ClipCandidate] = []
    for item in raw:
        try:
            a, b = int(item["start_line"]), int(item["end_line"])
        except (KeyError, TypeError, ValueError):
            continue
        if a > b:
            a, b = b, a
        if a < 0 or b >= n:
            continue
        start = max(0.0, lines[a].start - EDGE_PAD)
        # 끝: 마지막 말이 잘리지 않게 조금 늘리되 다음 줄의 말은 넣지 않는다
        end = lines[b].end + 0.5
        if b + 1 < n:
            end = min(end, lines[b + 1].start - 0.02)
        end = max(end, lines[b].end)
        if duration:
            end = min(end, duration)
        length = end - start
        if length < opts.min_sec * (1 - tolerance) or length > opts.max_sec * (1 + tolerance):
            continue
        if length > 180:
            end = start + 180
        if any(start < c.end and c.start < end for c in picked):
            continue
        picked.append(
            ClipCandidate(
                id=f"c{len(picked) + 1}",
                start=round(start, 3),
                end=round(end, 3),
                score=float(item.get("score") or 0),
                title=str(item.get("title") or "").strip(),
                hook_text=str(item.get("hook_text") or "").replace("\\n", "\n").strip(),
                bottom_text=str(item.get("bottom_text") or "").strip(),
                reason=str(item.get("reason") or "").strip(),
                post_caption=str(item.get("post_caption") or "").strip(),
                hashtags=_strip_hash(item.get("hashtags") or []),
            )
        )
    picked.sort(key=lambda c: c.score, reverse=True)
    for i, c in enumerate(picked):
        c.id = f"c{i + 1}"
    return picked


def analyze(
    meta: VideoMeta,
    segments: list[Segment],
    opts: AnalyzeOptions,
    retries: int = 1,
) -> list[ClipCandidate]:
    if not segments:
        raise AnalysisError("분석할 대본이 없습니다.")
    prompt, lines = fit_prompt(meta, segments, opts)
    last: Exception | None = None
    for _ in range(retries + 1):
        try:
            envelope = run_agy(prompt, opts.model)
            cands = to_candidates(extract_clips(envelope), lines, meta.duration, opts)
            if cands:
                return cands
            last = AnalysisError("agy가 조건에 맞는 구간을 찾지 못했습니다. 길이 범위를 넓혀 보세요.")
        except AnalysisError as e:
            last = e
    assert last is not None
    raise last
