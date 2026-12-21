"""실행 중 안전장치 자가 점검: python test_runtime_guards.py
가짜 시계 + 각본대로 돌려주는 화면 판정으로 봇의 입력만 확인한다 (실제 입력·ADB 없음).
  1) 업데이트 확인(인터넷)이 늦어지는 사이 화면이 바뀌면 지난 화면 좌표로 누르지 않음
  2) 소환 후 복귀 중 해상도가 바뀌어도 복귀 상태를 유지 → 해상도가 돌아오면 닫기 문구를 눌러 복귀 완료
  3) --dry-run 에서는 ADB 서버를 재시작하지 않음
  4) mode.txt 가 UTF-16 / 이상한 값이어도 봇이 꺼지지 않음, 고치면 다시 읽음
  5) 기기 선택: 같은 기기의 연결 별칭은 하나로, 게임이 열린 기기가 둘이면 자동 선택하지 않음
  6) 핫딜 구매 버튼이 탐색 영역 아래로 늘어나거나 경계를 알 수 없으면 닫기 위치를 누르지 않음"""
import os
import tempfile

import cv2
import numpy as np

import guide_auto as g

g.load_mode = lambda: "idle"     # 폴더의 mode.txt 와 상관없이 방치 모드로 점검
REAL = {k: getattr(g, k) for k in ("read_screen", "find_breakthrough", "find_summon_close")}


class Clock:
    t = 1_000_000.0

    def time(self):
        return self.t

    def sleep(self, sec):
        self.t += sec


STATES = {
    "진행중": ("GUIDE_PROGRESS", {}),
    "모름": ("OTHER", {}),
    "닫기문구": ("CLOSE_TEXT", {"tap": (450, 1400), "name": "touch_to_close.png", "score": 0.95}),
}
BREAK_XY = (450, 280)


def setup(script, mode="idle"):
    """script: [(시작 후 이 시각(초) 부터, 화면 이름 또는 '해상도'), ...]"""
    clock = Clock()
    start = clock.t
    g.time = clock
    logs = []
    g.log = logs.append
    g.save_shot = lambda img, tag: "(저장 생략)"
    g.game_in_front = lambda: True
    g.consume_reconnected = lambda: False
    g.AUTO_UPDATE = False
    events = []
    g.tap = lambda x, y: events.append((round(clock.t - start, 1), "tap", (x, y)))
    g.key = lambda code: events.append((round(clock.t - start, 1), "key", code))

    def screen_now():
        now = clock.t - start
        name = [n for at, n in script if now >= at][-1]
        if name == "해상도":
            raise g.ResolutionError("1600x900")
        return name

    g.Bot.look = lambda self: (clock.sleep(0.3), screen_now())[1]
    g.read_screen = lambda name: STATES[name]
    g.find_breakthrough = lambda name: {"tap": BREAK_XY, "why": "test"} if name == "진행중" else None
    g.find_summon_close = lambda name: None
    bot = g.Bot(False)
    bot.mode = mode
    return bot, events, clock, start, logs


def run_for(bot, clock, start, until):
    while clock.t - start < until:
        clock.sleep(bot.run_once())


def taps(events, xy=None):
    return [(t, v) for t, k, v in events if k == "tap" and (xy is None or v == xy)]


