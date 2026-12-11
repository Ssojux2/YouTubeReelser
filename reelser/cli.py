"""`uv run reelser`: 필요한 도구를 점검하고, 서버를 켜고, 브라우저를 연다.

- 이미 켜져 있으면 새로 켜지 않고 그 주소를 브라우저로 연다.
- 포트를 다른 프로그램이 쓰고 있으면 다음 빈 포트로 연다.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import threading
import time
import urllib.request
import webbrowser

from . import config, doctor

PORT_TRIES = 20


def _probe_host(host: str) -> str:
    return "127.0.0.1" if host in ("", "0.0.0.0", "::") else host


def port_in_use(host: str, port: int) -> bool:
    try:
        with socket.create_connection((_probe_host(host), port), timeout=0.3):
            return True
    except OSError:
        return False


def is_reelser(host: str, port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://{_probe_host(host)}:{port}/api/health", timeout=3) as r:
            return json.load(r).get("app") == "reelser"
    except Exception:
        return False


def pick_port(host: str, port: int, tries: int = PORT_TRIES) -> tuple[int, bool]:
    """(쓸 포트, 이미 YouTubeReelser가 그 포트에서 돌고 있는지)."""
    for p in range(port, port + tries):
        if not port_in_use(host, p):
            return p, False
        if is_reelser(host, p):
            return p, True
    raise SystemExit(f"{port}~{port + tries - 1}번 포트가 모두 사용 중입니다. --port로 다른 번호를 지정하세요.")


def print_checks(checks: list[doctor.Check]) -> None:
    print("도구 점검")
    for c in checks:
        mark = "✓" if c.ok else ("✗" if c.required else "-")
        print(f"  {mark} {c.label}" + (f"  ({c.detail})" if c.ok and c.detail else ""))
        if not c.ok:
            print(f"      {c.hint}")
    missing = doctor.missing_required(checks)
    if missing:
        names = ", ".join(c.label for c in missing)
        print(f"\n  ! {names}이(가) 없어 일부 기능이 동작하지 않습니다. 위 안내대로 설치한 뒤 다시 실행하세요.")
    print()


def _open_when_ready(server, url: str, open_browser: bool) -> None:
    for _ in range(300):
        if server.started:
            print(f"준비됐습니다 → {url}")
            print("끄려면 이 창에서 Ctrl+C를 누르세요.\n")
            if open_browser:
                webbrowser.open(url)
            return
        if server.should_exit:
            return
        time.sleep(0.1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reelser", description="YouTubeReelser 로컬 웹앱")
    parser.add_argument("--host", default=config.HOST, help=f"기본 {config.HOST}")
    parser.add_argument("--port", type=int, default=config.PORT, help=f"기본 {config.PORT}")
    parser.add_argument("--no-browser", action="store_true", default=bool(os.environ.get("REELSER_NO_BROWSER")),
                        help="브라우저를 자동으로 열지 않음")
    parser.add_argument("--check", action="store_true", help="도구 점검만 하고 끝냄")
    parser.add_argument("--verbose", action="store_true", help="요청 로그까지 모두 출력")
    args = parser.parse_args(argv)

    print("YouTubeReelser\n")
    checks = doctor.run_checks()
    print_checks(checks)
    if args.check:
        return 1 if doctor.missing_required(checks) else 0

    port, running = pick_port(args.host, args.port)
    url = f"http://{_probe_host(args.host)}:{port}"
    if running:
        print(f"이미 켜져 있습니다 → {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0
    if port != args.port:
        print(f"{args.port}번 포트를 다른 프로그램이 쓰고 있어 {port}번으로 엽니다.")
    if _probe_host(args.host) not in ("127.0.0.1", "localhost", "::1"):
        if config.ALLOWED_HOSTS is not None and "REELSER_ALLOWED_HOSTS" not in os.environ:
            config.ALLOWED_HOSTS = None  # 직접 다른 주소로 열었으니 그 주소로 들어오는 요청도 받는다
        print("! 이 컴퓨터 밖에서도 접속할 수 있게 열었습니다. 같은 네트워크의 누구나 작업을 만들고 지울 수 있습니다.")

    import uvicorn

    from .server import app

    server = uvicorn.Server(uvicorn.Config(
        app, host=args.host, port=port,
        log_level="info" if args.verbose else "warning", access_log=args.verbose,
    ))
    threading.Thread(target=_open_when_ready, args=(server, url, not args.no_browser), daemon=True).start()
    try:
        server.run()
    except KeyboardInterrupt:  # uvicorn은 정리를 마친 뒤 Ctrl+C를 다시 올려 보낸다
        pass
    print("YouTubeReelser를 껐습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
