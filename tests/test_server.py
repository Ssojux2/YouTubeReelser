import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from reelser import server
from reelser.jobs import JobStore
from reelser.models import Job, Segment, Transcript, VideoMeta

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg 필요")

VID = "AAAAAAAAAAA"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = JobStore(root=tmp_path / "jobs")
    monkeypatch.setattr(server, "store", store)
    # 다운로드·분석이 끝난 작업을 직접 만든다 (네트워크 없이)
    job = Job(id=VID, url=f"https://youtu.be/{VID}",
              meta=VideoMeta(id=VID, url="u", title="테스트/영상", duration=12, language="ko"))
    for st in job.steps.values():
        st.status = "done"
    store._jobs[VID] = job
    store.save(job)
    d = store.dir(VID)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=12",
         "-f", "lavfi", "-i", "sine=f=330:d=12", "-c:v", "libx264", "-preset", "ultrafast",
         "-c:a", "aac", "-shortest", str(d / "source.mp4")],
        check=True,
    )
    tr = Transcript(language="ko", source="manual", segments=[
        Segment(start=0, end=4, text="오늘은 쇼츠 만드는 법을 알려드릴게요"),
        Segment(start=4, end=8, text="첫 번째는 후킹 문구입니다"),
        Segment(start=8, end=12, text="두 번째는 자막입니다"),
    ])
    (d / "transcript.json").write_text(tr.model_dump_json())
    return TestClient(server.app, base_url="http://127.0.0.1:8765")


def test_health_and_fonts(client):
    h = client.get("/api/health").json()
    assert h["ffmpeg"] is True
    assert h["app"] == "reelser"  # 실행기가 이미 켜진 서버를 알아보는 표시
    assert {c["key"] for c in h["checks"]} >= {"ffmpeg", "agy", "js"}
    f = client.get("/api/fonts").json()
    assert f["fonts"] and f["default"]


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "YouTubeReelser" in r.text


def test_job_view_and_list(client):
    j = client.get(f"/api/jobs/{VID}").json()
    assert j["has_source"] is True
    assert client.get("/api/jobs").json()[0]["id"] == VID
    assert client.get("/api/jobs/nope").status_code == 404


def test_create_job_rejects_non_youtube(client):
    r = client.post("/api/jobs", json={"url": "https://example.com/video"})
    assert r.status_code == 400


def test_source_supports_range(client):
    r = client.get(f"/api/jobs/{VID}/source", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206
    assert len(r.content) == 100


def test_captions_and_transcript(client):
    caps = client.get(f"/api/jobs/{VID}/captions", params={"start": 2, "end": 10}).json()
    assert caps and caps[0]["start"] >= 0
    tr = client.get(f"/api/jobs/{VID}/transcript", params={"start": 3, "end": 5}).json()
    assert len(tr["segments"]) == 2


def test_layers_then_render(client):
    spec = {
        "start": 1, "end": 5, "title": "테스트/클립",
        "layout": {"aspect": 0.8, "size": 0.8, "pan_x": 0.2},
        "top": {"text": "상단 문구 🔥", "y": 250},
        "bottom": {"text": "하단 문구", "y": 1560, "anchor": "bottom"},
        "captions": {"enabled": True, "items": [{"start": 0, "end": 2, "text": "자막 하나"}]},
    }
    ls = client.post(f"/api/jobs/{VID}/layers", json=spec).json()
    assert ls["overlay"] and ls["removed_chars"] == ["🔥"]
    assert client.get(ls["overlay"]).headers["content-type"] == "image/png"
    assert client.get(ls["captions"][0]["url"]).status_code == 200
    assert client.get(f"/api/jobs/{VID}/layers/..%2Fjob.json").status_code == 404

    st = client.post(f"/api/jobs/{VID}/renders", json=spec).json()
    rid = st["id"]
    for _ in range(120):
        st = client.get(f"/api/renders/{rid}").json()
        if st["status"] in ("done", "error"):
            break
        time.sleep(0.25)
    assert st["status"] == "done", st["message"]
    assert st["filename"].endswith("_1-5.mp4") and "/" not in st["filename"]
    r = client.get(f"/api/renders/{rid}/file", params={"download": True})
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    assert client.get(f"/api/jobs/{VID}").json()["renders"][0]["id"] == rid


def test_concurrent_saves_do_not_race(tmp_path):
    import threading

    store = JobStore(root=tmp_path / "jobs")
    job = Job(id=VID, url="u")
    store._jobs[VID] = job
    errors = []

    def hammer(step):
        try:
            for i in range(200):
                store._set(job, step, "running", i / 200, f"{step} {i}")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=hammer, args=(s,)) for s in ("download", "transcript", "analysis")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert Job.model_validate_json((store.dir(VID) / "job.json").read_text()).id == VID


def test_rejects_foreign_host_header(client):
    # DNS 리바인딩: 공격 사이트 도메인이 127.0.0.1을 가리켜도 Host 헤더는 그 도메인이다
    r = client.get("/api/jobs", headers={"host": "evil.example:8765"})
    assert r.status_code == 403
    assert client.get("/api/jobs", headers={"host": "localhost:8765"}).status_code == 200


def test_rejects_cross_site_writes(client):
    r = client.delete(f"/api/jobs/{VID}", headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post(f"/api/jobs/{VID}/retry", headers={"origin": "null"})
    assert r.status_code == 403
    assert client.get(f"/api/jobs/{VID}").status_code == 200  # 지워지지 않았다


def test_same_origin_writes_still_work(client):
    r = client.post(f"/api/jobs/{VID}/layers", json={"start": 1, "end": 4},
                    headers={"origin": "http://127.0.0.1:8765"})
    assert r.status_code == 200
