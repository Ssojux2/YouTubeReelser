from PIL import ImageFont

from reelser import textrender
from reelser.models import Caption, RenderSpec, TextStyle


def font():
    return textrender.get_font(textrender.default_font_id(), 64)


def test_fonts_found_and_default_is_bold():
    faces = textrender.list_fonts()
    assert faces
    default = next(f for f in faces if f.id == textrender.default_font_id())
    assert "Bold" in default.style


def test_wrap_respects_width_and_keeps_text():
    text = "이 한마디가 인생을 바꿨다 진짜로 한번 들어보세요 정말 중요한 이야기입니다"
    lines = textrender.wrap_text(text, font(), 600)
    assert len(lines) >= 2
    f = font()
    assert all(f.getlength(line) <= 600 for line in lines)
    assert " ".join(lines) == text


def test_wrap_breaks_long_token_by_chars():
    text = "가" * 40
    lines = textrender.wrap_text(text, font(), 500)
    assert len(lines) > 1
    assert "".join(lines) == text


def test_wrap_balance_keeps_line_count_and_evens_lengths():
    f = font()
    text = "오늘은 쇼츠 만드는 법을 알려드릴게요 첫 번째"
    greedy = textrender.wrap_text(text, f, 900)
    balanced = textrender.wrap_text(text, f, 900, balance=True)
    assert len(balanced) == len(greedy)
    if len(greedy) == 2:
        diff = lambda ls: abs(f.getlength(ls[0]) - f.getlength(ls[1]))
        assert diff(balanced) <= diff(greedy)


def test_explicit_newlines_kept():
    assert textrender.wrap_text("첫 줄\n둘째 줄", font(), 900) == ["첫 줄", "둘째 줄"]


def test_strip_unsupported_removes_emoji():
    out, removed = textrender.strip_unsupported("대박 🔥 진짜 ❤️", textrender.default_font_id())
    assert out == "대박 진짜"
    assert "🔥" in removed


def test_max_lines_shrinks_font():
    style = TextStyle(size=80, max_width=500)
    text = "아주 긴 자막 문장이 들어오면 줄 수 제한에 맞춰 글자 크기를 줄여야 합니다"
    unlimited = textrender.render_block(text, style)
    limited = textrender.render_block(text, style, max_lines=2)
    assert limited.height < unlimited.height


def test_build_layers_caches_and_positions(tmp_path):
    spec = RenderSpec(start=0, end=5)
    spec.top.text = "상단 문구"
    spec.captions.items = [Caption(start=0, end=1, text="자막 하나"), Caption(start=1, end=2, text="")]
    a = textrender.build_layers(spec, tmp_path)
    b = textrender.build_layers(spec, tmp_path)
    assert a.overlay and a.overlay == b.overlay
    assert len(a.captions) == 1
    c = a.captions[0]
    assert abs((c.y + c.h / 2) - spec.captions.y) <= 1
    assert abs((c.x + c.w / 2) - 540) <= 1


def test_no_text_means_no_overlay(tmp_path):
    spec = RenderSpec(start=0, end=5)
    spec.captions.enabled = False
    layers = textrender.build_layers(spec, tmp_path)
    assert layers.overlay is None and not layers.captions


def test_imagefont_type():
    assert isinstance(font(), ImageFont.FreeTypeFont)
