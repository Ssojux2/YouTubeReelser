"""작업 저장소와 백그라운드 파이프라인.

작업 하나 = YouTube 영상 하나. data/jobs/<videoId>/ 아래에 상태와 결과를 둔다.
  job.json         상태·후보
  transcript.json  대본
  source.mp4       원본
  layers/          텍스트 PNG (미리보기·렌더 공용)
  renders/         결과 mp4
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import analyzer, config, render, textrender, transcript, youtube
from .models import AnalyzeOptions, Job, RenderSpec, RenderState, Transcript


class JobError(RuntimeError):
    pass


def _safe_name(text: str, limit: int = 40) -> str:
    text = re.sub(r"[\\/:*?\"<>|\n\r\t]+", " ", text).strip()
    text = re.sub(r"\s+", "_", text)
    return text[:limit] or "clip"


class JobStore:
    def __init__(self, root: Path | None = None):
        self.root = root or config.JOBS_DIR
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._renders: dict[str, RenderState] = {}
        self._cancels: dict[str, threading.Event] = {}
        self._last_save: dict[str, float] = {}
        self._running: set[tuple[str, str]] = set()
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="job")
        self.render_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="render")
        self._load()

    # ------------------------------------------------------------ 경로·저장

    def dir(self, job_id: str) -> Path:
        return self.root / job_id

    def source_path(self, job_id: str) -> Path:
        return self.dir(job_id) / "source.mp4"

    def layers_dir(self, job_id: str) -> Path:
        return self.dir(job_id) / "layers"

    def renders_dir(self, job_id: str) -> Path:
        return self.dir(job_id) / "renders"

    def _load(self) -> None:
        for p in sorted(self.root.glob("*/job.json")):
            try:
                job = Job.model_validate_json(p.read_text())
            except Exception:
                continue
            for st in job.steps.values():
                if st.status == "running":
                    st.status = "error"
                    st.message = "서버가 다시 시작되어 중단되었습니다. 다시 시도하세요."
            self._jobs[job.id] = job
            rp = self.renders_dir(job.id) / "renders.json"
            if rp.exists():
                try:
                    for r in json.loads(rp.read_text()):
                        rs = RenderState.model_validate(r)
                        if rs.status in ("queued", "running"):
                            rs.status, rs.message = "error", "서버가 다시 시작되어 중단되었습니다."
                        self._renders[rs.id] = rs
                except Exception:
                    pass

    def save(self, job: Job, force: bool = True) -> None:
        # 여러 스레드(다운로드 진행률, 전사, 분석)가 같은 작업을 저장하므로
        # 직렬화부터 파일 교체까지 한 잠금 안에서 끝낸다.
        with self._lock:
            now = time.time()
            if not force and now - self._last_save.get(job.id, 0) < 1.0:
                return
            self._last_save[job.id] = now
            d = self.dir(job.id)
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / "job.json.tmp"
            tmp.write_text(job.model_dump_json(indent=1))
            tmp.replace(d / "job.json")

    def _save_renders(self, job_id: str) -> None:
        with self._lock:
            d = self.renders_dir(job_id)
            d.mkdir(parents=True, exist_ok=True)
            items = [r.model_dump() for r in self._renders.values() if r.job_id == job_id]
            tmp = d / "renders.json.tmp"
            tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1))
            tmp.replace(d / "renders.json")

    def _submit(self, fn, *args) -> None:
        """백그라운드 실행. 예외가 조용히 사라지지 않게 로그를 남긴다."""

        def run():
            try:
                fn(*args)
            except Exception:  # noqa: BLE001
                traceback.print_exc()

        self.pool.submit(run)

    # ------------------------------------------------------------ 조회

    def get(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if not job:
            raise JobError("작업을 찾지 못했습니다")
        return job

    def list(self) -> list[Job]:
        return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def transcript(self, job_id: str) -> Transcript | None:
        p = self.dir(job_id) / "transcript.json"
        return Transcript.model_validate_json(p.read_text()) if p.exists() else None

    def renders(self, job_id: str) -> list[RenderState]:
        return sorted((r for r in self._renders.values() if r.job_id == job_id),
                      key=lambda r: r.created_at, reverse=True)

    def render_state(self, rid: str) -> RenderState:
        r = self._renders.get(rid)
        if not r:
            raise JobError("렌더 작업을 찾지 못했습니다")
        return r

    def render_file(self, rid: str) -> Path:
        r = self.render_state(rid)
        return self.renders_dir(r.job_id) / f"{rid}.mp4"

    # ------------------------------------------------------------ 생성·실행

    def create(self, url: str, options: AnalyzeOptions) -> Job:
        vid = youtube.video_id_from_url(url)
        if not vid:
            raise JobError("YouTube 영상 주소가 아닙니다")
        with self._lock:
            job = self._jobs.get(vid)
            if job is None:
                job = Job(id=vid, url=youtube.canonical_url(vid), options=options)
                self._jobs[vid] = job
            else:
                job.options = options
            job.error = None
            self.save(job)
        self._submit(self._pipeline, vid)
        return job

    def reanalyze(self, job_id: str, options: AnalyzeOptions) -> Job:
        job = self.get(job_id)
        job.options = options
        job.steps["analysis"].status = "pending"
        self.save(job)
        self._submit(self._run_step, job_id, "analysis")
        return job

    def retry(self, job_id: str) -> Job:
        job = self.get(job_id)
        job.error = None
        # 응답 전에 pending으로 바꿔 두어야 화면이 진행 상태를 계속 확인한다
        for st in job.steps.values():
            if st.status == "error":
                st.status, st.message, st.progress = "pending", "", 0
        self.save(job)
        self._submit(self._pipeline, job_id)
        return job

    def delete(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)
            for rid in [r.id for r in self._renders.values() if r.job_id == job_id]:
                self._renders.pop(rid, None)
        shutil.rmtree(self.dir(job_id), ignore_errors=True)

    def _set(self, job: Job, step: str, status: str | None = None, progress: float | None = None,
             message: str | None = None, force: bool = True) -> None:
        st = job.steps[step]
        if status is not None:
            st.status = status  # type: ignore[assignment]
        if progress is not None:
            st.progress = progress
        if message is not None:
            st.message = message
        self.save(job, force=force)

    def _pipeline(self, job_id: str) -> None:
        job = self.get(job_id)
        if job.steps["metadata"].status != "done" and not self._run_step(job_id, "metadata"):
            return
        if job.steps["download"].status not in ("done", "running"):
            self._submit(self._run_step, job_id, "download")
        if job.steps["transcript"].status != "done" and not self._run_step(job_id, "transcript"):
            return
        if job.steps["analysis"].status != "done":
            self._run_step(job_id, "analysis")

    def _run_step(self, job_id: str, step: str) -> bool:
        key = (job_id, step)
        with self._lock:
            if key in self._running:
                return False
            self._running.add(key)
        try:
            job = self.get(job_id)
            self._set(job, step, "running", 0, "")
            getattr(self, f"_step_{step}")(job)
            self._set(job, step, "done", 1)
            return True
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            if job_id in self._jobs:
                self._set(self._jobs[job_id], step, "error", message=str(e)[:1500])
            return False
        finally:
            with self._lock:
                self._running.discard(key)

    # ------------------------------------------------------------ 단계

    def _step_metadata(self, job: Job) -> None:
        url = youtube.canonical_url(job.id)
        info = youtube.fetch_info(url)
        job.meta = youtube.meta_from_info(info, url)
        track = youtube.pick_subtitle_track(info)
        (self.dir(job.id) / "subtitle_track.json").write_text(json.dumps(track))
        self._set(job, "metadata", message=job.meta.title)

    def _step_transcript(self, job: Job) -> None:
        assert job.meta
        d = self.dir(job.id)
        track = json.loads((d / "subtitle_track.json").read_text()) if (d / "subtitle_track.json").exists() else None
        tr: Transcript | None = None
        sub_error = ""
        if track:
            lang, kind, url = track
            self._set(job, "transcript", message=f"{'수동' if kind == 'manual' else '자동'} 자막({lang}) 받는 중")
            try:
                segs = transcript.parse_json3(youtube.download_json3(url))
                if segs:
                    tr = Transcript(language=lang, source=kind, segments=segs)
            except Exception as e:  # 429, 토큰 오류 등 → 음성 인식으로
                sub_error = str(e)
        if tr is None:
            msg = "자막을 받지 못해 음성 인식으로 전사합니다" if sub_error else "자막이 없어 음성 인식으로 전사합니다"
            self._set(job, "transcript", message=msg)
            try:
                import mlx_whisper  # noqa: F401
            except ImportError:
                raise transcript.TranscriptUnavailable(
                    "자막을 쓸 수 없는 영상입니다" + (f" ({sub_error[:200]})" if sub_error else "")
                    + ". 음성 인식을 쓰려면 `uv sync --extra asr`로 mlx-whisper를 설치하고 다시 시도하세요."
                )
            audio = youtube.download_audio(
                youtube.canonical_url(job.id), d / "audio",
                lambda p, m: self._set(job, "transcript", progress=p * 0.3, message=f"오디오 받는 중 {m}", force=False),
            )
            self._set(job, "transcript", progress=0.3, message="음성 인식 중 (몇 분 걸릴 수 있습니다)")
            tr = transcript.transcribe_audio(audio, job.meta.language)
        (d / "transcript.json").write_text(tr.model_dump_json())
        job.transcript_source = tr.source
        self._set(job, "transcript", message=f"{len(tr.segments)}줄 ({tr.source}, {tr.language or '?'})")

    def _step_analysis(self, job: Job) -> None:
        assert job.meta
        tr = self.transcript(job.id)
        if not tr:
            raise JobError("대본이 아직 없습니다")
        self._set(job, "analysis", message="agy가 대본을 읽는 중 (보통 1~3분)")
        job.candidates = analyzer.analyze(job.meta, tr.segments, job.options)
        self._set(job, "analysis", message=f"후보 {len(job.candidates)}개")

    def _step_download(self, job: Job) -> None:
        out = self.source_path(job.id)
        if out.exists() and out.stat().st_size > 0:
            return
        youtube.download_video(
            youtube.canonical_url(job.id), out,
            lambda p, m: self._set(job, "download", progress=p, message=m, force=False),
        )
        info = render.probe(out)
        self._set(job, "download", message=f"{info.width}×{info.height}, {info.fps:g}fps")

    # ------------------------------------------------------------ 자막·레이어·렌더

    def captions(self, job_id: str, start: float, end: float, max_chars: float, max_lines: int):
        tr = self.transcript(job_id)
        if not tr:
            raise JobError("대본이 아직 없습니다")
        return transcript.make_captions(tr.segments, start, end, max_chars=max_chars, max_lines=max_lines)

    def layers(self, job_id: str, spec: RenderSpec) -> textrender.LayerSet:
        self.get(job_id)
        return textrender.build_layers(spec, self.layers_dir(job_id))

    def start_render(self, job_id: str, spec: RenderSpec) -> RenderState:
        job = self.get(job_id)
        if job.steps["download"].status != "done" or not self.source_path(job_id).exists():
            raise JobError("원본 영상 다운로드가 아직 끝나지 않았습니다")
        rid = f"{job_id}-{int(time.time() * 1000)}"
        name = f"{_safe_name(spec.title or (job.meta.title if job.meta else 'clip'))}_{int(spec.start)}-{int(spec.end)}.mp4"
        state = RenderState(id=rid, job_id=job_id, filename=name)
        cancel = threading.Event()
        with self._lock:
            self._renders[rid] = state
            self._cancels[rid] = cancel
            self._save_renders(job_id)
        (self.renders_dir(job_id) / f"{rid}.json").write_text(spec.model_dump_json(indent=1))
        self.render_pool.submit(self._render, rid, spec, cancel)
        return state

    def cancel_render(self, rid: str) -> None:
        if ev := self._cancels.get(rid):
            ev.set()

    def _render(self, rid: str, spec: RenderSpec, cancel: threading.Event) -> None:
        state = self._renders[rid]
        state.status = "running"
        last = [0.0]

        def progress(p: float, msg: str) -> None:
            state.progress, state.message = p, msg
            if time.time() - last[0] > 1:
                last[0] = time.time()
                self._save_renders(state.job_id)

        try:
            if cancel.is_set():
                raise render.RenderError("취소했습니다")
            layers = self.layers(state.job_id, spec)
            out = self.renders_dir(state.job_id) / f"{rid}.mp4"
            render.render(self.source_path(state.job_id), spec, layers, out, progress, cancel)
            state.status, state.progress, state.message = "done", 1.0, "완료"
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            state.status, state.message = "error", str(e)[:1500]
        finally:
            self._cancels.pop(rid, None)
            self._save_renders(state.job_id)
