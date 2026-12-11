"""yt-dlp로 메타데이터, 자막(json3), 영상을 받는다."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import yt_dlp

from . import config
from .models import Chapter, VideoMeta

ProgressCb = Callable[[float, str], None]

_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
             "youtube-nocookie.com", "www.youtube-nocookie.com"}
_PATH_KINDS = {"shorts", "live", "embed", "v"}


class YoutubeError(RuntimeError):
    pass


def video_id_from_url(url: str) -> str | None:
    """YouTube 주소(또는 영상 ID)에서 11자 영상 ID를 꺼낸다. YouTube 주소가 아니면 None.

    호스트를 정확히 확인하므로 'https://evil.example/?v=...' 같은 주소는 받지 않는다.
    """
    url = url.strip()
    if _ID.fullmatch(url):
        return url
    if "://" not in url:
        url = "https://" + url
    try:
        u = urlsplit(url)
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    if u.scheme not in ("http", "https"):
        return None
    if host == "youtu.be":
        cand = u.path.strip("/").split("/")[0]
    elif host in _YT_HOSTS:
        parts = u.path.strip("/").split("/")
        if parts == ["watch"]:
            cand = (parse_qs(u.query).get("v") or [""])[0]
        elif len(parts) >= 2 and parts[0] in _PATH_KINDS:
            cand = parts[1]
        else:
            return None
    else:
        return None
    return cand if _ID.fullmatch(cand) else None


def canonical_url(video_id: str) -> str:
    """yt-dlp에는 사용자가 넣은 문자열 대신 ID로 다시 만든 주소만 넘긴다."""
    if not _ID.fullmatch(video_id):
        raise YoutubeError("올바른 YouTube 영상 ID가 아닙니다")
    return f"https://www.youtube.com/watch?v={video_id}"


def _base_opts() -> dict[str, Any]:
    runtimes: dict[str, dict] = {}
    if shutil.which("deno"):
        runtimes["deno"] = {}
    if shutil.which("node"):
        runtimes["node"] = {}
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "js_runtimes": runtimes or {"deno": {}},
    }
    if config.COOKIES_FROM_BROWSER:
        opts["cookiesfrombrowser"] = (config.COOKIES_FROM_BROWSER,)
    return opts


def fetch_info(url: str) -> dict[str, Any]:
    try:
        with yt_dlp.YoutubeDL(_base_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
            return ydl.sanitize_info(info)
    except yt_dlp.utils.DownloadError as e:
        raise YoutubeError(_clean_error(e)) from e


def meta_from_info(info: dict[str, Any], url: str) -> VideoMeta:
    chapters = [
        Chapter(start=c.get("start_time", 0), end=c.get("end_time", 0), title=c.get("title", ""))
        for c in (info.get("chapters") or [])
    ]
    return VideoMeta(
        id=info["id"],
        url=info.get("webpage_url") or url,
        title=info.get("title") or "",
        duration=float(info.get("duration") or 0),
        channel=info.get("channel") or info.get("uploader") or "",
        description=(info.get("description") or "")[:4000],
        width=info.get("width"),
        height=info.get("height"),
        language=detect_language(info),
        thumbnail=info.get("thumbnail"),
        chapters=chapters,
    )


def detect_language(info: dict[str, Any]) -> str | None:
    if info.get("language"):
        return info["language"]
    # 자동 자막의 '<lang>-orig' 트랙이 원어를 알려 준다
    for key in (info.get("automatic_captions") or {}):
        if key.endswith("-orig"):
            return key[: -len("-orig")]
    return None


def _lang_match(keys: list[str], lang: str) -> str | None:
    if lang in keys:
        return lang
    base = lang.split("-")[0]
    for k in keys:
        if k.split("-")[0] == base and not k.endswith("-orig"):
            return k
    return None


def pick_subtitle_track(info: dict[str, Any]) -> tuple[str, str, str] | None:
    """(언어, 'manual'|'auto', json3 URL)을 고른다. 원어 수동 자막 → 원어 자동 자막 순."""
    lang = detect_language(info)
    manual = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}

    def json3_url(tracks: list[dict]) -> str | None:
        for t in tracks:
            if t.get("ext") == "json3" and t.get("url"):
                return t["url"]
        return None

    candidates: list[tuple[str, str, list[dict]]] = []
    if lang:
        if k := _lang_match(list(manual), lang):
            candidates.append((k, "manual", manual[k]))
        if f"{lang}-orig" in auto:
            candidates.append((lang, "auto", auto[f"{lang}-orig"]))
        if lang in auto:
            candidates.append((lang, "auto", auto[lang]))
    elif len(manual) == 1:
        k = next(iter(manual))
        candidates.append((k, "manual", manual[k]))

    for k, kind, tracks in candidates:
        if u := json3_url(tracks):
            return k, kind, u
    return None


def download_json3(url: str) -> dict[str, Any]:
    with yt_dlp.YoutubeDL(_base_opts()) as ydl:
        with ydl.urlopen(url) as resp:
            return json.loads(resp.read().decode("utf-8"))


class _Progress:
    """yt-dlp progress hook → (0~1, 메시지). 영상+오디오 두 파일을 받으므로 단계별로 나눈다."""

    def __init__(self, cb: ProgressCb | None):
        self.cb = cb
        self.files: list[str] = []

    def hook(self, d: dict[str, Any]) -> None:
        if not self.cb:
            return
        name = d.get("filename") or ""
        if name and name not in self.files:
            self.files.append(name)
        part = max(0, len(self.files) - 1)
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            frac = (d.get("downloaded_bytes") or 0) / total if total else 0
            overall = min(0.98, (part + frac) / 2)
            speed = d.get("speed") or 0
            msg = f"{d.get('downloaded_bytes', 0) / 1e6:.0f}MB"
            if total:
                msg += f" / {total / 1e6:.0f}MB"
            if speed:
                msg += f" ({speed / 1e6:.1f}MB/s)"
            self.cb(overall, msg)
        elif d.get("status") == "finished":
            self.cb(min(0.98, (part + 1) / 2), "병합 중")


def download_video(url: str, dest: Path, progress: ProgressCb | None = None) -> Path:
    """dest(확장자 제외 경로 + .mp4)로 ≤MAX_HEIGHT h264/aac mp4를 받는다."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    p = _Progress(progress)
    opts = _base_opts() | {
        "format": "bv*+ba/b",
        "format_sort": [f"res:{config.MAX_HEIGHT}", "vcodec:h264", "acodec:aac"],
        "merge_output_format": "mp4",
        "outtmpl": str(dest.with_suffix("")) + ".%(ext)s",
        "progress_hooks": [p.hook],
        "overwrites": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except yt_dlp.utils.DownloadError as e:
        raise YoutubeError(_clean_error(e)) from e
    out = dest.with_suffix(".mp4")
    if not out.exists():
        raise YoutubeError("다운로드한 mp4 파일을 찾지 못했습니다.")
    return out


def download_audio(url: str, dest: Path, progress: ProgressCb | None = None) -> Path:
    """음성 인식용 오디오(m4a 우선)를 받는다."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    p = _Progress(progress)
    opts = _base_opts() | {
        "format": "ba[ext=m4a]/ba/b",
        "outtmpl": str(dest.with_suffix("")) + ".%(ext)s",
        "progress_hooks": [p.hook],
        "overwrites": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return Path(ydl.prepare_filename(info))
    except yt_dlp.utils.DownloadError as e:
        raise YoutubeError(_clean_error(e)) from e


def _clean_error(e: Exception) -> str:
    msg = str(e)
    msg = re.sub(r"\x1b\[[0-9;]*m", "", msg)
    return msg.replace("ERROR: ", "").strip()
