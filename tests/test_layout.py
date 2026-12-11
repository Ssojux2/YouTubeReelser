import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from reelser.layout import compute_placement, ffmpeg_rects, window_rect

W, H = 1080, 1920
WEB_LAYOUT = Path(__file__).resolve().parent.parent / "web" / "layout.js"


def test_original_aspect_full_size_shows_whole_source_centered():
    p = compute_placement(1920, 1080)
    assert p.scale == pytest.approx(W / 1920)
    assert (p.src.x, p.src.y, p.src.w, p.src.h) == pytest.approx((0, 0, 1920, 1080))
    assert (p.dst.w, p.dst.h) == pytest.approx((W, 607.5))
    assert p.dst.y == pytest.approx((H - 607.5) / 2)
    assert not p.covers


def test_nine_sixteen_full_size_covers_frame_with_center_crop():
    p = compute_placement(1920, 1080, aspect=9 / 16)
    assert p.covers
    assert (p.dst.w, p.dst.h) == pytest.approx((W, H))
    assert p.src.h == pytest.approx(1080)
    assert p.src.w == pytest.approx(607.5)
    assert p.src.x == pytest.approx((1920 - 607.5) / 2)


def test_reference_style_four_five_window_is_centered():
    # 레퍼런스: 화면 폭의 약 80% 크기 4:5 창이 가운데에 놓이고 위아래는 배경
    p = compute_placement(1920, 1080, aspect=4 / 5, size=0.8)
    assert p.dst.w == pytest.approx(W * 0.8)
    assert p.dst.h == pytest.approx(W * 0.8 * 5 / 4)
    assert p.dst.x + p.dst.w / 2 == pytest.approx(W / 2)
    assert p.dst.y + p.dst.h / 2 == pytest.approx(H / 2)
    # 원본은 창을 꽉 채우게 세로 기준으로 맞춰진다
    assert p.src.h == pytest.approx(1080)
    assert p.src.w / p.src.h == pytest.approx(4 / 5)
    assert not p.covers


def test_square_window_fits_width():
    r = window_rect(1920, 1080, aspect=1.0)
    assert (r.w, r.h) == pytest.approx((W, W))


def test_tall_aspect_is_height_limited():
    r = window_rect(1920, 1080, aspect=0.5, size=1)
    assert (r.w, r.h) == pytest.approx((H * 0.5, H))


@pytest.mark.parametrize("pan,expected_x", [(-1, 0), (1, 1920 - 607.5)])
def test_pan_reaches_source_edges(pan, expected_x):
    p = compute_placement(1920, 1080, aspect=9 / 16, pan_x=pan)
    assert p.src.x == pytest.approx(expected_x)


def test_offset_y_moves_window_to_edges():
    top = compute_placement(1920, 1080, aspect=1, size=0.8, offset_y=-1)
    bottom = compute_placement(1920, 1080, aspect=1, size=0.8, offset_y=1)
    assert top.dst.y == pytest.approx(0)
    assert bottom.dst.y + bottom.dst.h == pytest.approx(H)
    assert top.dst.x == pytest.approx(bottom.dst.x) == pytest.approx((W - 864) / 2)


def test_zoom_shows_smaller_source_area_in_same_window():
    p1 = compute_placement(1920, 1080, aspect=4 / 5, size=0.8)
    p2 = compute_placement(1920, 1080, aspect=4 / 5, size=0.8, zoom=2)
    assert p2.dst == p1.dst
    assert p2.src.w == pytest.approx(p1.src.w / 2)
    assert p2.src.x + p2.src.w / 2 == pytest.approx(960)


def test_portrait_source_original_aspect_covers():
    p = compute_placement(1080, 1920)
    assert p.covers
    assert p.scale == pytest.approx(1)


def test_ffmpeg_rects_are_valid_integers():
    rnd = random.Random(1)
    for _ in range(300):
        args = dict(aspect=rnd.choice([0, 16 / 9, 1, 0.8, 0.75, 9 / 16, rnd.uniform(0.5, 2.4)]),
                    size=rnd.uniform(0.3, 1), zoom=rnd.uniform(1, 3), pan_x=rnd.uniform(-1, 1),
                    pan_y=rnd.uniform(-1, 1), offset_y=rnd.uniform(-1, 1))
        p = compute_placement(1920, 1080, **args)
        (cw, ch, cx, cy), (dw, dh, dx, dy) = ffmpeg_rects(p, 1920, 1080)
        assert 0 <= cx and cx + cw <= 1920
        assert 0 <= cy and cy + ch <= 1080
        assert dw % 2 == 0 and dh % 2 == 0
        assert 0 <= dx <= W and 0 <= dy <= H
        assert dx + dw <= W + 1 and dy + dh <= H + 1


@pytest.mark.skipif(shutil.which("node") is None, reason="node 필요")
def test_web_layout_js_matches_python():
    """미리보기(web/layout.js)와 렌더(reelser/layout.py)가 같은 배치를 내는지 확인한다."""
    rnd = random.Random(7)
    cases = []
    for _ in range(200):
        sw, sh = rnd.choice([(1920, 1080), (1280, 720), (320, 240), (1080, 1920), (2560, 1080)])
        lay = dict(aspect=rnd.choice([0, 1, 0.8, 9 / 16, rnd.uniform(0.5, 2.4)]), size=rnd.uniform(0.3, 1),
                   zoom=rnd.uniform(1, 3), pan_x=rnd.uniform(-1, 1), pan_y=rnd.uniform(-1, 1),
                   offset_y=rnd.uniform(-1, 1))
        cases.append({"sw": sw, "sh": sh, "lay": lay})
    script = (
        f"const L = require({json.dumps(str(WEB_LAYOUT))});"
        "const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "console.log(JSON.stringify(cases.map(c => L.computePlacement(c.sw, c.sh, c.lay))));"
    )
    out = subprocess.run(["node", "-e", script], input=json.dumps(cases), capture_output=True,
                         text=True, check=True).stdout
    js = json.loads(out)
    for c, j in zip(cases, js):
        p = compute_placement(c["sw"], c["sh"], **c["lay"])
        assert j["scale"] == pytest.approx(p.scale)
        for key in ("src", "dst"):
            r = getattr(p, key)
            assert (j[key]["x"], j[key]["y"], j[key]["w"], j[key]["h"]) == pytest.approx((r.x, r.y, r.w, r.h))
        assert j["covers"] == p.covers
