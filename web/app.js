"use strict";

/* YouTubeReelser 웹 UI — 빌드 없는 단일 스크립트.
 * 미리보기 캔버스는 reelser/layout.py와 같은 배치 공식을 쓰고,
 * 글자는 서버가 그린 PNG(최종 렌더와 같은 파일)를 얹어서 결과와 똑같이 보이게 한다. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const W = 1080, H = 1920;
const STEP_LABELS = { metadata: "영상 정보", transcript: "자막·대본", analysis: "agy 분석", download: "원본 다운로드" };

let DEFAULTS = null;
let FONTS = { default: "", fonts: [] };
const app = { jobId: null, job: null, pollTimer: null, ed: null };

// ------------------------------------------------------------------ 공통

async function req(method, url, body) {
  const r = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const j = await r.json();
      if (typeof j.detail === "string") msg = j.detail;
      else if (Array.isArray(j.detail)) msg = j.detail.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("\n");
    } catch {}
    throw new Error(msg);
  }
  return r.json();
}
const api = {
  get: (u) => req("GET", u),
  post: (u, b) => req("POST", u, b || {}),
  del: (u) => req("DELETE", u),
};

function fmt(t, dec = 1) {
  if (!isFinite(t)) return "-";
  t = Math.max(0, t);
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60);
  const s = (t % 60).toFixed(dec).padStart(dec ? 3 + dec : 2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}
function parseTime(str) {
  const parts = String(str).trim().split(":").map(Number);
  if (parts.some((p) => !isFinite(p))) return NaN;
  return parts.reduce((acc, p) => acc * 60 + p, 0);
}
function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
function clone(o) { return JSON.parse(JSON.stringify(o)); }
function getPath(obj, path) { return path.split(".").reduce((o, k) => o?.[k], obj); }
function setPath(obj, path, val) {
  const ks = path.split("."); const last = ks.pop();
  ks.reduce((o, k) => o[k], obj)[last] = val;
}
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function clamp(v, a, b) { return Math.min(b, Math.max(a, v)); }

// 배치 공식은 web/layout.js(ReelLayout)에 있다. reelser/layout.py와 같은 값을 낸다.

/* 비율 슬라이더: 0~1000 → 2.4:1 ~ 9:16 (로그 눈금). 흔한 비율 근처에서는 달라붙는다 */
const ASPECT_MAX = 2.4, ASPECT_MIN = 9 / 16;
const NAMED_ASPECTS = [[21 / 9, "21:9"], [16 / 9, "16:9"], [4 / 3, "4:3"], [1, "1:1"], [4 / 5, "4:5"], [3 / 4, "3:4"], [2 / 3, "2:3"], [9 / 16, "9:16"]];
function sliderToAspect(v) {
  const a = Math.exp(Math.log(ASPECT_MAX) + (Math.log(ASPECT_MIN) - Math.log(ASPECT_MAX)) * v / 1000);
  for (const [n] of NAMED_ASPECTS) if (Math.abs(a / n - 1) < 0.025) return n;
  return +a.toFixed(4);
}
function aspectToSlider(a) {
  return clamp((Math.log(a) - Math.log(ASPECT_MAX)) / (Math.log(ASPECT_MIN) - Math.log(ASPECT_MAX)) * 1000, 0, 1000);
}
function aspectLabel(a) {
  for (const [n, name] of NAMED_ASPECTS) if (Math.abs(a / n - 1) < 0.01) return name;
  return a >= 1 ? `${a.toFixed(2)}:1` : `1:${(1 / a).toFixed(2)}`;
}
function sourceAspect() {
  const v = app.ed?.video;
  if (v?.videoWidth) return v.videoWidth / v.videoHeight;
  const m = app.ed?.job?.meta;
  return m?.width && m?.height ? m.width / m.height : 16 / 9;
}

// ------------------------------------------------------------------ 라우팅

function showView(name) {
  for (const v of ["home", "job", "edit"]) $(`#view-${v}`).hidden = v !== name;
  if (name !== "edit") teardownEditor();
  window.scrollTo(0, 0);
}
function stopPolling() { clearInterval(app.pollTimer); app.pollTimer = null; }

async function route() {
  stopPolling();
  const parts = (location.hash.slice(1) || "/").split("/").filter(Boolean);
  try {
    if (parts[0] === "job" && parts[1]) {
      if (parts[2] === "edit" && parts[3]) return await showEditor(parts[1], decodeURIComponent(parts[3]));
      return await showJob(parts[1]);
    }
    await showHome();
  } catch (e) {
    console.error(e);
    alert(e.message);
  }
}
window.addEventListener("hashchange", route);

// ------------------------------------------------------------------ 시작

async function boot() {
  [DEFAULTS, FONTS] = await Promise.all([api.get("/api/defaults"), api.get("/api/fonts")]);
  api.get("/api/health").then(renderHealth).catch(() => {});
  api.get("/api/models").then((r) => {
    for (const sel of [$("#opt-model")]) {
      for (const m of r.models || []) sel.insertAdjacentHTML("beforeend", `<option value="${esc(m.id)}">${esc(m.label)}</option>`);
    }
  }).catch(() => {});
  bindHome();
  bindJob();
  bindEditor();
  route();
}

