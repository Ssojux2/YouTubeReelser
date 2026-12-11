"""경로와 기본값. 환경 변수(REELSER_*)로 바꿀 수 있다."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("REELSER_DATA", ROOT / "data")).resolve()
JOBS_DIR = DATA_DIR / "jobs"
WEB_DIR = ROOT / "web"
FONTS_DIR = ROOT / "assets" / "fonts"

# 출력 규격 (YouTube Shorts / Instagram Reels)
OUT_W = 1080
OUT_H = 1920
OUT_FPS = 30

# 다운로드
MAX_HEIGHT = int(os.environ.get("REELSER_MAX_HEIGHT", "1080"))
COOKIES_FROM_BROWSER = os.environ.get("REELSER_COOKIES_FROM_BROWSER") or None

# agy (Antigravity CLI)
AGY_BIN = os.environ.get("REELSER_AGY") or shutil.which("agy") or "agy"
AGY_MODEL = os.environ.get("REELSER_AGY_MODEL") or None
AGY_TIMEOUT_SEC = int(os.environ.get("REELSER_AGY_TIMEOUT", "300"))

# 음성 인식 폴백 (자막이 없을 때)
ASR_MODEL = os.environ.get("REELSER_ASR_MODEL", "mlx-community/whisper-large-v3-turbo")

# 인코더: auto면 h264_videotoolbox를 먼저 쓰고 실패하면 libx264
VIDEO_ENCODER = os.environ.get("REELSER_ENCODER", "auto")

HOST = os.environ.get("REELSER_HOST", "127.0.0.1")
PORT = int(os.environ.get("REELSER_PORT", "8765"))

# 받아 줄 Host 헤더. 다른 사이트가 DNS 리바인딩으로 이 로컬 서버를 부르지 못하게 한다.
# REELSER_ALLOWED_HOSTS="*"면 검사하지 않는다 (같은 네트워크에 열 때).
_hosts = os.environ.get("REELSER_ALLOWED_HOSTS", "127.0.0.1,localhost,::1")
ALLOWED_HOSTS: set[str] | None = None if _hosts.strip() == "*" else {h.strip().lower() for h in _hosts.split(",") if h.strip()}
