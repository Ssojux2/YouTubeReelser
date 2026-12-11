"""ffmpeg로 9:16 클립을 인코딩한다."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable

from PIL import Image

from . import config
from .layout import ffmpeg_rects, placement_for
from .models import RenderSpec
from .textrender import LayerSet

ProgressCb = Callable[[float, str], None]

# 캡션이 이보다 많으면 overlay 입력을 하나씩 늘리지 않고 ffconcat 이미지 스트림 하나로 묶는다
MAX_CAPTION_INPUTS = 40


class RenderError(RuntimeError):
    pass


@dataclass(frozen=True)
class SourceInfo:
    width: int
    height: int
    duration: float
    fps: float
    has_audio: bool


def probe(path: Path) -> SourceInfo:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_entries", "stream=codec_type,width,height,avg_frame_rate,r_frame_rate:stream_side_data=rotation:format=duration",
            str(path),
        ],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(out.stdout)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        raise RenderError("영상 스트림이 없습니다")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list") or []:
        rot = int(sd.get("rotation", 0) or 0)
    if abs(rot) in (90, 270):
        w, h = h, w

    def rate(s: str) -> float:
        try:
            a, b = s.split("/")
            return float(a) / float(b) if float(b) else 0.0
        except Exception:
            return 0.0

    fps = rate(v.get("avg_frame_rate", "0/0")) or rate(v.get("r_frame_rate", "0/0")) or 30.0
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    return SourceInfo(w, h, float(data.get("format", {}).get("duration", 0) or 0), fps, has_audio)


def output_fps(src_fps: float) -> float:
    if src_fps <= 0:
        return config.OUT_FPS
    if src_fps <= 30.5:
        return round(src_fps, 3)
    half = src_fps / 2
    return round(half, 3) if half >= 23.9 else config.OUT_FPS


@lru_cache(maxsize=1)
def videotoolbox_available() -> bool:
    try:
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=256x256:d=0.2",
             "-c:v", "h264_videotoolbox", "-f", "null", "-"],
            capture_output=True, timeout=20,
        )
        return r.returncode == 0
    except Exception:
        return False


def encoder_args(encoder: str) -> list[str]:
    if encoder == "h264_videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-b:v", "12M", "-maxrate", "16M",
                "-profile:v", "high", "-allow_sw", "1"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-profile:v", "high"]


def pick_encoder() -> str:
    if config.VIDEO_ENCODER in ("libx264", "h264_videotoolbox"):
        return config.VIDEO_ENCODER
    return "h264_videotoolbox" if videotoolbox_available() else "libx264"


def _hex(color: str) -> str:
    c = color.lstrip("#")
    return "0x" + (c if len(c) == 6 else "000000")


def _write_concat(layers: LayerSet, duration: float, work: Path) -> Path:
    """캡션을 전체 화면 PNG의 ffconcat 스트림으로 만든다 (빈 구간은 투명 PNG)."""
    W, H = config.OUT_W, config.OUT_H
    blank = work / "blank.png"
    Image.new("RGBA", (W, H), (0, 0, 0, 0)).save(blank)
    lines = ["ffconcat version 1.0"]
    t = 0.0
    entries: list[tuple[Path, float]] = []
    for i, c in enumerate(sorted(layers.captions, key=lambda c: c.start)):
        if c.start > t + 1e-3:
            entries.append((blank, c.start - t))
        full = work / f"capfull_{i:04d}.png"
        canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        img = Image.open(c.path).convert("RGBA")
        crop = img.crop((max(0, -c.x), max(0, -c.y), img.width, img.height))
        canvas.alpha_composite(crop, (max(0, c.x), max(0, c.y)))
        canvas.save(full, compress_level=1)
        s = max(c.start, t)
        entries.append((full, max(0.001, c.end - s)))
        t = c.end
    if t < duration:
        entries.append((blank, duration - t))
    for p, d in entries:
        lines += [f"file '{p.as_posix()}'", f"duration {d:.3f}"]
    lines.append(f"file '{entries[-1][0].as_posix()}'")
    path = work / "captions.ffconcat"
    path.write_text("\n".join(lines) + "\n")
    return path


def build_command(
    src: Path,
    info: SourceInfo,
    spec: RenderSpec,
    layers: LayerSet,
    out: Path,
    encoder: str,
    work: Path,
) -> list[str]:
    W, H = config.OUT_W, config.OUT_H
    start = max(0.0, spec.start)
    duration = max(0.1, spec.end - spec.start)
    fps = output_fps(info.fps)
    lay = spec.layout

    p = placement_for(lay, info.width, info.height)
    (cw, ch, cx, cy), (dw, dh, dx, dy) = ffmpeg_rects(p, info.width, info.height)

    args = ["ffmpeg", "-y", "-hide_banner", "-nostats", "-progress", "pipe:1",
            "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(src)]
    n_inputs = 1
    overlay_idx = None
    if layers.overlay:
        args += ["-i", str(layers.overlay)]
        overlay_idx = n_inputs
        n_inputs += 1

    caption_inputs: list[tuple[int, object]] = []
    concat_idx = None
    if len(layers.captions) > MAX_CAPTION_INPUTS:
        concat = _write_concat(layers, duration, work)
        args += ["-f", "concat", "-safe", "0", "-i", str(concat)]
        concat_idx = n_inputs
        n_inputs += 1
    else:
        for c in layers.captions:
            args += ["-i", str(c.path)]
            caption_inputs.append((n_inputs, c))
            n_inputs += 1

    base = f"[0:v]fps={fps},setsar=1"
    fg = f"crop={cw}:{ch}:{cx}:{cy},scale={dw}:{dh}:flags=lanczos"
    f: list[str] = []
    if p.covers:
        f.append(f"{base},{fg},format=yuv420p[v0]")
    elif lay.background == "blur":
        k = max(0.0, 1.0 - lay.bg_dim)
        sigma = max(0.0, lay.blur / 4)  # 270폭에서의 sigma (1080 기준 blur를 1/4로)
        blur = f",gblur=sigma={sigma:.2f}" if sigma > 0 else ""
        f.append(f"{base},split=2[bsrc][fsrc]")
        f.append(
            f"[bsrc]scale=270:480:force_original_aspect_ratio=increase,crop=270:480{blur},"
            f"colorchannelmixer=rr={k:.3f}:gg={k:.3f}:bb={k:.3f},"
            f"scale={W}:{H}:flags=bicubic,format=yuv420p[bg]"
        )
        f.append(f"[fsrc]{fg}[fg]")
        f.append(f"[bg][fg]overlay={dx}:{dy}:format=auto[v0]")
    else:
        color = "#000000" if lay.background == "black" else lay.bg_color
        f.append(f"{base},{fg},pad={W}:{H}:{dx}:{dy}:color={_hex(color)},format=yuv420p[v0]")

    cur = "v0"
    step = 0

    def nxt() -> str:
        nonlocal step
        step += 1
        return f"v{step}"

    if overlay_idx is not None:
        o = nxt()
        f.append(f"[{cur}][{overlay_idx}:v]overlay=0:0:format=auto[{o}]")
        cur = o
    if concat_idx is not None:
        o = nxt()
        f.append(f"[{concat_idx}:v]format=rgba[capstream]")
        f.append(f"[{cur}][capstream]overlay=0:0:format=auto:eof_action=pass[{o}]")
        cur = o
    for idx, c in caption_inputs:
        o = nxt()
        f.append(
            f"[{cur}][{idx}:v]overlay={c.x}:{c.y}:format=auto:"
            f"enable='gte(t,{c.start:.3f})*lt(t,{c.end:.3f})'[{o}]"
        )
        cur = o
    f.append(f"[{cur}]format=yuv420p[out]")

    args += ["-filter_complex", ";".join(f), "-map", "[out]"]
    if info.has_audio:
        args += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    args += encoder_args(encoder)
    args += ["-r", f"{fps}", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
             "-t", f"{duration:.3f}", str(out)]
    return args


def _run(args: list[str], duration: float, progress: ProgressCb | None, log: Path,
         cancel: threading.Event | None) -> None:
    with open(log, "w") as errf:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=errf, text=True)
        assert proc.stdout
        for line in proc.stdout:
            if cancel is not None and cancel.is_set():
                proc.kill()
                proc.wait()
                raise RenderError("취소했습니다")
            key, _, val = line.strip().partition("=")
            if key == "out_time_us" and progress and val.isdigit():
                progress(min(0.99, int(val) / 1e6 / duration), "인코딩 중")
        proc.wait()
    if proc.returncode != 0:
        tail = log.read_text(errors="replace")[-1500:]
        raise RenderError(f"ffmpeg 실패 (code {proc.returncode})\n{tail}")


def render(
    src: Path,
    spec: RenderSpec,
    layers: LayerSet,
    out: Path,
    progress: ProgressCb | None = None,
    cancel: threading.Event | None = None,
) -> Path:
    info = probe(src)
    if spec.end <= spec.start:
        raise RenderError("끝 시각이 시작 시각보다 뒤여야 합니다")
    if info.duration and spec.start >= info.duration:
        raise RenderError("시작 시각이 영상 길이를 넘습니다")
    out.parent.mkdir(parents=True, exist_ok=True)
    duration = spec.end - spec.start
    encoder = pick_encoder()
    with tempfile.TemporaryDirectory(prefix="reelser_") as tmp:
        work = Path(tmp)
        log = out.with_suffix(".log")
        args = build_command(src, info, spec, layers, out, encoder, work)
        try:
            _run(args, duration, progress, log, cancel)
        except RenderError:
            if encoder == "libx264" or (cancel is not None and cancel.is_set()):
                raise
            # 하드웨어 인코더가 실패하면 소프트웨어 인코더로 한 번 더
            args = build_command(src, info, spec, layers, out, "libx264", work)
            _run(args, duration, progress, log, cancel)
    if progress:
        progress(1.0, "완료")
    return out