function renderHealth(h) {
  const b = (ok, label, title) => `<span class="badge ${ok ? "ok" : "bad"}" title="${esc(title || "")}">${label}</span>`;
  $("#health").innerHTML = [
    (() => {
      const c = (h.checks || []).find((x) => x.key === "agy");
      const label = h.agy ? "agy ✓" : (c && c.detail ? "agy 로그인 필요" : "agy 없음");
      return b(!!h.agy, label, h.agy || (c ? c.hint : "agy CLI를 찾지 못했습니다"));
    })(),
    b(h.ffmpeg, "ffmpeg ✓"),
    `<span class="badge" title="인코더">${esc(h.encoder)}</span>`,
    `<span class="badge" title="자막 없는 영상용 음성 인식">${h.asr ? "음성 인식 ✓" : "음성 인식 꺼짐"}</span>`,
  ].join("");
  const missing = (h.checks || []).filter((c) => c.required && !c.ok);
  const box = $("#setup-notice");
  box.hidden = !missing.length;
  box.innerHTML = missing.length
    ? `<b>먼저 설치할 도구가 있습니다</b><ul>${missing.map((c) => `<li><b>${esc(c.label)}</b> — ${esc(c.hint)}</li>`).join("")}</ul>
       <p class="muted">설치한 뒤 YouTubeReelser를 껐다가 다시 켜세요.</p>`
    : "";
}

// ------------------------------------------------------------------ 홈

function bindHome() {
  $("#new-job").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#new-job-error");
    err.hidden = true;
    const body = {
      url: $("#url").value.trim(),
      options: {
        clip_count: +$("#opt-count").value, min_sec: +$("#opt-min").value, max_sec: +$("#opt-max").value,
        copy_language: $("#opt-lang").value, model: $("#opt-model").value || null,
        instructions: $("#opt-instr").value,
      },
    };
    try {
      const job = await api.post("/api/jobs", body);
      location.hash = `#/job/${job.id}`;
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    }
  });
}

async function showHome() {
  showView("home");
  const list = $("#job-list");
  const jobs = await api.get("/api/jobs");
  if (!jobs.length) {
    list.innerHTML = `<div class="empty">아직 작업이 없습니다. 위에 유튜브 주소를 넣어 보세요.</div>`;
    return;
  }
  list.innerHTML = jobs.map((j) => {
    const st = j.steps;
    const status = Object.values(st).includes("error") ? "오류 있음"
      : Object.values(st).some((s) => s === "running" || s === "pending") ? "진행 중"
      : `후보 ${j.candidates}개`;
    return `<div class="card job-item" data-id="${esc(j.id)}">
      <img src="${esc(j.thumbnail || "")}" alt="" loading="lazy">
      <div><div class="t">${esc(j.title)}</div><div class="s">${j.duration ? fmt(j.duration, 0) + " · " : ""}${status}</div></div>
      <button class="del" data-del="${esc(j.id)}" title="작업과 받은 파일 삭제">삭제</button>
    </div>`;
  }).join("");
  $$(".job-item", list).forEach((el) => el.addEventListener("click", async (e) => {
    const del = e.target.closest("[data-del]");
    if (del) {
      e.stopPropagation();
      if (!confirm("이 작업과 받은 영상·만든 영상을 모두 지웁니다. 되돌릴 수 없습니다. 지울까요?")) return;
      await api.del(`/api/jobs/${del.dataset.del}`);
      return showHome();
    }
    location.hash = `#/job/${el.dataset.id}`;
  }));
}

// ------------------------------------------------------------------ 작업 화면

function bindJob() {
  $("#btn-retry").addEventListener("click", async () => {
    await api.post(`/api/jobs/${app.jobId}/retry`);
    refreshJob();
  });
  $("#btn-custom").addEventListener("click", () => { location.hash = `#/job/${app.jobId}/edit/custom`; });
  $("#btn-reanalyze").addEventListener("click", async () => {
    const opts = {
      ...app.job.options,
      clip_count: +$("#re-count").value, min_sec: +$("#re-min").value, max_sec: +$("#re-max").value,
      copy_language: $("#re-lang").value, instructions: $("#re-instr").value,
    };
    try {
      await api.post(`/api/jobs/${app.jobId}/analyze`, opts);
      $(".reanalyze").open = false;
      refreshJob();
    } catch (e) { alert(e.message); }
  });
}

async function showJob(id) {
  showView("job");
  app.jobId = id;
  app.job = null;
  await refreshJob(true);
  app.pollTimer = setInterval(() => { if (needsPoll(app.job)) refreshJob(); }, 1500);
}

function needsPoll(job) {
  if (!job) return true;
  const busy = Object.values(job.steps).some((s) => s.status === "running" || s.status === "pending");
  const rendering = (job.renders || []).some((r) => r.status === "queued" || r.status === "running");
  return busy || rendering;
}