# 1) 클리어 모드: 돌파 버튼이 보이는 화면을 읽은 뒤 업데이트 확인이 8초 걸림 → 그 사이 채팅창이 열림
bot, ev, clock, start, logs = setup([(0, "진행중"), (1, "모름")], mode="clear")
g.AUTO_UPDATE = True
bot.next_update_check = 0
g.updater.update_available = lambda: (clock.sleep(8), None)[1]
run_for(bot, clock, start, 30)
assert not taps(ev, BREAK_XY), f"업데이트 확인 뒤 지난 화면 좌표로 돌파를 누름 {ev}"
# 1-1) 업데이트 확인이 짧아도(2초) 그 사이 화면이 바뀌었으면 누르지 않음 (확인한 주기는 끝내고 새 화면부터 판정)
bot, ev, clock, start, logs = setup([(0, "진행중"), (0.5, "모름")], mode="clear")
g.AUTO_UPDATE = True
bot.next_update_check = 0
g.updater.update_available = lambda: (clock.sleep(2), None)[1]
run_for(bot, clock, start, 30)
assert not taps(ev, BREAK_XY), f"업데이트 확인 뒤 지난 화면 좌표로 돌파를 누름 {ev}"
g.AUTO_UPDATE = False
# 1-2) 업데이트 확인이 없으면 같은 화면에서 정상적으로 누름 (안전장치가 평소 동작을 막지 않음)
bot, ev, clock, start, logs = setup([(0, "진행중")], mode="clear")
run_for(bot, clock, start, 1)
assert taps(ev, BREAK_XY), ev
# 1-3) 판정이 늦어져 화면을 읽은 지 오래됨 → 누르지 않음
bot, ev, clock, start, logs = setup([(0, "진행중")], mode="clear")
g.read_screen = lambda name: (clock.sleep(g.FRAME_MAX_AGE_SEC + 1), STATES[name])[1]
bot.run_once()
assert not taps(ev), ev

# 2) 소환 후 복귀 중 해상도 변경 → 복귀 상태 유지 → 돌아오면 닫기 문구 탭 후 기본 화면에서 복귀 완료
bot, ev, clock, start, logs = setup([(0, "해상도"), (70, "닫기문구"), (100, "진행중")])
bot.exit_pending = True
run_for(bot, clock, start, 65)
assert bot.exit_pending, "해상도 오류가 복귀 상태를 지움"
assert not ev, f"해상도가 다른 동안 입력함 {ev}"
run_for(bot, clock, start, 130)
assert taps(ev, (450, 1400)), f"해상도가 돌아온 뒤 닫기 문구를 누르지 않음 {ev}"
assert not bot.exit_pending, "기본 화면으로 돌아왔는데 복귀 상태가 남음"

# 3) dry-run: 연속 ADB 오류에도 ADB 서버 재시작 0회 (일반 실행은 1회)
for dry, want in ((True, 0), (False, 1)):
    bot, ev, clock, start, logs = setup([(0, "진행중")])
    bot.dry = dry
    restarts = []
    g.restart_adb_server = lambda: restarts.append(1)
    g.emulator_running = lambda: True
    for _ in range(g.ADB_BACKOFF_AFTER - 1):
        bot.on_adb_fail(g.AdbError("test"))
    assert len(restarts) == want, (dry, restarts)

# 4) mode.txt 인코딩·값 문제
d = tempfile.mkdtemp()
g.MODE_FILE = os.path.join(d, "mode.txt")
bot, ev, clock, start, logs = setup([(0, "모름")])
g.read_mode_key = lambda: None
bot.mode = "clear"
with open(g.MODE_FILE, "wb") as f:
    f.write("이상".encode("cp949"))                   # UTF-8 로 읽을 수 없는 파일
bot.check_mode()
assert bot.mode == "clear", "읽을 수 없는 mode.txt 때문에 모드가 바뀜"
n = len(logs)
bot.check_mode()
assert len(logs) == n, "같은 mode.txt 문제를 반복해서 안내함"
with open(g.MODE_FILE, "w", encoding="utf-16") as f:  # 메모장 'UTF-16' 저장
    f.write("idle\n")
bot.check_mode()
assert bot.mode == "idle", "UTF-16 mode.txt 를 읽지 못함"
with open(g.MODE_FILE, "w", encoding="utf-8-sig") as f:   # 메모장 'UTF-8 (BOM)' 저장
    f.write("clear")
bot.check_mode()
assert bot.mode == "clear", "UTF-8 BOM mode.txt 를 읽지 못함"
with open(g.MODE_FILE, "w", encoding="utf-8") as f:
    f.write("이상한 값")
bot.check_mode()
assert bot.mode == "clear"
g.save_mode("idle")
assert g.read_mode_file() == ("idle", None)
with open(g.MODE_FILE, "wb") as f:
    f.write(b"\xff\xfe\x00\xd8")                      # 깨진 UTF-16
assert g.read_mode_file()[0] is None
bot.sleep(0.5)                                         # 루프 밖 대기 중 모드 확인도 예외 없이 지나감

