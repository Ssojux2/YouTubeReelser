"""테스트용 json3 자막 픽스처를 만든다. 문장은 모두 이 파일에서 지어낸 것이다.

YouTube json3의 구조(수동 자막은 문장 단위, 자동 자막은 롤링 창·단어별 tOffsetMs·줄바꿈 aAppend 이벤트)를
그대로 흉내 낸다. 다시 만들려면:

    uv run python tests/fixtures/make_fixtures.py
"""

from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).parent

HEADER = {
    "wireMagic": "pb3",
    "pens": [{}],
    "wsWinStyles": [{}, {"mhModeHint": 2, "juJustifCode": 0, "sdScrollDir": 3}],
    "wpWinPositions": [{}, {"apPoint": 6, "ahHorPos": 20, "avVerPos": 100, "rcRows": 2, "ccCols": 40}],
}

EN_LINES = [
    "Hi everyone, thanks for coming.",
    "I want to talk about tiny habits.",
    "Three years ago I could not cook at all.",
    "My kitchen was a place to keep takeout menus. (Laughter)",
    "Then one evening I burned a pot of rice so badly",
    "that the smoke alarm became my dinner bell.",
    "And I thought, okay, something has to change.",
    "But I did not sign up for a cooking class.",
    "I made one rule instead:\ncook one thing every day.",
    "It could be an egg. It could be toast.",
    "The size did not matter. Showing up mattered.",
    "The first week was honestly boring.",
    "I fried eggs. I boiled eggs.\nI scrambled eggs.",
    "By the second week I was bored of eggs,",
    "so I tried a simple soup.",
    "It tasted like warm water with regret.",
    "But here is the thing I noticed.",
    "I was not afraid of the kitchen anymore.",
    "The fear was gone before the skill arrived.",
    "And that changed how I learned everything else.",
    "When you do something every day,",
    "you stop asking whether you feel like it.",
    "The decision is already made.",
    "Your energy goes into the doing, not the deciding.",
    "After a month I could make five dishes.",
    "After a year my friends started asking for recipes.",
    "Not because I became a chef,",
    "but because I never stopped.",
    "So here is my challenge for you.",
    "Pick one thing you keep putting off.",
    "Make it so small that it feels silly.",
    "Two minutes of drawing.\nOne paragraph of writing.",
    "Ten push-ups before coffee.",
    "Do it tomorrow, and the day after that.",
    "Do not judge the results for thirty days.",
    "Just count the days you showed up.",
    "You will be surprised how quickly",
    "small turns into normal.",
    "And normal is where real change lives.",
    "Thank you.",
]

KO_LINES = [
    "안녕하세요 오늘은 작은 습관 이야기를 해 보려고 합니다",
    "저는 원래 아침마다 알람을 다섯 번씩 끄던 사람이었어요",
    "그런데 어느 날 거울을 보니까 너무 피곤해 보이더라고요",
    "그래서 아주 작은 규칙 하나를 정했습니다",
    "일어나자마자 물 한 잔 마시기",
    "정말 그게 전부였어요",
    "처음에는 이게 무슨 의미가 있나 싶었습니다",
    "그런데 일주일쯤 지나니까 몸이 먼저 부엌으로 가더라고요",
    "물을 마시고 나면 창문을 열게 되고",
    "창문을 열면 잠깐 스트레칭을 하게 됐습니다",
    "작은 행동 하나가 다음 행동을 불러온 거죠",
    "여러분 의지력은 생각보다 금방 바닥납니다",
    "그래서 의지력에 기대지 않는 구조를 만드는 게 중요해요",
    "핵심은 시작을 아주 쉽게 만드는 겁니다",
    "운동복을 머리맡에 두고 자는 것처럼요",
    "책을 읽고 싶다면 휴대폰 대신 책을 침대 옆에 두세요",
    "환경이 바뀌면 행동은 저절로 따라옵니다",
    "그리고 하나 더 기록을 남기세요",
    "달력에 동그라미 하나만 그려도 충분합니다",
    "동그라미가 이어지면 끊고 싶지 않아지거든요",
    "실패한 날이 있어도 괜찮습니다",
    "중요한 건 두 번 연속으로 빠지지 않는 거예요",
    "오늘 저녁에 딱 하나만 정해 보세요",
    "아주 작아서 웃음이 날 정도로요",
    "그 작은 시작이 일 년 뒤의 여러분을 바꿉니다",
    "감사합니다",
]