async function refreshJob(first = false) {
  const job = await api.get(`/api/jobs/${app.jobId}`);
  const prev = app.job;
  app.job = job;
  renderJobHead(job);
  const candKey = (j) => JSON.stringify([j?.candidates, j?.steps.analysis.status]);
  if (first || candKey(prev) !== candKey(job)) renderCandidates(job);
  renderRenders(job);
  if (first) {
    const o = job.options;
    $("#re-count").value = o.clip_count; $("#re-min").value = o.min_sec; $("#re-max").value = o.max_sec;
    $("#re-lang").value = o.copy_language || ""; $("#re-instr").value = o.instructions || "";
  }
}

function renderJobHead(job) {
  const m = job.meta;
  $("#job-title").textContent = m ? m.title : job.url;
  $("#job-thumb").src = m?.thumbnail || "";
  const src = { manual: "수동 자막", auto: "자동 자막", asr: "음성 인식" }[job.transcript_source] || "";
  $("#job-sub").textContent = m ? [m.channel, fmt(m.duration, 0), m.width && `${m.width}×${m.height}`, src].filter(Boolean).join(" · ") : "";
  $("#steps").innerHTML = Object.entries(STEP_LABELS).map(([k, label]) => {
    const s = job.steps[k];
    const pct = s.status === "done" ? 100 : Math.round((s.progress || 0) * 100);
    return `<div class="step" title="${esc(s.message)}">
      <div class="n"><span class="dot ${s.status}"></span>${label}</div>
      <div class="m">${esc(s.message || { pending: "대기", running: "진행 중", done: "완료", error: "오류", skipped: "건너뜀" }[s.status])}</div>
      <div class="bar"><i style="width:${s.status === "running" && k !== "download" ? 100 : pct}%"></i></div>
    </div>`;
  }).join("");
  const errors = Object.entries(job.steps).filter(([, s]) => s.status === "error");
  $("#btn-retry").hidden = !errors.length;
  $("#job-error").hidden = !errors.length;
  $("#job-error").textContent = errors.map(([k, s]) => `[${STEP_LABELS[k]}] ${s.message}`).join("\n\n");
}

function renderCandidates(job) {
  const el = $("#cands");
  const a = job.steps.analysis;
  if (!job.candidates.length) {
    el.innerHTML = `<div class="empty">${a.status === "running" ? "agy가 대본을 읽고 있습니다. 보통 1~3분 걸립니다." : a.status === "error" ? "분석에 실패했습니다. 위 오류를 확인하세요." : "분석을 기다리는 중입니다."}</div>`;
    return;
  }
  const vid = job.id;
  el.innerHTML = job.candidates.map((c) => `
    <div class="card cand">
      <div class="top"><span class="score">${c.score.toFixed(1)}</span>
        <span class="time mono">${fmt(c.start, 0)} – ${fmt(c.end, 0)} · ${Math.round(c.end - c.start)}초</span></div>
      <div class="title">${esc(c.title)}</div>
      ${c.hook_text ? `<div class="hook">${esc(c.hook_text)}</div>` : ""}
      <div class="why">${esc(c.reason)}</div>
      <div class="btn-row">
        <button class="primary go" data-edit="${esc(c.id)}">편집하기</button>
        <a class="yt" href="https://www.youtube.com/watch?v=${esc(vid)}&t=${Math.floor(c.start)}s" target="_blank" rel="noopener">YouTube에서 보기 ↗</a>
      </div>
    </div>`).join("");
  $$("[data-edit]", el).forEach((b) => b.addEventListener("click", () => {
    location.hash = `#/job/${vid}/edit/${b.dataset.edit}`;
  }));
}

function renderItem(r) {
  if (r.status === "done") {
    return `<div class="card render-item">
      <video src="/api/renders/${esc(r.id)}/file" controls preload="metadata"></video>
      <div class="name">${esc(r.filename)}</div>
      <a href="/api/renders/${esc(r.id)}/file?download=1"><button>다운로드</button></a>
    </div>`;
  }
  const pct = Math.round(r.progress * 100);
  return `<div class="card render-item">
    <div class="name">${esc(r.filename)}</div>
    ${r.status === "error" ? `<div class="error small">${esc(r.message)}</div>`
      : `<div class="bar"><i style="width:${pct}%"></i></div><div class="small muted">${r.status === "queued" ? "대기 중" : `${pct}% ${esc(r.message)}`}</div>`}
  </div>`;
}

function renderRenders(job) {
  const rs = job.renders || [];
  $("#renders-wrap").hidden = !rs.length;
  const key = JSON.stringify(rs.map((r) => [r.id, r.status, Math.round(r.progress * 50)]));
  if ($("#renders").dataset.key === key) return;
  $("#renders").dataset.key = key;
  $("#renders").innerHTML = rs.map(renderItem).join("");
}

// ------------------------------------------------------------------ 편집기

