"""FastAPI 앱. 실행은 reelser/cli.py (`uv run reelser`)가 맡는다."""

from __future__ import annotations

import re
import subprocess
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, doctor, render, textrender
from .jobs import JobError, JobStore
from .models import AnalyzeOptions, RenderSpec

app = FastAPI(title="YouTubeReelser")
store: JobStore | None = None


def get_store() -> JobStore:
    global store
    if store is None:
        store = JobStore()
    return store


def _err(e: Exception, code: int = 400) -> HTTPException:
    return HTTPException(status_code=code, detail=str(e))


# ---------------------------------------------------------------- 상태


@app.get("/api/health")
def health() -> dict[str, Any]:
    checks = doctor.run_checks()
    by_key = {c.key: c for c in checks}
    return {
        "app": "reelser",  # 실행기가 '이미 켜져 있는지' 알아볼 때 쓴다
        "agy": by_key["agy"].detail if by_key["agy"].ok else None,
        "ffmpeg": by_key["ffmpeg"].ok,
        "encoder": render.pick_encoder(),
        "asr": by_key["asr"].ok,
        "agy_model": config.AGY_MODEL,
        "checks": [c.as_dict() for c in checks],
    }


_models_cache: list[dict[str, str]] | None = None


@app.get("/api/models")
def models() -> dict[str, Any]:
    """`agy models` 목록 (처음 한 번만 실행해 기억한다)."""
    global _models_cache
    if _models_cache is None:
        try:
            out = subprocess.run([config.AGY_BIN, "models"], capture_output=True, text=True, timeout=60).stdout
        except Exception:
            return {"models": []}
        found = []
        for line in out.splitlines():
            mid, _, label = line.partition("\t")
            if label and re.fullmatch(r"[\w.-]+", mid.strip()):
                found.append({"id": mid.strip(), "label": label.strip()})
        if found:
            _models_cache = found
        return {"models": found}
    return {"models": _models_cache}


@app.get("/api/defaults")
def defaults() -> dict[str, Any]:
    """웹 편집기가 쓸 렌더 사양 기본값 (models.py가 기준)."""
    return {"spec": RenderSpec(start=0, end=0).model_dump(), "options": AnalyzeOptions().model_dump()}


@app.get("/api/fonts")
def fonts() -> dict[str, Any]:
    return {
        "default": textrender.default_font_id(),
        "fonts": [{"id": f.id, "label": f.label} for f in textrender.list_fonts()],
    }


# ---------------------------------------------------------------- 작업


class CreateJob(BaseModel):
    url: str
    options: AnalyzeOptions = Field(default_factory=AnalyzeOptions)


def _job_view(job_id: str) -> dict[str, Any]:
    s = get_store()
    job = s.get(job_id)
    data = job.model_dump()
    data["has_source"] = s.source_path(job_id).exists() and job.steps["download"].status == "done"
    data["renders"] = [r.model_dump() for r in s.renders(job_id)]
    return data


@app.get("/api/jobs")
def list_jobs() -> list[dict[str, Any]]:
    out = []
    for j in get_store().list():
        out.append({
            "id": j.id, "url": j.url, "created_at": j.created_at,
            "title": j.meta.title if j.meta else j.url,
            "thumbnail": j.meta.thumbnail if j.meta else None,
            "duration": j.meta.duration if j.meta else None,
            "candidates": len(j.candidates),
            "steps": {k: v.status for k, v in j.steps.items()},
        })
    return out


@app.post("/api/jobs")
def create_job(body: CreateJob) -> dict[str, Any]:
    try:
        job = get_store().create(body.url.strip(), body.options)
    except JobError as e:
        raise _err(e)
    return _job_view(job.id)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    try:
        return _job_view(job_id)
    except JobError as e:
        raise _err(e, 404)


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str) -> dict[str, bool]:
    get_store().delete(job_id)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/analyze")
def reanalyze(job_id: str, options: AnalyzeOptions) -> dict[str, Any]:
    try:
        get_store().reanalyze(job_id, options)
    except JobError as e:
        raise _err(e, 404)
    return _job_view(job_id)


@app.post("/api/jobs/{job_id}/retry")
def retry(job_id: str) -> dict[str, Any]:
    try:
        get_store().retry(job_id)
    except JobError as e:
        raise _err(e, 404)
    return _job_view(job_id)


@app.get("/api/jobs/{job_id}/source")
def source(job_id: str) -> FileResponse:
    p = get_store().source_path(job_id)
    if not p.exists():
        raise HTTPException(404, "원본 영상이 아직 없습니다")
    return FileResponse(p, media_type="video/mp4")


@app.get("/api/jobs/{job_id}/captions")
def captions(job_id: str, start: float, end: float, max_chars: float = 14, max_lines: int = 2):
    try:
        caps = get_store().captions(job_id, start, end, max_chars, max_lines)
    except JobError as e:
        raise _err(e)
    return [c.model_dump() for c in caps]


@app.get("/api/jobs/{job_id}/transcript")
def transcript_range(job_id: str, start: float = 0, end: float = 1e9):
    tr = get_store().transcript(job_id)
    if not tr:
        raise HTTPException(404, "대본이 아직 없습니다")
    return {
        "language": tr.language,
        "source": tr.source,
        "segments": [
            {"start": s.start, "end": s.end, "text": s.text}
            for s in tr.segments if s.end > start and s.start < end
        ],
    }


# ---------------------------------------------------------------- 레이어·렌더


@app.post("/api/jobs/{job_id}/layers")
def layers(job_id: str, spec: RenderSpec) -> dict[str, Any]:
    try:
        ls = get_store().layers(job_id, spec)
    except JobError as e:
        raise _err(e, 404)
    base = f"/api/jobs/{job_id}/layers/"
    return {
        "overlay": base + ls.overlay.name if ls.overlay else None,
        "captions": [
            {"start": c.start, "end": c.end, "url": base + c.path.name,
             "x": c.x, "y": c.y, "w": c.w, "h": c.h}
            for c in ls.captions
        ],
        "removed_chars": ls.removed_chars,
    }


_LAYER_NAME = re.compile(r"^(overlay|cap)_[0-9a-f]{16}\.png$")


@app.get("/api/jobs/{job_id}/layers/{name}")
def layer_file(job_id: str, name: str) -> FileResponse:
    if not _LAYER_NAME.match(name):
        raise HTTPException(404)
    p = get_store().layers_dir(job_id) / name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.post("/api/jobs/{job_id}/renders")
def start_render(job_id: str, spec: RenderSpec) -> dict[str, Any]:
    try:
        return get_store().start_render(job_id, spec).model_dump()
    except JobError as e:
        raise _err(e)


@app.get("/api/renders/{rid}")
def render_state(rid: str) -> dict[str, Any]:
    try:
        return get_store().render_state(rid).model_dump()
    except JobError as e:
        raise _err(e, 404)


@app.delete("/api/renders/{rid}")
def cancel_render(rid: str) -> dict[str, bool]:
    get_store().cancel_render(rid)
    return {"ok": True}


@app.get("/api/renders/{rid}/file")
def render_file(rid: str, download: bool = False) -> FileResponse:
    s = get_store()
    try:
        state = s.render_state(rid)
    except JobError as e:
        raise _err(e, 404)
    p = s.render_file(rid)
    if state.status != "done" or not p.exists():
        raise HTTPException(404, "결과 파일이 없습니다")
    if download:
        return FileResponse(p, media_type="video/mp4", filename=state.filename)
    return FileResponse(p, media_type="video/mp4")


app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")
