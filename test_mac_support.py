"""macOS (BlueStacks Air) 지원 자가 점검: python test_mac_support.py
실제 맥·BlueStacks 없이, 맥에서 불러온 것처럼 guide_auto.py 를 한 번 더 불러와서 확인한다.
  1) 맥 설정: adb 후보(자동으로 받는 .platform-tools/adb 가 먼저), BlueStacks 포트, 안내 문구
  2) 맥에서 adb 를 못 찾으면 내려받기를 시도하고, 그래도 없으면 EXIT_CONFIG 로 끝냄 (run.py 가 1분 뒤 다시)
  3) 맥에서는 최소화로 멈추지 않음, ADB 가 계속 안 되면 BlueStacks 안내
  4) (macOS·Linux) 터미널 키 입력: Enter 없이 C / I (한글 ㅊ / ㅑ 포함) 를 읽고, 끝나면 터미널 설정 복원"""
import importlib.util
import os
import stat
import sys
import tempfile

import guide_auto as g

HERE = os.path.dirname(os.path.abspath(__file__))


def load_as(platform_name):
    """sys.platform 이 platform_name 인 것처럼 guide_auto.py 를 새 모듈로 불러옴"""
    real = sys.platform
    sys.platform = platform_name
    try:
        spec = importlib.util.spec_from_file_location(f"guide_auto_{platform_name}", os.path.join(HERE, "guide_auto.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.platform = real
    return mod


mac = load_as("darwin")

# 1) 맥 설정
assert mac.IS_MAC and mac.EMULATOR == "BlueStacks"
assert mac.ADB_CANDIDATES[0] == os.path.join(HERE, ".platform-tools", "adb"), mac.ADB_CANDIDATES
assert "/opt/homebrew/bin/adb" in mac.ADB_CANDIDATES and mac.ADB_CANDIDATES[-1] == "adb"
assert mac.ADB_PORTS[0] == 5555, mac.ADB_PORTS
assert "BlueStacks" in mac.RESOLUTION_HELP and "900 x 1600" in mac.RESOLUTION_HELP
assert "ADB" in mac.ADB_HELP
assert g.IS_MAC == (sys.platform == "darwin")     # 원래 불러온 모듈은 실제 OS 기준

# 해상도 안내는 BlueStacks 기준
logs = []
mac.log = logs.append
mac.load_mode = lambda: "idle"
bot = mac.Bot(True)
bot.on_bad_resolution("1600x900")
assert "BlueStacks" in logs[-1] and "MuMu" not in logs[-1], logs[-1]

# 기기가 없을 때 안내
mac.ADB = "adb"
mac.SERIAL = ""
mac._connect_default_ports = lambda: None
mac._list_devices = lambda: []
try:
    mac.pick_serial()
    raise AssertionError("기기가 없는데 계속함")
except SystemExit as e:
    assert "BlueStacks" in str(e.code) and "ADB" in str(e.code), e.code

# 2) adb 를 못 찾음 → 내려받기 시도 → 실패하면 EXIT_CONFIG
mac.ADB_PATH = ""
mac.ADB_CANDIDATES = [os.path.join(tempfile.mkdtemp(), "no_adb")]
mac._bluestacks_adbs = lambda: []
tried = []
real_ensure_adb = mac.updater.ensure_adb
mac.updater.ensure_adb = lambda log=None: (tried.append(1), False)[1]
try:
    mac.find_adb()
    raise AssertionError("adb 가 없는데 계속함")
except SystemExit as e:
    assert e.code == mac.EXIT_CONFIG and tried, (e.code, tried)
if os.name != "nt":
    fake = os.path.join(tempfile.mkdtemp(), "adb")      # 실행되는 가짜 adb
    with open(fake, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)
    mac.ADB_CANDIDATES = [os.path.join(tempfile.mkdtemp(), "no_adb"), fake]
    assert mac.find_adb() == fake
    # 기본 후보가 모두 없으면 내려받은 adb 를 씀
    mac.ADB_CANDIDATES = [os.path.join(tempfile.mkdtemp(), "no_adb")]
    real_path = mac.updater.adb_path
    mac.updater.ensure_adb = lambda log=None: True
    mac.updater.adb_path = lambda: fake
    try:
        assert mac.find_adb() == fake
    finally:
        mac.updater.adb_path = real_path
mac.updater.ensure_adb = real_ensure_adb

# 3) 맥에서는 최소화 감지로 멈추지 않음 + ADB 가 계속 안 되면 BlueStacks 안내
assert mac.emulator_minimized() is False
assert mac.emulator_running() in (True, False, None)
for running, want in ((False, "꺼져 있음"), (True, "연결 안 됨")):
    mac.emulator_running = lambda: running
    mac.restart_adb_server = lambda: None
    bot = mac.Bot(True)
    logs.clear()
    for _ in range(mac.ADB_BACKOFF_AFTER):
        bot.on_adb_fail(mac.AdbError("test"))
    assert any("BlueStacks" in m and want in m for m in logs), logs

# 4) 터미널 키 입력: 자식 프로세스에 진짜 터미널(pty)을 붙여, 사용자가 터미널 창에서 키를 누르는 것처럼 점검
if os.name != "nt":
    import pty
    import select
    import termios
    import time
    import traceback

    def settings(fd):
        """터미널 설정. PENDIN 은 빼고 비교: macOS(BSD) 커널이 줄 단위 입력으로 돌아올 때 스스로 붙이는 표시"""
        a = termios.tcgetattr(fd)
        a[3] &= ~getattr(termios, "PENDIN", 0)
        return a

    def child():
        def wait_key():
            select.select([0], [], [], 5)

        def say(msg):
            os.write(1, (msg + "\n").encode("utf-8"))

        before = settings(0)
        k = g.TerminalKeys()
        assert k.enable(), "터미널인데 키 입력을 켜지 못함"
        lflag = termios.tcgetattr(0)[3]
        assert not lflag & termios.ECHO, "누른 글자가 화면에 찍힘"
        assert lflag & termios.ISIG, "Ctrl+C 가 꺼짐"
        say("STEP1")
        wait_key()
        got = k.read()
        assert got == "c", repr(got)
        assert k.read() == ""
        say("STEP2")                              # 한글 한 글자가 나뉘어 들어와도
        wait_key()
        got = k.read()
        assert got == "", repr(got)
        say("STEP3")
        wait_key()
        got = k.read()
        assert got == "ㅑ", repr(got)
        g._term_keys = k
        say("STEP4")
        wait_key()
        assert g.read_mode_key() == "clear"
        say("STEP5")                              # 마지막 키가 이김
        wait_key()
        assert g.read_mode_key() == "idle"
        assert g.read_mode_key() is None
        k.restore()
        after = settings(0)
        assert after == before, f"터미널 설정을 되돌리지 않음: {before} → {after}"
        say("PASS")

    pid, master = pty.fork()
    if pid == 0:
        try:
            child()
            code = 0
        except BaseException:
            os.write(1, ("FAIL " + traceback.format_exc()).encode("utf-8"))
            code = 1
        os._exit(code)

    buf = b""

    def expect(marker):
        global buf
        end_at = time.time() + 15
        while marker.encode() not in buf:
            if b"FAIL" in buf:
                break
            left = end_at - time.time()
            if left <= 0 or not select.select([master], [], [], left)[0]:
                break
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
        assert marker.encode() in buf, buf.decode("utf-8", "replace")
        buf = buf.split(marker.encode(), 1)[1]

    ch = "ㅑ".encode("utf-8")
    for marker, keys in (("STEP1", b"c"), ("STEP2", ch[:2]), ("STEP3", ch[2:]), ("STEP4", b"xC"),
                         ("STEP5", "ㅊㅑ".encode("utf-8"))):
        expect(marker)
        os.write(master, keys)
    expect("PASS")
    _, status = os.waitpid(pid, 0)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, status
    os.close(master)

    # 이 프로그램의 터미널이 아니거나(뒤에서 실행 등) 파이프면 아무것도 하지 않음
    m2, s2 = pty.openpty()
    assert not g.TerminalKeys().enable(s2)
    os.close(m2)
    os.close(s2)
    r, w = os.pipe()
    assert not g.TerminalKeys().enable(r)
    os.close(r)
    os.close(w)
print("ok")