def manual_json3(lines: list[str], rnd: random.Random) -> dict:
    events, t = [], 27103
    for i, line in enumerate(lines):
        dur = int(900 + 55 * len(line.replace("\n", "")) + rnd.randint(-150, 250))
        events.append({"tStartMs": t, "dDurationMs": dur, "segs": [{"utf8": line}]})
        gap = rnd.randint(15, 320) if i % 6 != 5 else rnd.randint(1500, 2600)  # 가끔 말이 멈춘다
        t += dur + gap
    return {**HEADER, "events": events}


def _chunks(words: list[str], rnd: random.Random, single_every: int) -> list[list[str]]:
    """자동 자막 한 줄(이벤트)씩 단어를 나눈다. single_every마다 한 단어짜리 줄을 끼운다."""
    out, i, n = [], 0, 0
    while i < len(words):
        n += 1
        size = 1 if single_every and n % single_every == 0 else rnd.randint(2, 4)
        out.append(words[i:i + size])
        i += size
    return out


def auto_json3(lines: list[str], rnd: random.Random, *, start_ms: int, conf: int, single_every: int,
               music_intro: bool) -> dict:
    words = " ".join(lines).replace("(Laughter)", "").split()
    chunks = _chunks(words, rnd, single_every)
    events: list[dict] = []
    t = start_ms
    if music_intro:
        events.append({"tStartMs": max(0, start_ms - 20300), "dDurationMs": 3880, "wWinId": 1,
                       "segs": [{"utf8": "[Music]"}]})
    caption_events: list[dict] = []
    for chunk in chunks:
        segs, off = [], 0
        for j, w in enumerate(chunk):
            seg = {"utf8": w if j == 0 else " " + w, "acAsrConf": conf}
            if j:
                off += rnd.randint(160, 520)
                seg["tOffsetMs"] = off
            segs.append(seg)
        ev = {"tStartMs": t, "dDurationMs": 0, "wWinId": 1, "segs": segs}
        caption_events.append(ev)
        t += off + rnd.randint(380, 900)
    # 롤링 창: 각 줄은 다음 줄이 나온 뒤에도 잠시 화면에 남는다. 줄 사이에는 줄바꿈(aAppend) 이벤트가 온다.
    for i, ev in enumerate(caption_events):
        nxt = caption_events[i + 1]["tStartMs"] if i + 1 < len(caption_events) else ev["tStartMs"] + 2500
        ev["dDurationMs"] = nxt - ev["tStartMs"] + rnd.randint(1500, 2600)
        events.append(ev)
        if i + 1 < len(caption_events):
            events.append({"tStartMs": nxt - 10, "dDurationMs": ev["dDurationMs"] - (nxt - 10 - ev["tStartMs"]),
                           "wWinId": 1, "aAppend": 1, "segs": [{"utf8": "\n"}]})
    total = events[-1]["tStartMs"] + events[-1]["dDurationMs"] + 60000
    head = {"tStartMs": 0, "dDurationMs": total, "id": 1, "wpWinPosId": 1, "wsWinStyleId": 1}
    return {**HEADER, "events": [head, *events]}


def main() -> None:
    files = {
        "manual.en.json3": manual_json3(EN_LINES, random.Random(1)),
        "auto.en-orig.json3": auto_json3(EN_LINES, random.Random(2), start_ms=26560, conf=255,
                                         single_every=0, music_intro=True),
        "auto.ko-orig.json3": auto_json3(KO_LINES, random.Random(3), start_ms=120, conf=0,
                                         single_every=11, music_intro=False),
    }
    for name, data in files.items():
        (HERE / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
        print(name, len(data["events"]), "events")


if __name__ == "__main__":
    main()
