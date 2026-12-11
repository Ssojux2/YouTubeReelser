"""실행에 필요한 도구 점검. 실행기(cli.py)와 웹 화면(/api/health)이 같은 결과를 쓴다."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from dataclasses import asdict, dataclass

from . import config


@dataclass(frozen=True)
class Check:
    key: str
    label: str
    ok: bool
    required: bool  # 없으면 핵심 기능(분석·다운로드·렌더)이 안 된다
    detail: str  # 찾은 경로나 상태
    hint: str  # 없을 때 고치는 방법

    def as_dict(self) -> dict:
        return asdict(self)


AGY_LOGIN_HINT = "터미널에서 agy login을 실행해 자기 Google 계정으로 로그인하세요. 분석은 로그인한 계정의 사용량으로 돌아갑니다."


def agy_signed_in(agy: str) -> bool | None:
    """`agy login --status`로 이 컴퓨터의 agy가 로그인돼 있는지 본다. 알 수 없으면 None.

    계정 이름(이메일)은 읽지도 보여 주지도 않는다.
    """
    try:
        proc = subprocess.run([agy, "login", "--status"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode in (0, 1):
        return proc.returncode == 0
    return None  # --status를 모르는 옛 버전 등


def _agy_check() -> Check:
    label = "agy (Antigravity CLI)"
    agy = shutil.which(config.AGY_BIN)
    if not agy:
        return Check("agy", label, False, True, "",
                     "구간 추천에 필요합니다. Antigravity CLI(agy)를 설치한 뒤 " + AGY_LOGIN_HINT)
    signed = agy_signed_in(agy)
    if signed is False:
        return Check("agy", label, False, True, agy, "agy가 로그인돼 있지 않습니다. " + AGY_LOGIN_HINT)
    return Check("agy", label, True, True, agy + ("" if signed else " · 로그인 상태 확인 못 함"), AGY_LOGIN_HINT)


def run_checks() -> list[Check]:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    js = shutil.which("node") or shutil.which("deno")
    asr = importlib.util.find_spec("mlx_whisper") is not None
    return [
        Check("ffmpeg", "ffmpeg", bool(ffmpeg and ffprobe), True,
              ffmpeg or "", "영상을 자르고 만드는 데 필요합니다. 터미널에서: brew install ffmpeg"),
        _agy_check(),
        Check("js", "Node.js", bool(js), True,
              js or "", "YouTube에서 영상을 받는 데 필요합니다. 터미널에서: brew install node"),
        Check("asr", "음성 인식 (선택)", asr, False,
              "설치됨" if asr else "", "자막 없는 영상에만 필요합니다. 터미널에서: uv sync --extra asr"),
    ]


def missing_required(checks: list[Check]) -> list[Check]:
    return [c for c in checks if c.required and not c.ok]
