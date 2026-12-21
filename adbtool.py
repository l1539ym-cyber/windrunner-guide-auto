"""ADB 수동 도구 (Windows MuMu Player / macOS BlueStacks Air): 화면 캡처 / 탭 / 스와이프 / 뒤로

CLI usage:
    python adbtool.py cap [out.png]
    python adbtool.py tap X Y
    python adbtool.py swipe X1 Y1 X2 Y2 [ms]
    python adbtool.py back

adb 와 대상 기기는 guide_auto.py 와 같은 방법으로 찾는다 (user_settings.py 의 ADB_PATH / SERIAL 도 적용).
"""
import sys

import cv2

import guide_auto as ga


def _ready():
    if ga.DEV is None:
        ga.init_adb()


def adb(*args, binary=False):
    _ready()
    out = ga.adb(*args)
    return out if binary else out.decode("utf-8", "ignore")


def screencap():
    """Return current screen as a BGR numpy image (해상도 검사 없음)."""
    _ready()
    return ga.screencap(check_size=False)


def tap(x, y):
    adb("shell", "input", "tap", str(int(x)), str(int(y)))


def swipe(x1, y1, x2, y2, ms=300):
    adb("shell", "input", "swipe", *map(str, map(int, (x1, y1, x2, y2, ms))))


def back():
    adb("shell", "input", "keyevent", "4")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "cap":
        cv2.imwrite(sys.argv[2] if len(sys.argv) > 2 else "screen.png", screencap())
    elif cmd == "tap":
        tap(*sys.argv[2:4])
    elif cmd == "swipe":
        swipe(*sys.argv[2:])
    elif cmd == "back":
        back()
