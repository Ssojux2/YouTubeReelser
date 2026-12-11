# YouTubeReelser

YouTube 롱폼 주소를 넣으면 **agy CLI**가 대본을 읽고 쇼츠로 자를 만한 구간을 추천합니다. 고른 구간은 **9:16 세로 영상(1080×1920)**으로 인코딩합니다. 결과물은 YouTube Shorts와 Instagram Reels에 바로 올릴 수 있습니다.

- 추천: 점수, 구간, 추천 이유, 상단 후킹 문구, 하단 문구, 업로드 설명과 해시태그를 함께 받습니다.
- 화면 배치: 화면 가운데에 놓이는 영상 창의 비율(원본·1:1·4:5·3:4·9:16, 슬라이더로 그 사이 아무 비율)과 크기를 조정합니다. 원본 비율이면 블러 배경에 전체가 보이고, 9:16이면 화면을 꽉 채운 크롭이 됩니다. 창 밖은 블러·검정·단색 배경입니다.
- 텍스트: 상단·하단 문구와 자동 자막을 넣습니다. 폰트, 크기, 색, 외곽선, 배경 상자를 바꿀 수 있고 자막 문장도 고칠 수 있습니다.
- 미리보기와 결과가 같습니다: 글자는 서버가 PNG로 그리고, 미리보기와 최종 인코딩이 같은 PNG를 씁니다.

## 처음 설치 (macOS)

macOS에서 만들고 확인했습니다. 다른 운영체제에서는 확인하지 않았습니다.