# 5) 기기 선택
g.ADB = "adb"
g.SERIAL = ""
g._connect_default_ports = lambda: None
fatal_msgs = []


def fake_fatal(msg):
    fatal_msgs.append(msg)
    raise SystemExit(g.EXIT_CONFIG)


g.fatal = fake_fatal


def pick(devices, boot, focus):
    g._list_devices = lambda: list(devices)
    g._boot_id = lambda d: boot[d]
    g._game_focused = lambda d: d in focus
    fatal_msgs.clear()
    try:
        return g.pick_serial()
    except SystemExit:
        return None


# 같은 MuMu 가 두 이름으로 잡힘 + 둘 다 게임 → 하나로 합쳐 emulator- 쪽 선택
assert pick(["127.0.0.1:16384", "emulator-5554"], {"127.0.0.1:16384": "A", "emulator-5554": "A"},
            {"127.0.0.1:16384", "emulator-5554"}) == "emulator-5554"
# 실제 기기 두 대 모두 게임 → 자동 선택하지 않고 SERIAL 요구
assert pick(["emulator-5554", "emulator-5556"], {"emulator-5554": "A", "emulator-5556": "B"},
            {"emulator-5554", "emulator-5556"}) is None
assert fatal_msgs and "SERIAL" in fatal_msgs[0], fatal_msgs
# 게임이 열린 기기가 하나 → 그 기기 (먼저 조회된 기기가 아니어도)
assert pick(["emulator-5554", "emulator-5556"], {"emulator-5554": "A", "emulator-5556": "B"},
            {"emulator-5556"}) == "emulator-5556"
g.SERIAL = "emulator-9999"
assert g.pick_serial() == "emulator-9999"
g.SERIAL = ""

# 6) 핫딜 구매 버튼 경계 (실제 화면 판정 → 봇 입력까지)
for k, v in REAL.items():
    setattr(g, k, v)
BLUE = (235, 165, 40)     # BGR, OpenCV H≈101


def paste(s, name, x, y):
    t = g.T(name)
    s[y:y + t.shape[0], x:x + t.shape[1]] = t


def hotdeal(btn_y1, btn_y2):
    s = np.zeros((g.SCREEN_SIZE[1], g.SCREEN_SIZE[0], 3), np.uint8)
    s[:] = (30, 60, 100)
    paste(s, "hotdeal/hotdeal_word", 156, 653)
    paste(s, "hotdeal/support_package", 546, 653)
    paste(s, "hotdeal/timer_clock", 352, 713)
    cv2.rectangle(s, (337, btn_y1), (562, btn_y2), BLUE, -1)
    paste(s, "hotdeal/won_sign", 382, btn_y1 + 8)
    return s


def bot_taps_on(screen):
    bot, ev, clock, start, logs = setup([(0, "모름")])
    g.read_screen = REAL["read_screen"]
    g.Bot.look = lambda self: screen
    bot.run_once()
    return taps(ev)


normal = hotdeal(964, 1031)
assert g.read_screen(normal)[0] == "HOTDEAL"
assert bot_taps_on(normal) == [(0.0, g.HOTDEAL_CLOSE_TAP)], "평소 핫딜을 닫지 못함"
# 버튼이 아래로 늘어나 탐색 영역(y<1120) 밖 1175 까지 → 닫기 위치(y=1201)와 40px 안 → 누르지 않음
tall = hotdeal(1085, 1175)
st, info = g.read_screen(tall)
assert st == "HOTDEAL", st
assert info["btn"][3] >= 1170, f"탐색 영역 밖 버튼 아래쪽을 보지 못함 {info['btn']}"
assert bot_taps_on(tall) == [], "구매 버튼 근처를 누름"
# 버튼이 검사 영역 끝까지 이어져 경계를 알 수 없음 → 누르지 않음
huge = hotdeal(1085, g.SCREEN_SIZE[1] - 1)
st, info = g.read_screen(huge)
assert st == "HOTDEAL" and info["uncertain"], (st, info.get("uncertain"))
assert bot_taps_on(huge) == [], "경계를 모르는 구매 버튼이 있는데 누름"
print("ok")
