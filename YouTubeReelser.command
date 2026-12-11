#!/bin/bash
# Finder에서 더블클릭하면 YouTubeReelser를 켜고 브라우저를 엽니다.
# 끄려면 열린 터미널 창에서 Ctrl+C를 누르거나 창을 닫으세요.

cd "$(dirname "$0")" || exit 1
# Finder에서 열면 PATH가 짧을 수 있어 흔한 설치 위치를 앞에 둔다
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

pause() { read -r -p "엔터를 누르면 창을 닫습니다." _; }

if ! command -v uv >/dev/null 2>&1; then
  echo "uv가 없습니다. 터미널에서 다음 중 하나로 설치한 뒤 다시 실행하세요."
  echo "  brew install uv"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
  pause
  exit 1
fi

if [ ! -d .venv ]; then
  echo "처음 실행이라 필요한 패키지를 설치합니다 (1~2분)."
fi

uv run reelser "$@"
status=$?
# 0: 정상 종료, 130: Ctrl+C
if [ "$status" -ne 0 ] && [ "$status" -ne 130 ]; then
  echo
  echo "YouTubeReelser가 오류로 멈췄습니다 (종료 코드 $status). 위 메시지를 확인하세요."
  pause
fi
exit "$status"
