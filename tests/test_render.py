import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from reelser import render, textrender
from reelser.models import Caption, RenderSpec

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 필요")


@pytest.fixture(scope="module")
def source(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("src")
    out = d / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=12",
         "-f", "lavfi", "-i", "sine=f=440:d=12", "-c:v", "libx264", "-preset", "ultrafast",
         "-c:a", "aac", "-shortest", str(out)],
        check=True,
    )
    return out


def probe(path: Path):
    info = render.probe(path)
    return info


def make_spec(**layout) -> RenderSpec:
    spec = RenderSpec(start=2, end=8)
    spec.layout = spec.layout.model_copy(update=layout)
    spec.top.text = "이 한마디가 인생을 바꿨다"
    spec.bottom.text = "출처: 테스트 채널"
    spec.captions.items = [
        Caption(start=0, end=2, text="오늘은 쇼츠 만드는 법을 알려드릴게요"),
        Caption(start=2, end=4, text="첫 번째는 후킹 문구입니다"),
    ]
    return spec


@pytest.mark.parametrize(
    "layout",
    [
        {},
        {"aspect": 1.0, "pan_x": -0.5},
        {"aspect": 9 / 16},
        {"aspect": 9 / 16, "zoom": 1.5, "pan_x": 1, "pan_y": -1},
        {"aspect": 0.8, "size": 0.8, "background": "black"},
        {"aspect": 0.75, "size": 0.65, "background": "color", "bg_color": "#ff3366", "offset_y": -1},
        {"aspect": 4 / 3, "size": 0.9, "zoom": 2.2, "offset_y": 0.4, "blur": 0},
    ],
)
def test_render_outputs_vertical_clip(source, tmp_path, layout):
    spec = make_spec(**layout)
    layers = textrender.build_layers(spec, tmp_path / "layers")
    out = render.render(source, spec, layers, tmp_path / "out.mp4")
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920)
    assert info.duration == pytest.approx(6.0, abs=0.1)
    assert info.has_audio


def test_render_many_captions_uses_concat_stream(source, tmp_path, monkeypatch):
    monkeypatch.setattr(render, "MAX_CAPTION_INPUTS", 3)
    spec = make_spec()
    spec.top.text = ""
    spec.bottom.text = ""
    spec.captions.items = [
        Caption(start=i * 0.5, end=i * 0.5 + 0.45, text=f"자막 {i}") for i in range(12)
    ]
    layers = textrender.build_layers(spec, tmp_path / "layers")
    assert len(layers.captions) == 12
    out = render.render(source, spec, layers, tmp_path / "out.mp4")
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920)
    assert info.duration == pytest.approx(6.0, abs=0.1)

    # 자막이 실제로 그려졌는지: 1.2초 프레임(자막 2)과 5.9초 프레임(자막 없음)의 자막 영역을 비교
    def frame(t):
        p = tmp_path / f"f{t}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(out),
                        "-frames:v", "1", str(p)], check=True)
        return Image.open(p).convert("L")

    c = layers.captions[2]
    box = (c.x, c.y, c.x + c.w, c.y + c.h)
    with_cap = frame(1.2).crop(box)
    without = frame(5.9).crop(box)
    assert with_cap.getextrema()[1] > 240  # 흰 글자
    assert with_cap.tobytes() != without.tobytes()


def test_output_fps_rules():
    assert render.output_fps(25) == 25
    assert render.output_fps(29.97) == 29.97
    assert render.output_fps(60) == 30
    assert render.output_fps(50) == 25


def test_reference_style_window_has_black_bars_and_centered_video(source, tmp_path):
    """4:5 창을 화면 폭 80%로 가운데에 두고 바깥은 검정 (레퍼런스 쇼츠 모양)."""
    spec = make_spec(aspect=0.8, size=0.8, background="black")
    spec.top.text = spec.bottom.text = ""
    spec.captions.enabled = False
    layers = textrender.build_layers(spec, tmp_path / "layers")
    out = render.render(source, spec, layers, tmp_path / "out.mp4")
    p = tmp_path / "f.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "1", "-i", str(out), "-frames:v", "1", str(p)], check=True)
    img = Image.open(p).convert("L")
    win_w, win_h = 864, 1080
    x0, y0 = (1080 - win_w) // 2, (1920 - win_h) // 2
    # 창 밖(위·아래·왼쪽)은 검정
    for xy in [(540, y0 - 40), (540, y0 + win_h + 40), (x0 - 40, 960)]:
        assert img.getpixel(xy) < 24, xy
    # 창 안은 영상
    inside = img.crop((x0 + 10, y0 + 10, x0 + win_w - 10, y0 + win_h - 10))
    assert inside.getextrema()[1] > 100
