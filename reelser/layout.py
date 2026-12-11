"""9:16 배치 계산. web/layout.js의 computePlacement와 같은 공식을 쓴다.

화면 가운데에 비율 aspect의 '영상 창'을 놓는다. 창 크기는 화면에 들어가는 가장 큰 창에
size를 곱한 값이고, 가로는 늘 가운데 정렬, 세로는 offset_y(-1~1)로 옮긴다.
원본은 창을 꽉 채우도록(cover) 맞춘 뒤 zoom만큼 더 확대하고, pan으로 보이는 부분을 고른다.
창 밖은 배경(블러/검정/단색)이다.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import config


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class Placement:
    scale: float
    src: Rect  # 원본 영상에서 보이는 영역
    dst: Rect  # 출력 프레임에서 그 영역이 놓일 자리 (= 영상 창)
    covers: bool  # 영상 창이 출력 프레임 전체를 덮는가 (배경 불필요)


def window_rect(
    src_w: int,
    src_h: int,
    aspect: float = 0.0,
    size: float = 1.0,
    offset_y: float = 0.0,
    out_w: int = config.OUT_W,
    out_h: int = config.OUT_H,
) -> Rect:
    a = aspect if aspect > 0 else src_w / src_h
    if a >= out_w / out_h:
        bw, bh = out_w, out_w / a
    else:
        bw, bh = out_h * a, out_h
    bw, bh = bw * size, bh * size
    return Rect((out_w - bw) / 2, (out_h - bh) / 2 * (1 + offset_y), bw, bh)


def compute_placement(
    src_w: int,
    src_h: int,
    aspect: float = 0.0,
    size: float = 1.0,
    zoom: float = 1.0,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
    offset_y: float = 0.0,
    out_w: int = config.OUT_W,
    out_h: int = config.OUT_H,
) -> Placement:
    if src_w <= 0 or src_h <= 0:
        raise ValueError("원본 크기가 올바르지 않습니다")
    box = window_rect(src_w, src_h, aspect, size, offset_y, out_w, out_h)
    s = max(box.w / src_w, box.h / src_h) * max(1.0, zoom)
    over_x = src_w * s - box.w
    over_y = src_h * s - box.h
    # 원본의 왼쪽 위 모서리 위치. pan=-1이면 왼쪽(위) 끝, 1이면 오른쪽(아래) 끝이 보인다
    x0 = box.x - over_x / 2 * (1 + pan_x)
    y0 = box.y - over_y / 2 * (1 + pan_y)
    src = Rect((box.x - x0) / s, (box.y - y0) / s, box.w / s, box.h / s)
    covers = box.w >= out_w - 0.5 and box.h >= out_h - 0.5
    return Placement(scale=s, src=src, dst=box, covers=covers)


def placement_for(layout, src_w: int, src_h: int) -> Placement:
    """models.Layout에서 바로 계산한다."""
    return compute_placement(
        src_w, src_h, layout.aspect, layout.size, layout.zoom,
        layout.pan_x, layout.pan_y, layout.offset_y,
    )


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def ffmpeg_rects(p: Placement, src_w: int, src_h: int) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """ffmpeg crop/scale/overlay에 쓸 정수 사각형 (crop w,h,x,y), (scale w,h, overlay x,y)."""
    cw = min(src_w, max(2, int(round(p.src.w))))
    ch = min(src_h, max(2, int(round(p.src.h))))
    cx = min(src_w - cw, max(0, int(round(p.src.x))))
    cy = min(src_h - ch, max(0, int(round(p.src.y))))
    dw, dh = _even(p.dst.w), _even(p.dst.h)
    dx, dy = int(round(p.dst.x)), int(round(p.dst.y))
    return (cw, ch, cx, cy), (dw, dh, dx, dy)
