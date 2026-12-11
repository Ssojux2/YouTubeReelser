"""데이터 모델. 서버 API와 디스크(job.json)에 같은 모양으로 쓴다."""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------- 대본


class Word(BaseModel):
    start: float
    end: float
    text: str
    space_before: bool = True  # 원문에서 앞에 공백이 있었는가 (일본어·중국어는 대개 False)


class Segment(BaseModel):
    start: float
    end: float
    text: str
    words: list[Word] = Field(default_factory=list)


class Transcript(BaseModel):
    language: str | None = None
    source: Literal["manual", "auto", "asr"]
    segments: list[Segment]


# ---------------------------------------------------------------- 영상 정보


class Chapter(BaseModel):
    start: float
    end: float
    title: str


class VideoMeta(BaseModel):
    id: str
    url: str
    title: str
    duration: float
    channel: str = ""
    description: str = ""
    width: int | None = None
    height: int | None = None
    language: str | None = None
    thumbnail: str | None = None
    chapters: list[Chapter] = Field(default_factory=list)


# ---------------------------------------------------------------- 분석


class AnalyzeOptions(BaseModel):
    clip_count: int = Field(5, ge=1, le=15)
    min_sec: float = Field(20, ge=5, le=180)
    max_sec: float = Field(60, ge=10, le=180)
    model: str | None = None
    copy_language: str = ""  # 문구 언어. 빈 값이면 영상 언어
    instructions: str = ""  # 사용자가 덧붙이는 분석 지시


class ClipCandidate(BaseModel):
    id: str
    start: float
    end: float
    score: float = 0
    title: str = ""
    hook_text: str = ""
    bottom_text: str = ""
    reason: str = ""
    post_caption: str = ""
    hashtags: list[str] = Field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start


# ---------------------------------------------------------------- 렌더 사양


class Layout(BaseModel):
    """영상 창(박스) 모델. 화면 가운데에 비율 aspect의 창을 놓고, 원본이 그 창을 꽉 채우게 자른다.

    aspect=0(원본 비율)·size=1이면 원본 전체가 화면 폭에 맞게 보이고,
    aspect=9/16·size=1이면 화면 전체를 채우는 크롭이 된다.
    """

    aspect: float = Field(0.0, ge=0, le=3)  # 창의 가로/세로. 0이면 원본 비율
    size: float = Field(1.0, ge=0.3, le=1)  # 화면에 들어가는 가장 큰 창 대비 크기
    zoom: float = Field(1.0, ge=1, le=3)  # 창 안에서 원본 확대
    pan_x: float = Field(0.0, ge=-1, le=1)  # 창 안에서 보이는 부분 (좌우)
    pan_y: float = Field(0.0, ge=-1, le=1)  # 창 안에서 보이는 부분 (상하)
    offset_y: float = Field(0.0, ge=-1, le=1)  # 화면에서 창의 상하 위치. 0이면 가운데
    background: Literal["blur", "black", "color"] = "blur"
    bg_color: str = "#000000"
    blur: float = Field(20, ge=0, le=60)  # 1080 기준 블러 반경(px)을 270폭에서 쓸 sigma로 환산
    bg_dim: float = Field(0.3, ge=0, le=1)  # 배경을 어둡게 하는 정도


class TextStyle(BaseModel):
    font: str = ""  # 빈 값이면 기본 폰트
    size: int = Field(72, ge=12, le=300)
    color: str = "#FFFFFF"
    stroke_color: str = "#000000"
    stroke_width: int = Field(6, ge=0, le=30)
    box: bool = False
    box_color: str = "#000000"
    box_opacity: float = Field(0.55, ge=0, le=1)
    line_spacing: float = Field(1.18, ge=0.8, le=2.5)
    max_width: int = Field(960, ge=200, le=1080)
    align: Literal["left", "center", "right"] = "center"


class TextLayer(BaseModel):
    enabled: bool = True
    text: str = ""
    y: int = Field(240, ge=0, le=1920)
    anchor: Literal["top", "center", "bottom"] = "top"
    style: TextStyle = Field(default_factory=TextStyle)


class Caption(BaseModel):
    start: float  # 클립 시작 기준 초
    end: float
    text: str


class CaptionTrack(BaseModel):
    enabled: bool = True
    y: int = Field(1330, ge=0, le=1920)  # 자막 블록의 세로 중심 (16:9 맞춤일 때 영상 바로 아래)
    max_lines: int = Field(2, ge=1, le=4)
    style: TextStyle = Field(
        default_factory=lambda: TextStyle(size=64, stroke_width=7, max_width=900)
    )
    items: list[Caption] = Field(default_factory=list)


def _default_top() -> TextLayer:
    return TextLayer(y=250, anchor="top", style=TextStyle(size=84, stroke_width=8))


def _default_bottom() -> TextLayer:
    return TextLayer(
        y=1500, anchor="bottom", style=TextStyle(size=46, stroke_width=5, max_width=900)
    )


class RenderSpec(BaseModel):
    start: float
    end: float
    layout: Layout = Field(default_factory=Layout)
    top: TextLayer = Field(default_factory=_default_top)
    bottom: TextLayer = Field(default_factory=_default_bottom)
    captions: CaptionTrack = Field(default_factory=CaptionTrack)
    candidate_id: str | None = None
    title: str = ""  # 파일 이름에 씀


# ---------------------------------------------------------------- 작업 상태

StepName = Literal["metadata", "transcript", "analysis", "download"]
StepStatus = Literal["pending", "running", "done", "error", "skipped"]


class StepState(BaseModel):
    status: StepStatus = "pending"
    progress: float = 0
    message: str = ""


def _default_steps() -> dict[str, StepState]:
    return {name: StepState() for name in ("metadata", "transcript", "analysis", "download")}


class Job(BaseModel):
    id: str
    url: str
    created_at: float = Field(default_factory=time.time)
    meta: VideoMeta | None = None
    options: AnalyzeOptions = Field(default_factory=AnalyzeOptions)
    steps: dict[str, StepState] = Field(default_factory=_default_steps)
    candidates: list[ClipCandidate] = Field(default_factory=list)
    transcript_source: str | None = None
    error: str | None = None


class RenderState(BaseModel):
    id: str
    job_id: str
    status: Literal["queued", "running", "done", "error"] = "queued"
    progress: float = 0
    message: str = ""
    filename: str = ""
    created_at: float = Field(default_factory=time.time)
