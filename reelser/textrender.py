"""Pillow로 텍스트 레이어를 투명 PNG로 그린다.

설치된 ffmpeg에는 drawtext/libass가 없어서, 모든 글자는 여기서 이미지로 만든 뒤
ffmpeg overlay로 얹는다. 웹 미리보기도 같은 PNG를 쓰므로 미리보기와 결과가 같다.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont
from PIL import Image, ImageColor, ImageDraw, ImageFont

from . import config
from .models import Caption, CaptionTrack, RenderSpec, TextLayer, TextStyle

# 한글이 되는 시스템 폰트. 처음 찾은 것들을 쓰고, assets/fonts에 넣은 폰트가 먼저 나온다.
SYSTEM_FONTS = [
    Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),  # macOS
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),  # Debian/Ubuntu fonts-noto-cjk
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc"),  # Fedora
    Path("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),  # fonts-nanum
    Path("C:/Windows/Fonts/malgunbd.ttf"),  # Windows 맑은 고딕
    Path("C:/Windows/Fonts/malgun.ttf"),
]


# ---------------------------------------------------------------- 폰트


@dataclass(frozen=True)
class FontFace:
    id: str
    family: str
    style: str
    path: str
    index: int

    @property
    def label(self) -> str:
        return f"{self.family} {self.style}"


def _faces_in(path: Path) -> list[FontFace]:
    faces = []
    try:
        if path.suffix.lower() == ".ttc":
            fonts = TTCollection(str(path), lazy=True).fonts
        else:
            fonts = [TTFont(str(path), lazy=True)]
    except Exception:
        return []
    for i, f in enumerate(fonts):
        name = f["name"]
        family = name.getBestFamilyName() or path.stem
        style = name.getBestSubFamilyName() or "Regular"
        if family.startswith("."):
            continue  # 시스템 내부용 페이스
        faces.append(FontFace(id=f"{path.stem}#{i}", family=family, style=style, path=str(path), index=i))
    return faces


@lru_cache(maxsize=1)
def list_fonts() -> tuple[FontFace, ...]:
    faces: list[FontFace] = []
    if config.FONTS_DIR.exists():
        for p in sorted(config.FONTS_DIR.iterdir()):
            if p.suffix.lower() in (".ttf", ".otf", ".ttc"):
                faces.extend(_faces_in(p))
    for p in SYSTEM_FONTS:
        if p.exists():
            faces.extend(_faces_in(p))
    return tuple(faces)


def default_font_id() -> str:
    faces = list_fonts()
    if not faces:
        raise RuntimeError("사용할 수 있는 폰트가 없습니다. assets/fonts에 TTF/OTF를 넣어 주세요.")
    for pref in ("ExtraBold", "Bold", "SemiBold"):
        for f in faces:
            if f.style.replace(" ", "") == pref:
                return f.id
    return faces[0].id


def _face(font_id: str) -> FontFace:
    faces = list_fonts()
    for f in faces:
        if f.id == font_id:
            return f
    return next(f for f in faces if f.id == default_font_id())


@lru_cache(maxsize=64)
def get_font(font_id: str, size: int) -> ImageFont.FreeTypeFont:
    f = _face(font_id or default_font_id())
    return ImageFont.truetype(f.path, size, index=f.index)


@lru_cache(maxsize=16)
def _cmap(font_id: str) -> frozenset[int]:
    f = _face(font_id or default_font_id())
    tt = TTFont(f.path, fontNumber=f.index, lazy=True)
    return frozenset(tt.getBestCmap() or {})


def strip_unsupported(text: str, font_id: str) -> tuple[str, list[str]]:
    """폰트에 없는 글자(이모지 등)를 지운다. (정리된 글, 지운 글자 목록)."""
    cmap = _cmap(font_id or default_font_id())
    kept, removed = [], []
    for ch in text:
        if ch in "\n\t " or ord(ch) in cmap:
            kept.append(ch)
        elif ch in "‍️︎":
            continue  # 이모지 결합 문자
        else:
            removed.append(ch)
    out = re.sub(r"[ \t]+", " ", "".join(kept))
    out = "\n".join(line.strip() for line in out.split("\n"))
    return out.strip("\n"), removed


# ---------------------------------------------------------------- 줄바꿈


def _greedy_wrap(text: str, font: ImageFont.FreeTypeFont, max_width: float) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        tokens = re.findall(r"\S+\s*", para)
        line = ""
        for tok in tokens:
            cand = line + tok
            if font.getlength(cand.rstrip()) <= max_width:
                line = cand
                continue
            if line.strip():
                lines.append(line.rstrip())
                line = ""
            # 토큰 하나가 너무 길면 글자 단위로 자른다
            for ch in tok:
                if font.getlength((line + ch).rstrip()) > max_width and line.strip():
                    lines.append(line.rstrip())
                    line = ""
                line += ch
        lines.append(line.rstrip())
    while lines and not lines[-1]:
        lines.pop()
    return lines


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: float, balance: bool = False) -> list[str]:
    lines = _greedy_wrap(text, font, max_width)
    if not balance or len(lines) < 2 or "\n" in text:
        return lines
    # 줄 수는 그대로 두고 폭을 줄여 가며 줄 길이를 고르게 맞춘다
    n = len(lines)
    lo, hi = max_width / n * 0.8, max_width
    best = lines
    for _ in range(12):
        mid = (lo + hi) / 2
        trial = _greedy_wrap(text, font, mid)
        if len(trial) <= n:
            best, hi = trial, mid
        else:
            lo = mid
    return best


# ---------------------------------------------------------------- 블록 그리기


def _rgba(color: str, alpha: float = 1.0) -> tuple[int, int, int, int]:
    r, g, b = ImageColor.getrgb(color)[:3]
    return r, g, b, int(round(255 * alpha))


@dataclass
class Block:
    image: Image.Image
    x: int
    y: int

    @property
    def w(self) -> int:
        return self.image.width

    @property
    def h(self) -> int:
        return self.image.height


def render_block(
    text: str,
    style: TextStyle,
    max_lines: int | None = None,
    balance: bool = False,
) -> Image.Image | None:
    text = text.strip()
    if not text:
        return None
    font_id = style.font or default_font_id()
    size = style.size
    font = get_font(font_id, size)
    lines = wrap_text(text, font, style.max_width, balance=balance)
    # 줄 수 제한을 넘으면 글자를 조금씩 줄인다 (원래 크기의 60%까지)
    while max_lines and len(lines) > max_lines and size > style.size * 0.6:
        size = int(size * 0.92)
        font = get_font(font_id, size)
        lines = wrap_text(text, font, style.max_width, balance=balance)
    if not lines:
        return None

    ascent, descent = font.getmetrics()
    line_h = size * style.line_spacing
    text_h = (len(lines) - 1) * line_h + ascent + descent
    widths = [font.getlength(line) for line in lines]
    text_w = max(widths) if widths else 0

    sw = style.stroke_width
    pad_x = sw + (int(size * 0.45) if style.box else 2)
    pad_y = sw + (int(size * 0.28) if style.box else 2)
    w = int(text_w + 2 * pad_x + 0.999)
    h = int(text_h + 2 * pad_y + 0.999)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    if style.box and style.box_opacity > 0:
        draw.rounded_rectangle(
            (0, 0, w - 1, h - 1),
            radius=int(size * 0.3),
            fill=_rgba(style.box_color, style.box_opacity),
        )

    fill = _rgba(style.color)
    stroke = _rgba(style.stroke_color)
    for i, (line, lw) in enumerate(zip(lines, widths)):
        if style.align == "left":
            x = pad_x
        elif style.align == "right":
            x = w - pad_x - lw
        else:
            x = (w - lw) / 2
        y = pad_y + i * line_h
        draw.text(
            (x, y),
            line,
            font=font,
            fill=fill,
            stroke_width=sw,
            stroke_fill=stroke,
            anchor="la",
        )
    return img


def place_block(img: Image.Image, y: int, anchor: str, style: TextStyle) -> Block:
    W = config.OUT_W
    if style.align == "left":
        x = (W - style.max_width) // 2
    elif style.align == "right":
        x = (W + style.max_width) // 2 - img.width
    else:
        x = (W - img.width) // 2
    if anchor == "center":
        top = y - img.height // 2
    elif anchor == "bottom":
        top = y - img.height
    else:
        top = y
    return Block(image=img, x=int(x), y=int(top))


def render_text_layer(layer: TextLayer) -> Block | None:
    if not layer.enabled:
        return None
    img = render_block(layer.text, layer.style)
    if img is None:
        return None
    return place_block(img, layer.y, layer.anchor, layer.style)


def render_overlay(spec: RenderSpec) -> Image.Image | None:
    """상단·하단 문구를 1080×1920 투명 이미지 한 장으로 합친다."""
    blocks = [b for b in (render_text_layer(spec.top), render_text_layer(spec.bottom)) if b]
    if not blocks:
        return None
    canvas = Image.new("RGBA", (config.OUT_W, config.OUT_H), (0, 0, 0, 0))
    for b in blocks:
        # 화면 밖으로 나간 부분은 잘라 내고 붙인다 (alpha_composite는 음수 좌표를 받지 않는다)
        crop = b.image.crop((max(0, -b.x), max(0, -b.y), b.w, b.h))
        canvas.alpha_composite(crop, (max(0, b.x), max(0, b.y)))
    return canvas


def render_caption(caption: Caption, track: CaptionTrack) -> Block | None:
    img = render_block(caption.text, track.style, max_lines=track.max_lines, balance=True)
    if img is None:
        return None
    return place_block(img, track.y, "center", track.style)


# ---------------------------------------------------------------- 레이어 묶음 (미리보기·렌더 공용)


@dataclass
class CaptionLayer:
    start: float
    end: float
    path: Path
    x: int
    y: int
    w: int
    h: int


@dataclass
class LayerSet:
    overlay: Path | None
    captions: list[CaptionLayer] = field(default_factory=list)
    removed_chars: list[str] = field(default_factory=list)


def _digest(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def sanitize_spec(spec: RenderSpec) -> tuple[RenderSpec, list[str]]:
    """폰트에 없는 글자를 지운 사양과, 지운 글자 목록."""
    spec = spec.model_copy(deep=True)
    removed: list[str] = []
    for layer in (spec.top, spec.bottom):
        layer.text, r = strip_unsupported(layer.text, layer.style.font)
        removed += r
    for c in spec.captions.items:
        c.text, r = strip_unsupported(c.text, spec.captions.style.font)
        removed += r
    return spec, sorted(set(removed))


def build_layers(spec: RenderSpec, out_dir: Path) -> LayerSet:
    """사양에서 PNG 레이어를 만든다. 같은 내용이면 해시 이름으로 재사용한다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    spec, removed = sanitize_spec(spec)

    overlay_path = None
    key = _digest({"top": spec.top.model_dump(), "bottom": spec.bottom.model_dump(), "v": 1})
    p = out_dir / f"overlay_{key}.png"
    if p.exists():
        overlay_path = p
    else:
        img = render_overlay(spec)
        if img is not None:
            img.save(p, optimize=False, compress_level=3)
            overlay_path = p

    caps: list[CaptionLayer] = []
    if spec.captions.enabled:
        style_key = {"style": spec.captions.style.model_dump(), "y": spec.captions.y,
                     "lines": spec.captions.max_lines, "v": 1}
        for c in spec.captions.items:
            if not c.text.strip() or c.end <= c.start:
                continue
            ck = _digest({**style_key, "text": c.text})
            cp = out_dir / f"cap_{ck}.png"
            meta_p = cp.with_suffix(".json")
            if cp.exists() and meta_p.exists():
                m = json.loads(meta_p.read_text())
            else:
                block = render_caption(c, spec.captions)
                if block is None:
                    continue
                block.image.save(cp, compress_level=3)
                m = {"x": block.x, "y": block.y, "w": block.w, "h": block.h}
                meta_p.write_text(json.dumps(m))
            caps.append(CaptionLayer(start=c.start, end=c.end, path=cp, **m))
    return LayerSet(overlay=overlay_path, captions=caps, removed_chars=removed)
