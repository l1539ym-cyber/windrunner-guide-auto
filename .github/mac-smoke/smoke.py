"""맥 실행 점검: python .github/mac-smoke/smoke.py <작업폴더> [<설치폴더>]
1) 템플릿으로 가짜 게임 화면(패배 창, 기본 화면)을 만들고
2) 가짜 adb 를 user_settings.py 의 ADB_PATH 로 지정하고 run.py 를 실제로 45초 실행한 뒤
   (설치폴더를 주면 install.sh 로 설치한 그 폴더에서, 사용자처럼 run_guide.command 로 실행)
3) 로그에 오류가 없는지, 패배 창에서 '재도전'을 실제로 눌렀는지 확인한다."""
import glob
import os
import signal
import stat
import subprocess
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.abspath(sys.argv[1])
INSTALLED = len(sys.argv) > 2                  # install.sh 로 설치한 폴더 → run_guide.command 로 실행
REPO = os.path.abspath(sys.argv[2]) if INSTALLED else os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO)
import guide_auto as g  # noqa: E402

os.makedirs(WORK, exist_ok=True)


# ---- 1) 가짜 화면 (test_summon_defeat.py 와 같은 방식) ----
def blank():
    s = np.zeros((g.SCREEN_SIZE[1], g.SCREEN_SIZE[0], 3), np.uint8)
    s[:] = (0, 61, 102)
    return s


def paste(s, name, x, y):
    t = g.T(name)
    s[y:y + t.shape[0], x:x + t.shape[1]] = t
    return s


def base_screen():
    s = blank()
    for k, (x1, y1, _, _) in g.HUD.items():
        paste(s, "hud/" + k, x1 + 20, y1 + 20)
    t = g.T("hud/chat/bubble")
    x, y = g.CHAT_ROI[0] + 28, g.CHAT_ROI[1] + 29
    white = g.white_mask(t) > 0
    s[y:y + t.shape[0], x:x + t.shape[1]][white] = t[white]
    return s


defeat = paste(paste(blank(), "defeat_title", 350, 600), "defeat_retry_btn", 520, 1130)
base = base_screen()
st_d, info_d = g.read_screen(defeat)
st_b, _ = g.read_screen(base)
print(f"가짜 화면 판정: 패배 창 → {st_d} {info_d}, 기본 화면 → {st_b}")
assert st_d == "DEFEAT", st_d
cv2.imwrite(os.path.join(WORK, "defeat.png"), defeat)
cv2.imwrite(os.path.join(WORK, "base.png"), base)
retry_xy = info_d["tap"]

# ---- 2) 가짜 adb 를 PATH 맨 앞에 ----
bin_dir = os.path.join(WORK, "bin")
os.makedirs(bin_dir, exist_ok=True)
adb = os.path.join(bin_dir, "adb")
with open(os.path.join(HERE, "fake_adb.py"), encoding="utf-8") as f:
    body = f.read().split("\n", 1)[1]
with open(adb, "w", encoding="utf-8") as f:     # 이 점검을 돌리는 파이썬으로 실행 (맥 기본 python3 가 없어도 됨)
    f.write(f"#!{sys.executable}\n" + body)
os.chmod(adb, os.stat(adb).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
for f in ("calls.log", "screencap.count"):
    if os.path.exists(os.path.join(WORK, f)):
        os.remove(os.path.join(WORK, f))

with open(os.path.join(REPO, "user_settings.py"), "w", encoding="utf-8") as f:
    f.write("AUTO_UPDATE = False\n")          # 점검 중 GitHub 에서 main 을 받아 덮어쓰지 않게
    f.write(f"ADB_PATH = {adb!r}\n")          # 설치 때 받은 진짜 adb(.platform-tools) 대신 가짜 adb
for f in glob.glob(os.path.join(REPO, "logs", "guide_*.log")):
    os.remove(f)

env = {**os.environ,
       "PATH": bin_dir + os.pathsep + os.environ["PATH"],
       "FAKE_ADB_DIR": WORK,
       "FAKE_SCREENS": ",".join(["defeat"] * 4 + ["base"]),
       "PYTHONUNBUFFERED": "1"}
cmd = [os.path.join(REPO, "run_guide.command")] if INSTALLED else [sys.executable, "run.py"]
print(f"\n{os.path.basename(cmd[-1])} 실행 (45초) - adb = {adb}", flush=True)
p = subprocess.Popen(cmd, cwd=REPO, env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
time.sleep(45)
os.killpg(p.pid, signal.SIGINT)                # 콘솔에서 Ctrl+C 와 같음 (run.py 와 guide_auto.py 모두)
try:
    out = p.communicate(timeout=20)[0].decode("utf-8", "replace")
except subprocess.TimeoutExpired:
    os.killpg(p.pid, signal.SIGKILL)
    out = p.communicate()[0].decode("utf-8", "replace")
print("---- 검은 창 출력 ----\n" + out)

# ---- 3) 확인 ----
logs = "".join(open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(REPO, "logs", "guide_*.log")))
calls_f = os.path.join(WORK, "calls.log")
calls = open(calls_f, encoding="utf-8").read() if os.path.exists(calls_f) else ""
print("---- 로그 파일 ----\n" + logs)
print("---- 가짜 adb 가 받은 명령 ----\n" + calls)

problems = []
if "시작 - 기기 emulator-5554" not in logs:
    problems.append("봇이 기기를 잡고 시작하지 못함")
if "Traceback" in out or "Traceback" in logs:
    problems.append("파이썬 오류(Traceback) 발생")
if "screencap" not in calls:
    problems.append("화면 캡처를 한 번도 안 함")
want = f"shell input tap {retry_xy[0]} {retry_xy[1]}"
if want not in calls:
    problems.append(f"패배 창에서 재도전({want})을 누르지 않음")
if "자동 재시작" in out:
    problems.append("봇이 오류로 멈춰 run.py 가 다시 시작함")
print("\n결과:", "통과" if not problems else "실패 - " + " / ".join(problems))
sys.exit(1 if problems else 0)