function bindEditor() {
  // 탭
  $$(".tabs button").forEach((b) => b.addEventListener("click", () => {
    $$(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
    $$(".tab").forEach((t) => { t.hidden = t.dataset.tab !== b.dataset.tab; });
  }));

  // 문구·자막 스타일 컨트롤을 템플릿으로 만든다
  for (const fs of $$("fieldset.text-layer")) {
    $(".style-grid", fs).append($("#tpl-style").content.cloneNode(true));
    if (fs.dataset.layer === "captions") {
      // 자막 세로 위치는 블록 중심
      $('[data-k="y"]', fs).closest("label").firstChild.textContent = "세로 위치(중심) ";
    }
  }
  $$('select[data-k="style.font"]').forEach((sel) => {
    sel.innerHTML = FONTS.fonts.map((f) => `<option value="${esc(f.id)}">${esc(f.label)}</option>`).join("");
  });
  $$("fieldset.text-layer [data-k]").forEach((input) => {
    const ev = input.tagName === "SELECT" || input.type === "checkbox" || input.type === "color" ? "change" : "input";
    input.addEventListener(ev, () => {
      const ed = app.ed; if (!ed) return;
      const layer = ed.spec[input.closest("fieldset").dataset.layer];
      const k = input.dataset.k;
      let v = input.type === "checkbox" ? input.checked : input.value;
      if (input.type === "number") {
        v = parseFloat(v);
        if (!isFinite(v)) return;
        v = clamp(v, input.min !== "" ? +input.min : -Infinity, input.max !== "" ? +input.max : Infinity);
        if (input.step === "" || Number.isInteger(+input.step || 1)) v = Math.round(v);
      }
      setPath(layer, k, v);
      changed({ layers: true });
    });
  });

  // 화면 배치
  const pct = (v) => `${Math.round(v * 100)}%`;
  const L = [["l-size", "size", "o-size", pct], ["l-offy", "offset_y", "o-offy", offsetLabel],
    ["l-zoom", "zoom", "o-zoom", pct],
    ["l-panx", "pan_x", "o-panx", (v) => v.toFixed(2)], ["l-pany", "pan_y", "o-pany", (v) => v.toFixed(2)],
    ["l-blur", "blur", "o-blur", (v) => `${v}`], ["l-dim", "bg_dim", "o-dim", pct]];
  for (const [id, key, out, f] of L) {
    $(`#${id}`).addEventListener("input", (e) => {
      if (!app.ed) return;
      let v = parseFloat(e.target.value);
      if (key === "offset_y" && Math.abs(v) < 0.04) v = 0; // 가운데에 달라붙기
      app.ed.spec.layout[key] = v;
      $(`#${out}`).textContent = f(v);
      changed({});
    });
  }
  $("#l-aspect").addEventListener("input", (e) => {
    if (!app.ed) return;
    app.ed.spec.layout.aspect = sliderToAspect(+e.target.value);
    syncLayoutControls(); changed({});
  });
  $$("[data-aspect]").forEach((b) => b.addEventListener("click", () => {
    const lay = app.ed.spec.layout;
    lay.aspect = +b.dataset.aspect;
    if (Math.abs(lay.aspect - 9 / 16) < 1e-3) lay.size = 1; // 9:16 꽉은 화면 전체
    syncLayoutControls(); changed({});
  }));
  $("#l-bg").addEventListener("change", (e) => { app.ed.spec.layout.background = e.target.value; changed({}); });
  $("#l-bgcolor").addEventListener("input", (e) => { app.ed.spec.layout.bg_color = e.target.value; changed({}); });
  $("#btn-layout-box").addEventListener("click", () => {
    Object.assign(app.ed.spec.layout, { aspect: 0.8, size: 0.8, zoom: 1, pan_x: 0, pan_y: 0, offset_y: 0, background: "black" });
    syncLayoutControls(); changed({});
  });
  $("#btn-layout-reset").addEventListener("click", () => {
    app.ed.spec.layout = clone(DEFAULTS.spec.layout); syncLayoutControls(); changed({});
  });

  // 구간
  const setRange = (s, e) => {
    const ed = app.ed; const dur = ed.job.meta?.duration || ed.video.duration || 1e9;
    s = clamp(s, 0, dur); e = clamp(e, 0, dur);
    if (e - s < 1) return syncControls();
    ed.spec.start = +s.toFixed(3); ed.spec.end = +e.toFixed(3);
    syncControls(); changed({ range: true });
  };
  $("#in-start").addEventListener("change", (e) => setRange(parseTime(e.target.value), app.ed.spec.end));
  $("#in-end").addEventListener("change", (e) => setRange(app.ed.spec.start, parseTime(e.target.value)));
  $("#btn-set-start").addEventListener("click", () => setRange(app.ed.video.currentTime, Math.max(app.ed.spec.end, app.ed.video.currentTime + 1)));
  $("#btn-set-end").addEventListener("click", () => setRange(app.ed.spec.start, app.ed.video.currentTime));
  $$("[data-nudge]").forEach((b) => b.addEventListener("click", () => {
    const [which, d] = b.dataset.nudge.split(":"); const sp = app.ed.spec;
    if (which === "start") { setRange(sp.start + +d, sp.end); seek(sp.start); }
    else { setRange(sp.start, sp.end + +d); seek(Math.max(sp.start, sp.end - 2)); }
  }));
  app.setRange = setRange;

  // 재생
  $("#btn-play").addEventListener("click", togglePlay);
  $("#stage").addEventListener("click", togglePlay);
  $("#btn-mute").addEventListener("click", () => {
    const v = app.ed.video; v.muted = !v.muted; $("#btn-mute").textContent = v.muted ? "🔇" : "🔊";
  });
  $("#clip-scrub").addEventListener("input", (e) => {
    const sp = app.ed.spec; seek(sp.start + (sp.end - sp.start) * e.target.value / 1000);
  });
  $("#full-scrub").addEventListener("input", (e) => {
    const d = app.ed.video.duration || app.ed.job.meta?.duration || 0; seek(d * e.target.value / 1000, true);
  });

  // 자막
  $("#btn-caps-regen").addEventListener("click", () => regenCaptions(true));
  $("#c-maxchars").addEventListener("change", () => regenCaptions(!app.ed.captionsEdited || confirm("고친 자막이 사라집니다. 다시 만들까요?")));
  $("#c-maxlines").addEventListener("change", (e) => {
    app.ed.spec.captions.max_lines = clamp(+e.target.value, 1, 4); changed({ layers: true });
  });

  // 업로드 문구
  $("#p-caption").addEventListener("input", (e) => { app.ed.post.caption = e.target.value; saveLocal(); });
  $("#p-tags").addEventListener("input", (e) => { app.ed.post.tags = e.target.value; saveLocal(); });
  $("#btn-copy-post").addEventListener("click", async () => {
    await navigator.clipboard.writeText(`${app.ed.post.caption}\n\n${app.ed.post.tags}`.trim());
    $("#btn-copy-post").textContent = "복사했습니다";
    setTimeout(() => { $("#btn-copy-post").textContent = "설명 + 해시태그 복사"; }, 1500);
  });

  $("#btn-render").addEventListener("click", startRender);
  $("#back-to-job").addEventListener("click", () => { location.hash = `#/job/${app.ed?.jobId || app.jobId}`; });

  document.addEventListener("keydown", (e) => {
    if (!app.ed || $("#view-edit").hidden) return;
    if (e.target.closest("input, textarea, select")) return;
    if (e.code === "Space") { e.preventDefault(); togglePlay(); }
    else if (e.key === "i" || e.key === "I") $("#btn-set-start").click();
    else if (e.key === "o" || e.key === "O") $("#btn-set-end").click();
  });
}

function storageKey(jobId, cand) {
  return cand ? `reelser:v2:${jobId}:${cand.id}:${cand.start}` : `reelser:v2:${jobId}:custom`;
}

async function showEditor(jobId, cid) {
  showView("edit");
  app.jobId = jobId;
  const job = await api.get(`/api/jobs/${jobId}`);
  const cand = cid === "custom" ? null : job.candidates.find((c) => c.id === cid);
  if (cid !== "custom" && !cand) { location.hash = `#/job/${jobId}`; return; }

  const key = storageKey(jobId, cand);
  const saved = JSON.parse(localStorage.getItem(key) || "null");
  let spec, post, captionsEdited = false;
  if (saved) {
    ({ spec, post, captionsEdited } = saved);
    spec = mergeDefaults(clone(DEFAULTS.spec), spec);
  } else {
    spec = clone(DEFAULTS.spec);
    const fid = FONTS.default;
    for (const l of [spec.top, spec.bottom, spec.captions]) l.style.font = fid;
    if (cand) {
      Object.assign(spec, { start: cand.start, end: cand.end, candidate_id: cand.id, title: cand.title });
      spec.top.text = cand.hook_text || "";
      spec.bottom.text = cand.bottom_text || "";
    } else {
      spec.start = 0; spec.end = Math.min(30, job.meta?.duration || 30); spec.title = "custom";
    }
    post = { caption: cand?.post_caption || "", tags: (cand?.hashtags || []).join(" ") };
  }

  const canvas = $("#stage");
  app.ed = {
    jobId, cid, key, job, cand, spec, post, captionsEdited,
    video: $("#video"), canvas, ctx: canvas.getContext("2d"),
    bg: Object.assign(document.createElement("canvas"), { width: 270, height: 480 }),
    layers: { overlay: null, caps: [] }, layersSeq: 0, raf: 0, renderPoll: null, waitPoll: null,
    imgCache: new Map(), transcript: [],
  };
  $("#edit-title").textContent = cand ? cand.title : "직접 구간 만들기";
  $("#cand-reason").textContent = cand?.reason || "";
  $("#cand-reason").hidden = !cand?.reason;
  $("#render-status").innerHTML = "";
  syncControls();
  attachVideo();
  if (!saved) await regenCaptions(true);
  else { renderCapsList(); scheduleLayers(); }
  loadTranscript();
  app.ed.raf = requestAnimationFrame(draw);
}

function mergeDefaults(base, over) {
  for (const [k, v] of Object.entries(over || {})) {
    if (v && typeof v === "object" && !Array.isArray(v) && base[k] && typeof base[k] === "object") mergeDefaults(base[k], v);
    else base[k] = v;
  }
  return base;
}

function teardownEditor() {
  const ed = app.ed;
  if (!ed) return;
  cancelAnimationFrame(ed.raf);
  clearInterval(ed.renderPoll); clearInterval(ed.waitPoll);
  ed.video.pause();
  ed.video.removeAttribute("src");
  ed.video.load();
  app.ed = null;
}

function attachVideo() {
  const ed = app.ed;
  const wait = $("#stage-wait");
  const load = () => {
    ed.video.src = `/api/jobs/${ed.jobId}/source`;
    ed.video.addEventListener("loadedmetadata", () => {
      wait.hidden = true;
      syncLayoutControls(); // "원본 (16:9)" 표시를 실제 영상 비율로
      seek(ed.spec.start);
    }, { once: true });
  };
  if (ed.job.has_source) { load(); return; }
  wait.hidden = false;
  const tick = async () => {
    const job = await api.get(`/api/jobs/${ed.jobId}`);
    const d = job.steps.download;
    wait.textContent = d.status === "error" ? `원본 다운로드 실패: ${d.message}` : `원본 영상을 받는 중… ${Math.round(d.progress * 100)}% ${d.message || ""}`;
    if (job.has_source && app.ed === ed) { clearInterval(ed.waitPoll); ed.job = job; load(); }
  };
  tick();
  ed.waitPoll = setInterval(tick, 1500);
}

function syncControls() {
  const ed = app.ed; if (!ed) return;
  const sp = ed.spec;
  $("#in-start").value = fmt(sp.start, 2);
  $("#in-end").value = fmt(sp.end, 2);
  $("#clip-len").textContent = `${(sp.end - sp.start).toFixed(1)}초`;
  $("#t-len").textContent = fmt(sp.end - sp.start, 0);
  syncLayoutControls();
  for (const fs of $$("fieldset.text-layer")) {
    const layer = sp[fs.dataset.layer];
    $$("[data-k]", fs).forEach((input) => {
      const v = getPath(layer, input.dataset.k);
      if (input.type === "checkbox") input.checked = !!v; else input.value = v ?? "";
    });
  }
  $("#c-maxlines").value = sp.captions.max_lines;
  $("#p-caption").value = ed.post.caption; $("#p-tags").value = ed.post.tags;
  $("#caps-stale").hidden = !(ed.captionsEdited && ed.capsRange && (ed.capsRange[0] !== sp.start || ed.capsRange[1] !== sp.end));
}

function offsetLabel(v) { return Math.abs(v) < 0.005 ? "가운데" : (v < 0 ? "위로 " : "아래로 ") + Math.round(Math.abs(v) * 100) + "%"; }

function syncLayoutControls() {
  const ed = app.ed; if (!ed) return;
  const lay = ed.spec.layout;
  const pct = (v) => `${Math.round(v * 100)}%`;
  const a = lay.aspect > 0 ? lay.aspect : sourceAspect();
  $("#l-aspect").value = aspectToSlider(a);
  $("#o-aspect").textContent = lay.aspect > 0 ? aspectLabel(a) : `원본 (${aspectLabel(a)})`;
  $$("[data-aspect]").forEach((b) => {
    const v = +b.dataset.aspect;
    b.classList.toggle("active", v === 0 ? !(lay.aspect > 0) : Math.abs(lay.aspect - v) < 1e-3);
  });
  $("#l-size").value = lay.size; $("#o-size").textContent = pct(lay.size);
  $("#l-offy").value = lay.offset_y; $("#o-offy").textContent = offsetLabel(lay.offset_y);
  $("#l-zoom").value = lay.zoom; $("#o-zoom").textContent = pct(lay.zoom);
  $("#l-panx").value = lay.pan_x; $("#o-panx").textContent = lay.pan_x.toFixed(2);
  $("#l-pany").value = lay.pan_y; $("#o-pany").textContent = lay.pan_y.toFixed(2);
  $("#l-blur").value = lay.blur; $("#o-blur").textContent = lay.blur;
  $("#l-dim").value = lay.bg_dim; $("#o-dim").textContent = pct(lay.bg_dim);
  $("#l-bg").value = lay.background; $("#l-bgcolor").value = lay.bg_color;
}

const saveLocal = debounce(() => {
  const ed = app.ed; if (!ed) return;
  localStorage.setItem(ed.key, JSON.stringify({ spec: ed.spec, post: ed.post, captionsEdited: ed.captionsEdited }));
}, 400);

const autoRegen = debounce(() => regenCaptions(false), 500);

function changed({ layers = false, range = false }) {
  saveLocal();
  if (layers) scheduleLayers();
  if (range) {
    highlightTranscript();
    if (!app.ed.captionsEdited) autoRegen();
    else $("#caps-stale").hidden = false;
  }
}

// ---- 레이어 (서버가 그린 PNG)

const scheduleLayers = debounce(async () => {
  const ed = app.ed; if (!ed) return;
  const seq = ++ed.layersSeq;
  try {
    const res = await api.post(`/api/jobs/${ed.jobId}/layers`, ed.spec);
    const [overlay, ...caps] = await Promise.all([
      res.overlay ? loadImg(res.overlay) : null,
      ...res.captions.map((c) => loadImg(c.url).then((img) => ({ ...c, img }))),
    ]);
    if (app.ed !== ed || seq !== ed.layersSeq) return;
    ed.layers = { overlay, caps };
    $("#removed-chars").textContent = res.removed_chars.length ? `빠진 글자: ${res.removed_chars.join(" ")}` : "";
  } catch (e) {
    console.warn(e);
    $("#removed-chars").textContent = `미리보기 글자 오류: ${e.message}`;
  }
}, 250);

function loadImg(url) {
  const ed = app.ed;
  if (ed.imgCache.has(url)) return ed.imgCache.get(url);
  const p = new Promise((res, rej) => {
    const img = new Image();
    img.onload = () => res(img);
    img.onerror = rej;
    img.src = url;
  });
  ed.imgCache.set(url, p);
  return p;
}

// ---- 자막

async function regenCaptions(force) {
  const ed = app.ed; if (!ed) return;
  if (!force && ed.captionsEdited) return;
  const sp = ed.spec;
  try {
    const caps = await api.get(`/api/jobs/${ed.jobId}/captions?start=${sp.start}&end=${sp.end}&max_chars=${+$("#c-maxchars").value || 14}&max_lines=${sp.captions.max_lines}`);
    if (app.ed !== ed) return;
    sp.captions.items = caps;
    ed.captionsEdited = false;
    ed.capsRange = [sp.start, sp.end];
    $("#caps-stale").hidden = true;
    renderCapsList();
    changed({ layers: true });
  } catch (e) {
    $("#caps-list").innerHTML = `<p class="error small">${esc(e.message)}</p>`;
  }
}

function renderCapsList() {
  const ed = app.ed;
  const list = $("#caps-list");
  const items = ed.spec.captions.items;
  if (!items.length) { list.innerHTML = `<p class="muted small">이 구간에는 자막으로 쓸 대사가 없습니다.</p>`; return; }
  list.innerHTML = items.map((c, i) => `
    <div class="cap-row" data-i="${i}">
      <span class="ts mono" title="여기로 이동">${fmt(c.start)} → ${fmt(c.end)}</span>
      <input type="text" value="${esc(c.text)}">
      <button title="이 자막 지우기">✕</button>
    </div>`).join("");
  $$(".cap-row", list).forEach((row) => {
    const i = +row.dataset.i;
    $(".ts", row).addEventListener("click", () => seek(ed.spec.start + items[i].start + 0.01));
    $("input", row).addEventListener("input", (e) => {
      items[i].text = e.target.value; ed.captionsEdited = true; changed({ layers: true });
    });
    $("button", row).addEventListener("click", () => {
      items.splice(i, 1); ed.captionsEdited = true; renderCapsList(); changed({ layers: true });
    });
  });
}

// ---- 대본

async function loadTranscript() {
  const ed = app.ed;
  const sp = ed.spec;
  try {
    const tr = await api.get(`/api/jobs/${ed.jobId}/transcript?start=${Math.max(0, sp.start - 60)}&end=${sp.end + 60}`);
    if (app.ed !== ed) return;
    ed.transcript = tr.segments;
    $("#range-transcript").innerHTML = tr.segments.map((s, i) =>
      `<div data-i="${i}"><span class="ts mono">${fmt(s.start, 0)}</span><span>${esc(s.text)}</span></div>`).join("");
    $$("#range-transcript div").forEach((d) => d.addEventListener("click", () => seek(ed.transcript[+d.dataset.i].start, true)));
    highlightTranscript(true);
  } catch {
    $("#range-transcript").innerHTML = `<p class="muted small">대본을 불러오지 못했습니다.</p>`;
  }
}

function highlightTranscript(scroll = false) {
  const ed = app.ed; if (!ed) return;
  const sp = ed.spec;
  let first = null;
  $$("#range-transcript div").forEach((d) => {
    const s = ed.transcript[+d.dataset.i];
    const inside = s.end > sp.start && s.start < sp.end;
    d.classList.toggle("out", !inside);
    if (inside && !first) first = d;
  });
  if (scroll && first) {
    const box = $("#range-transcript");
    box.scrollTop = first.offsetTop - box.offsetTop - 8; // 페이지 전체는 스크롤하지 않는다
  }
}

// ---- 재생·그리기

function seek(t, free = false) {
  const ed = app.ed; if (!ed || !ed.video.src) return;
  ed.free = free; // 구간 밖 탐색 중이면 반복하지 않는다
  ed.video.currentTime = Math.max(0, t);
}

function togglePlay() {
  const ed = app.ed; if (!ed || !ed.video.src) return;
  const v = ed.video;
  if (v.paused) {
    if (!ed.free && (v.currentTime < ed.spec.start - 0.05 || v.currentTime >= ed.spec.end - 0.05)) v.currentTime = ed.spec.start;
    v.play();
  } else v.pause();
}

function draw() {
  const ed = app.ed; if (!ed) return;
  ed.raf = requestAnimationFrame(draw);
  const { ctx, canvas, video, spec } = ed;
  const k = canvas.width / W;
  const t = video.currentTime;

  // 구간 반복
  if (!video.paused && !ed.free && t >= spec.end) {
    if ($("#chk-loop").checked) video.currentTime = spec.start; else video.pause();
  }
  if (ed.free && t >= spec.start && t < spec.end) ed.free = false;

  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  if (video.readyState >= 2 && video.videoWidth) {
    const lay = spec.layout;
    const p = ReelLayout.computePlacement(video.videoWidth, video.videoHeight, lay);
    if (!p.covers) drawBackground(ed, lay);
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(video, p.src.x, p.src.y, p.src.w, p.src.h, p.dst.x * k, p.dst.y * k, p.dst.w * k, p.dst.h * k);
  }
  if (ed.layers.overlay) ctx.drawImage(ed.layers.overlay, 0, 0, canvas.width, canvas.height);
  if (spec.captions.enabled) {
    const rel = t - spec.start;
    const c = ed.layers.caps.find((c) => rel >= c.start && rel < c.end);
    if (c) ctx.drawImage(c.img, c.x * k, c.y * k, c.w * k, c.h * k);
  }
  if ($("#chk-guides").checked) drawGuides(ctx, k);

  // 컨트롤
  $("#btn-play").textContent = video.paused ? "▶" : "❚❚";
  $("#t-now").textContent = fmt(Math.max(0, t - spec.start));
  if (document.activeElement !== $("#clip-scrub")) {
    $("#clip-scrub").value = clamp((t - spec.start) / (spec.end - spec.start), 0, 1) * 1000;
  }
  const dur = video.duration || ed.job.meta?.duration || 0;
  if (dur && document.activeElement !== $("#full-scrub")) $("#full-scrub").value = (t / dur) * 1000;
  $("#t-abs").textContent = `${fmt(t)} / ${fmt(dur, 0)}`;
  const rel = t - spec.start;
  $$("#caps-list .cap-row").forEach((row) => {
    const c = spec.captions.items[+row.dataset.i];
    row.classList.toggle("cur", !!c && rel >= c.start && rel < c.end);
  });
}

function drawBackground(ed, lay) {
  const { ctx, canvas, video } = ed;
  if (lay.background !== "blur") {
    ctx.fillStyle = lay.background === "black" ? "#000" : lay.bg_color;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    return;
  }
  // ffmpeg와 같은 방식: 270×480으로 가운데 크롭 → 블러 → 어둡게 → 확대
  const b = ed.bg, bctx = b.getContext("2d");
  const vw = video.videoWidth, vh = video.videoHeight;
  const s = Math.max(b.width / vw, b.height / vh);
  const sw = b.width / s, sh = b.height / s;
  const sigma = lay.blur / 4;
  const m = sigma * 2; // 가장자리가 어두워지지 않게 조금 크게 그린다
  bctx.filter = sigma > 0 ? `blur(${sigma}px)` : "none";
  bctx.drawImage(video, (vw - sw) / 2, (vh - sh) / 2, sw, sh, -m, -m, b.width + 2 * m, b.height + 2 * m);
  bctx.filter = "none";
  bctx.fillStyle = `rgba(0,0,0,${lay.bg_dim})`;
  bctx.fillRect(0, 0, b.width, b.height);
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(b, 0, 0, canvas.width, canvas.height);
}

function drawGuides(ctx, k) {
  // 쇼츠·릴스 UI가 덮는 대략의 영역
  ctx.save();
  ctx.fillStyle = "rgba(255, 59, 92, 0.14)";
  ctx.strokeStyle = "rgba(255, 59, 92, 0.6)";
  ctx.setLineDash([6, 6]);
  const zones = [[0, 0, W, 150], [0, 1500, W, 420], [930, 820, 150, 680]];
  for (const [x, y, w, h] of zones) {
    ctx.fillRect(x * k, y * k, w * k, h * k);
    ctx.strokeRect(x * k + 0.5, y * k + 0.5, w * k - 1, h * k - 1);
  }
  ctx.restore();
}

// ---- 렌더

async function startRender() {
  const ed = app.ed; if (!ed) return;
  const box = $("#render-status");
  const btn = $("#btn-render");
  btn.disabled = true;
  try {
    const st = await api.post(`/api/jobs/${ed.jobId}/renders`, ed.spec);
    box.innerHTML = `<div class="bar"><i style="width:0%"></i></div><div class="muted">대기 중</div>`;
    clearInterval(ed.renderPoll);
    ed.renderPoll = setInterval(async () => {
      const r = await api.get(`/api/renders/${st.id}`);
      if (app.ed !== ed) return;
      if (r.status === "done") {
        clearInterval(ed.renderPoll);
        btn.disabled = false;
        box.innerHTML = `<div>완료: ${esc(r.filename)}</div>
          <video src="/api/renders/${esc(r.id)}/file" controls></video>
          <div class="btn-row" style="margin-top:8px"><a href="/api/renders/${esc(r.id)}/file?download=1"><button class="primary">다운로드</button></a></div>`;
      } else if (r.status === "error") {
        clearInterval(ed.renderPoll);
        btn.disabled = false;
        box.innerHTML = `<div class="error">${esc(r.message)}</div>`;
      } else {
        const pct = Math.round(r.progress * 100);
        box.innerHTML = `<div class="bar"><i style="width:${pct}%"></i></div><div class="muted">${r.status === "queued" ? "대기 중" : `${pct}% 인코딩 중`}</div>`;
      }
    }, 800);
  } catch (e) {
    btn.disabled = false;
    box.innerHTML = `<div class="error">${esc(e.message)}</div>`;
  }
}

boot().catch((e) => { console.error(e); alert(`시작 실패: ${e.message}`); });
