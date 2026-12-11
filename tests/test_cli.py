import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from reelser import cli, doctor


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def busy_port():
    """reelser가 아닌 프로그램이 쓰는 포트."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    yield s.getsockname()[1]
    s.close()


@pytest.fixture
def reelser_port():
    """/api/health에 app=reelser로 답하는 가짜 서버."""

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"app": "reelser"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1]
    srv.shutdown()


def test_free_port_is_used_as_is():
    p = _free_port()
    assert cli.pick_port("127.0.0.1", p) == (p, False)


def test_port_taken_by_other_program_moves_to_next(busy_port):
    port, running = cli.pick_port("127.0.0.1", busy_port)
    assert not running
    assert port > busy_port


def test_running_reelser_is_reused(reelser_port):
    assert cli.pick_port("127.0.0.1", reelser_port) == (reelser_port, True)


def test_all_ports_busy_gives_clear_error(busy_port):
    with pytest.raises(SystemExit, match="사용 중"):
        cli.pick_port("127.0.0.1", busy_port, tries=1)


def test_already_running_opens_browser_without_starting(reelser_port, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    assert cli.main(["--port", str(reelser_port)]) == 0
    assert opened == [f"http://127.0.0.1:{reelser_port}"]
    assert "이미 켜져 있습니다" in capsys.readouterr().out


def test_check_exit_code_follows_required_tools(monkeypatch, capsys):
    ok = [doctor.Check("ffmpeg", "ffmpeg", True, True, "/x/ffmpeg", "")]
    bad = ok + [doctor.Check("agy", "agy", False, True, "", "agy를 설치하세요")]
    monkeypatch.setattr(doctor, "run_checks", lambda: ok)
    assert cli.main(["--check"]) == 0
    monkeypatch.setattr(doctor, "run_checks", lambda: bad)
    assert cli.main(["--check"]) == 1
    out = capsys.readouterr().out
    assert "✗ agy" in out and "agy를 설치하세요" in out


def test_run_checks_covers_required_tools():
    keys = {c.key: c for c in doctor.run_checks()}
    assert {"ffmpeg", "agy", "js", "asr"} <= keys.keys()
    assert not keys["asr"].required
    assert all(c.hint for c in keys.values())


def _fake_agy(tmp_path, status_code: int):
    """`agy login --status`에 계정 이메일을 찍고 정해진 코드로 끝나는 가짜 agy."""
    p = tmp_path / "agy"
    p.write_text(f"#!/bin/sh\necho 'Signed in as someone@example.com (Google OAuth).'\nexit {status_code}\n")
    p.chmod(0o755)
    return str(p)


@pytest.mark.parametrize("code,ok,needs_login", [(0, True, False), (1, False, True), (2, True, False)])
def test_agy_check_reports_login_without_leaking_account(tmp_path, monkeypatch, code, ok, needs_login):
    monkeypatch.setattr(doctor.config, "AGY_BIN", _fake_agy(tmp_path, code))
    c = next(x for x in doctor.run_checks() if x.key == "agy")
    assert c.ok is ok
    assert ("로그인돼 있지 않습니다" in c.hint) is needs_login
    assert "agy login" in c.hint
    assert "example.com" not in json.dumps(c.as_dict())


def test_missing_agy_is_reported(monkeypatch):
    monkeypatch.setattr(doctor.config, "AGY_BIN", "agy-does-not-exist-xyz")
    c = next(x for x in doctor.run_checks() if x.key == "agy")
    assert not c.ok and c.detail == "" and "설치" in c.hint
