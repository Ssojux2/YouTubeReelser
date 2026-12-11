/* 9:16 배치 계산. reelser/layout.py의 compute_placement와 같은 공식이다.
 * tests/test_layout.py가 node로 이 파일을 불러 두 구현이 같은 값을 내는지 확인한다. */
(function (root) {
  "use strict";
  const OUT_W = 1080, OUT_H = 1920;

  function windowRect(sw, sh, aspect, size, offsetY, W = OUT_W, H = OUT_H) {
    const a = aspect > 0 ? aspect : sw / sh;
    let bw, bh;
    if (a >= W / H) { bw = W; bh = W / a; } else { bw = H * a; bh = H; }
    bw *= size; bh *= size;
    return { x: (W - bw) / 2, y: (H - bh) / 2 * (1 + offsetY), w: bw, h: bh };
  }

  function computePlacement(sw, sh, lay, W = OUT_W, H = OUT_H) {
    const box = windowRect(sw, sh, lay.aspect || 0, lay.size ?? 1, lay.offset_y || 0, W, H);
    const s = Math.max(box.w / sw, box.h / sh) * Math.max(1, lay.zoom ?? 1);
    const overX = sw * s - box.w, overY = sh * s - box.h;
    const x0 = box.x - overX / 2 * (1 + (lay.pan_x || 0));
    const y0 = box.y - overY / 2 * (1 + (lay.pan_y || 0));
    return {
      scale: s,
      src: { x: (box.x - x0) / s, y: (box.y - y0) / s, w: box.w / s, h: box.h / s },
      dst: box,
      covers: box.w >= W - 0.5 && box.h >= H - 0.5,
    };
  }

  const api = { windowRect, computePlacement, OUT_W, OUT_H };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.ReelLayout = api;
})(typeof window !== "undefined" ? window : globalThis);
