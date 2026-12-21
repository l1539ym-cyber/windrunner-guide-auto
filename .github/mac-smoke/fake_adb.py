#!/usr/bin/env python3
"""가짜 adb (맥 점검용). MuMu 없이 guide_auto.py 의 실제 ADB 호출 경로를 그대로 태운다.
- 받은 명령은 모두 $FAKE_ADB_DIR/calls.log 에 기록
- screencap 은 $FAKE_SCREENS (쉼표로 구분한 PNG 이름) 순서대로 돌려주고, 끝나면 마지막 화면을 계속 돌려줌
표준 라이브러리만 사용 (봇과 같은 파이썬이 아니어도 동작)."""
import os
import sys

D = os.environ["FAKE_ADB_DIR"]
args = sys.argv[1:]
with open(os.path.join(D, "calls.log"), "a", encoding="utf-8") as f:
    f.write(" ".join(args) + "\n")

if args[:1] == ["-s"]:
    args = args[2:]

if args[:1] == ["version"]:
    print("Android Debug Bridge version 1.0.41 (fake)")
elif args[:1] == ["devices"]:
    print("List of devices attached\nemulator-5554\tdevice\n")
elif args[:1] == ["connect"]:
    print(f"cannot connect to {args[1]}: Connection refused")
elif args[:1] in (["kill-server"], ["start-server"]):
    pass
elif args[:3] == ["exec-out", "screencap", "-p"]:
    names = os.environ["FAKE_SCREENS"].split(",")
    cnt_file = os.path.join(D, "screencap.count")
    n = int(open(cnt_file).read()) if os.path.exists(cnt_file) else 0
    open(cnt_file, "w").write(str(n + 1))
    with open(os.path.join(D, names[min(n, len(names) - 1)] + ".png"), "rb") as f:
        sys.stdout.buffer.write(f.read())
elif args[:1] == ["shell"]:
    cmd = " ".join(args[1:])
    if "boot_id" in cmd:
        print("fake-boot-id-0001")
    elif "mCurrentFocus" in cmd:
        print("  mCurrentFocus=Window{1a2b u0 net.lightcon.windidle/com.unity3d.player.UnityPlayerActivity}")
    # input tap / keyevent / monkey: 기록만
else:
    print(f"fake adb: unknown command {args}", file=sys.stderr)
    sys.exit(1)