**1. 기본 도구.** [Homebrew](https://brew.sh)가 있다면 터미널에서 한 번에 설치합니다.

```bash
brew install uv ffmpeg node
```

| 도구 | 용도 |
|---|---|
| [uv](https://docs.astral.sh/uv/) | Python 3.12와 필요한 패키지를 알아서 준비합니다 |
| ffmpeg / ffprobe | 자르기·합성·인코딩 (`drawtext`나 `libass`가 없는 빌드여도 됩니다) |
| Node.js (또는 Deno) | YouTube에서 영상을 받을 때 필요한 스크립트 처리 |

**2. agy (Antigravity CLI)와 로그인.** [공식 설치 안내](https://antigravity.google/docs/cli/install)대로 설치한 뒤, **자기 Google 계정으로** 로그인합니다.

```bash
agy login
```

```bash
agy login --status
```

- 구간 추천은 이 컴퓨터의 `agy`가 로그인한 계정으로 돌아가고, 사용량도 그 계정에서 빠집니다.
- 저장소에는 어떤 계정 정보나 키도 들어 있지 않습니다. 각자 자기 agy 로그인을 씁니다.
- 로그인이 안 돼 있으면 YouTubeReelser를 켤 때 터미널과 웹 화면에서 알려 줍니다.

**3. 저장소 받기.**

```bash
git clone https://github.com/Ssojux2/YouTubeReelser.git
```

ZIP으로 받으면 macOS가 `YouTubeReelser.command`를 처음 열 때 막을 수 있습니다. 그때는 파일을 오른쪽 클릭해 **열기**를 한 번 누르세요.

## 실행

**가장 쉬운 방법:** Finder에서 `YouTubeReelser.command`를 더블클릭합니다. 터미널 창이 열리고, 필요한 도구를 점검한 뒤 서버를 켜고 브라우저를 엽니다. 처음 실행할 때는 패키지를 설치하느라 1~2분 걸립니다. 끄려면 그 터미널 창에서 `Ctrl+C`를 누르거나 창을 닫습니다.

터미널에서는 저장소 폴더 안에서 이렇게 켭니다.

```bash
uv run reelser
```

- 브라우저가 http://127.0.0.1:8765 로 자동으로 열립니다. 열지 않으려면 `--no-browser`를 붙입니다.
- 이미 켜져 있으면 새로 켜지 않고 열려 있는 주소를 브라우저로 엽니다.
- 8765번 포트를 다른 프로그램이 쓰고 있으면 다음 빈 포트로 엽니다. 직접 정하려면 `--port 9000`처럼 씁니다.
- 빠진 도구가 있으면 켤 때 터미널과 웹 화면에서 설치 방법을 알려 줍니다. 점검만 하려면 `uv run reelser --check`를 씁니다.
- 서버는 이 컴퓨터(127.0.0.1)에서만 열립니다. 같은 네트워크의 다른 사람은 접속할 수 없습니다.

어느 폴더에서든 `reelser` 명령으로 켜고 싶다면 저장소 폴더에서 한 번만 설치합니다. 이 폴더의 코드를 그대로 쓰므로 `git pull`로 받은 내용이 바로 반영됩니다.

```bash
uv tool install --editable .
```

새 버전을 받으려면 저장소 폴더에서 `git pull`을 합니다.

### 자막 없는 영상 (선택)

자막이 없거나 자막을 받지 못한 영상은 mlx-whisper(Apple Silicon)로 음성을 인식합니다. 첫 실행 때 모델을 받습니다(약 1.6GB).

```bash
uv sync --extra asr
```

## 사용 흐름

1. 유튜브 주소를 넣고 **분석 시작**을 누릅니다. 옵션에서 클립 수, 길이 범위, 문구 언어, agy 모델, 추가 지시를 정할 수 있습니다.
2. 영상 정보 → 자막·대본 → agy 분석 순으로 진행됩니다. 원본 다운로드는 그와 함께 백그라운드에서 진행됩니다.
3. 추천 카드에서 **편집하기**를 누릅니다.
   - **구간**: 시작·끝을 바꿉니다. `I`/`O` 키는 현재 위치를 시작·끝으로 정합니다. 대본 줄을 누르면 그 위치로 이동합니다.
   - **화면**: 영상 창의 비율·크기·세로 위치(기본은 가운데), 창 안에서의 확대와 보이는 부분, 창 밖 배경의 종류·블러·어둡기를 정합니다. "박스형 쇼츠" 버튼은 4:5 창을 화면 폭 80%로 가운데에 두고 바깥을 검정으로 채웁니다.
   - **문구**: 상단 후킹 문구와 하단 문구를 씁니다.
   - **자막**: 대본에서 자막을 만들고 문장을 고칩니다.
   - **업로드**: 설명과 해시태그를 복사합니다.
4. **영상 만들기**를 누르면 1080×1920 H.264/AAC mp4가 만들어집니다. 편집 내용은 브라우저에 자동 저장됩니다.

결과와 원본은 `data/jobs/<영상ID>/`에 쌓입니다. 홈 화면에서 작업을 지우면 이 폴더도 함께 지워집니다.

## 설정 (환경 변수)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `REELSER_DATA` | `./data` | 작업 저장 위치 |
| `REELSER_PORT` | `8765` | 서버 포트 |
| `REELSER_NO_BROWSER` | (없음) | 값이 있으면 브라우저를 자동으로 열지 않음 |
| `REELSER_ALLOWED_HOSTS` | `127.0.0.1,localhost,::1` | 받아 줄 접속 주소. `*`면 검사하지 않음 |
| `REELSER_MAX_HEIGHT` | `1080` | 원본 다운로드 최대 세로 해상도 |
| `REELSER_COOKIES_FROM_BROWSER` | (없음) | 로그인이 필요한 영상이면 `chrome` 등. yt-dlp가 그 브라우저의 쿠키를 읽습니다 |
| `REELSER_AGY_MODEL` | agy 기본값 | 분석 모델 (`agy models` 목록의 ID) |
| `REELSER_AGY_TIMEOUT` | `300` | agy 응답 제한 시간(초) |
| `REELSER_ENCODER` | `auto` | `h264_videotoolbox` 또는 `libx264`. auto는 하드웨어 인코더를 먼저 씁니다 |
| `REELSER_ASR_MODEL` | `mlx-community/whisper-large-v3-turbo` | 음성 인식 모델 |

폰트를 더 쓰려면 `assets/fonts/`에 TTF/OTF/TTC를 넣고 서버를 다시 시작하세요(예: Pretendard). 폰트 파일은 저장소에 올라가지 않습니다. 폰트에 없는 글자(이모지 등)는 영상에서 빠지고, 편집기에 그 사실을 표시합니다.

## 주의

- 다른 사람의 영상을 잘라 올릴 때는 저작권과 각 플랫폼 정책을 확인하세요. 이 도구는 편집을 돕기만 합니다.
- 받은 원본과 결과 영상은 `data/`에만 저장되고, 저장소에는 올라가지 않습니다(`.gitignore`).

## 보안

- **로컬 서버:** 이 컴퓨터의 주소(127.0.0.1, localhost)로 들어온 요청만 받습니다. 다른 사이트가 브라우저를 통해 이 서버에 작업을 만들거나 지우는 요청을 보내면 거절합니다.
- **입력 주소:** youtube.com과 youtu.be 주소만 받습니다. 다운로드에는 입력한 문자열 대신 영상 ID로 다시 만든 주소를 씁니다.
- **agy 격리:** 영상 제목·설명·자막은 남이 쓴 글이라 agy에게 몰래 지시를 넣을 수 있습니다. 그래서 분석할 때 agy가 파일을 읽거나 명령을 실행하지 못하게 막습니다. 계획 모드와 샌드박스로 돌리고, 빈 임시 폴더 밖은 볼 수 없게 하며, 미리 허용해 둔 명령도 쓰지 않습니다. 이 제한은 그 실행에만 적용되고 각자의 agy 설정 파일은 바꾸지 않습니다.

## 구조

```
reelser/
  youtube.py     yt-dlp: 메타데이터, json3 자막, mp4 다운로드
  transcript.py  json3 파싱, 음성 인식 폴백, 쇼츠용 자막 나누기
  analyzer.py    agy 프롬프트(줄 번호 대본) → 후보 구간 (줄 번호 → 시각 변환은 코드가 함)
  layout.py      9:16 영상 창 배치 공식 (web/layout.js와 같은 공식, 테스트로 교차 확인)
  textrender.py  Pillow로 문구·자막 PNG
  render.py      ffmpeg filter_complex (crop→scale 전경, 저해상도 블러 배경, PNG overlay)
  jobs.py        작업 저장소와 백그라운드 파이프라인
  server.py      FastAPI
  cli.py         `reelser` 명령: 도구 점검, 포트 고르기, 브라우저 열기
  doctor.py      필요한 도구 점검 (터미널과 웹 화면이 같이 씀)
web/             빌드 없는 HTML/CSS/JS
assets/fonts/    직접 넣는 폰트 (저장소에는 안내 파일만)
YouTubeReelser.command  더블클릭 실행 파일 (macOS)
```

## 테스트

```bash
uv run pytest
```

테스트에 쓰는 자막(`tests/fixtures/*.json3`)은 실제 영상이 아니라 `tests/fixtures/make_fixtures.py`로 지어낸 것입니다.

실제 agy를 부르는 느린 테스트까지 돌리려면 `-m slow`를 붙입니다.

```bash
uv run pytest -m slow
```

## 라이선스

MIT. [LICENSE](LICENSE)를 보세요.
