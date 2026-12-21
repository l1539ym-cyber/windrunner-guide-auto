"""설치·업데이트·재시작 계약 자가 점검: python test_updater.py
임시 폴더에 가짜 배포 ZIP 을 설치해서 확인한다 (인터넷·pip 없이, 실제 설치 폴더는 건드리지 않음).
  1) 부품 설치가 실패하면 기록하지 않음 → 같은 버전으로 다시 시작해도 설치를 다시 시도, 성공 후에만 실행
  2) 중단된 자동 업데이트 표시(.update_incomplete)가 있어도 재설치 후 오프라인 / AUTO_UPDATE=False 로 시작 가능
  3) 새 배포에서 빠진 파일은 지우고, 사용자가 직접 넣은 파일은 남김 (신규 설치와 같은 파일 구성)
  4) 같은 폴더에서 두 번째 실행은 잠금 때문에 시작하지 않음, 첫 실행이 끝나면 시작
  5) run.py: 같은 SHA 재실행에서 부품 설치를 이어서 시도
  6) (macOS·Linux) ZIP 의 실행 권한 유지 → 업데이트 후에도 run_guide.command 를 더블클릭으로 실행 가능
  7) (macOS) adb 내려받기: 실행 권한·폴더 안 링크 유지, 폴더 밖 경로·링크 거부, 실패하면 기존 것 그대로"""
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

import updater as u

HERE = os.path.dirname(os.path.abspath(__file__))
ORIG_BASE = u.BASE


def make_zip(sha, files, root=None, modes=None):
    """modes: 이름 → 유닉스 파일 모드 (예: 0o100755 실행 파일, 0o120777 심볼릭 링크). GitHub ZIP 과 같은 방식으로 기록"""
    buf = io.BytesIO()
    root = f"windrunner-guide-auto-{sha}/" if root is None else root
    with zipfile.ZipFile(buf, "w") as z:
        if root:
            z.writestr(root, "")
        for name, data in files.items():
            info = zipfile.ZipInfo(root + name)
            if modes and name in modes:
                info.create_system = 3
                info.external_attr = modes[name] << 16
            z.writestr(info, data)
    return buf.getvalue()


BASE_FILES = {
    "guide_auto.py": "print('guide')\n",
    "run.py": "print('run')\n",
    "updater.py": "print('updater')\n",
    "requirements.txt": "opencv-python\nnumpy\n",
}


def fresh_dir():
    d = tempfile.mkdtemp(prefix="wr_test_")
    u.set_base(d)
    return d


def files_in(d):
    out = set()
    for root, dirs, files in os.walk(d):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for f in files:
            if not f.startswith("."):
                out.add(os.path.relpath(os.path.join(root, f), d).replace("\\", "/"))
    return out


calls = {"pip": 0, "imports": 0}
pip_ok = {"v": True}
u._pip_install = lambda: (calls.__setitem__("pip", calls["pip"] + 1), pip_ok["v"])[1]
u._imports_ok = lambda: (calls.__setitem__("imports", calls["imports"] + 1), True)[1]
real_ensure_adb = u.ensure_adb
u.ensure_adb = lambda log=None: True           # macOS 에서도 점검 중에는 adb 를 내려받지 않음 (7번에서 따로 점검)
u.time.sleep = lambda s: None
quiet = lambda msg: None

try:
    # 1) 부품 설치 실패 → 기록 안 함 → 다시 시작하면 재시도 → 성공하면 기록, 그 뒤로는 pip 안 부름
    d = fresh_dir()
    u.apply_update("a" * 40, quiet, data=make_zip("a", BASE_FILES))
    pip_ok["v"] = False
    assert not u.ensure_deps(quiet), "pip 실패인데 준비 완료로 봄"
    assert not os.path.exists(u.DEPS_FILE)
    n = calls["pip"]
    pip_ok["v"] = True
    assert u.ensure_deps(quiet) and calls["pip"] == n + 1, "같은 버전 재시작에서 설치를 다시 시도하지 않음"
    n = calls["pip"]
    assert u.ensure_deps(quiet) and calls["pip"] == n, "준비된 부품을 매번 다시 설치함"
    with open(os.path.join(d, "requirements.txt"), "a", encoding="utf-8") as f:   # 새 버전이 부품을 바꿈
        f.write("something-new\n")
    assert u.ensure_deps(quiet) and calls["pip"] == n + 1, "requirements.txt 가 바뀌었는데 설치하지 않음"

    # 2) 중단된 업데이트 표시가 남은 폴더에 재설치 → 표시가 지워지고 오프라인 / 자동 업데이트 꺼짐에서도 시작 가능
    d = fresh_dir()
    u.apply_update("a" * 40, quiet, data=make_zip("a", BASE_FILES))
    with open(u.INCOMPLETE_FILE, "w") as f:
        f.write("b" * 40)
    zp = os.path.join(d, "..", os.path.basename(d) + ".zip")
    with open(zp, "wb") as f:
        f.write(make_zip("b", BASE_FILES))
    assert u.install(d, zp, "b" * 40, quiet) == 0
    os.remove(zp)
    assert not u.install_incomplete(), "재설치 후에도 중단 표시가 남음"
    assert u.local_version() == "b" * 40

    def offline(*a, **k):
        raise OSError("offline")
    real_remote = u.remote_info
    u.remote_info = offline
    assert u.check_and_update(quiet) == u.CURRENT, "재설치 후 오프라인에서 시작 못 함"
    u.remote_info = lambda: ("c" * 40, "msg", "2026-12-11")
    assert u.check_and_update(quiet, apply=False) == u.SKIPPED, "재설치 후 AUTO_UPDATE=False 에서 시작 못 함"
    u.remote_info = real_remote

    # 3) 빠진 파일 정리 / 사용자 파일 보존 / 신규 설치와 같은 구성
    v1 = {**BASE_FILES, "templates/close_text/old.png": b"old", "templates/close_text/keep.png": b"k",
          "templates/hud/chat/bubble.png": b"b"}
    v2 = {**BASE_FILES, "templates/close_text/keep.png": b"k2", "templates/close_text/new.png": b"n"}
    d = fresh_dir()
    u.apply_update("1" * 40, quiet, data=make_zip("1", v1))
    with open(os.path.join(d, "templates", "close_text", "mine.png"), "wb") as f:   # 사용자가 직접 넣은 템플릿
        f.write(b"mine")
    os.makedirs(os.path.join(d, "logs"))
    with open(os.path.join(d, "logs", "guide_20261211.log"), "w") as f:
        f.write("log")
    u.apply_update("2" * 40, quiet, data=make_zip("2", v2))
    have = files_in(d)
    assert "templates/close_text/old.png" not in have, "새 배포에서 빠진 템플릿이 남음"
    assert not os.path.exists(os.path.join(d, "templates", "hud")), "빈 폴더가 남음"
    assert "templates/close_text/mine.png" in have, "사용자 템플릿을 지움"
    assert "logs/guide_20261211.log" in have, "로그를 지움"
    clean = fresh_dir()
    u.apply_update("2" * 40, quiet, data=make_zip("2", v2))
    assert have - {"templates/close_text/mine.png", "logs/guide_20261211.log"} == files_in(clean), \
        "기존 설치 업그레이드와 신규 설치의 파일 구성이 다름"

    # 3-2) 교체 도중 실패 → 지운 파일까지 되돌림
    d = fresh_dir()
    u.apply_update("1" * 40, quiet, data=make_zip("1", v1))
    real_remove = os.remove

    def broken_remove(p):
        if p.endswith("old.png"):
            raise OSError("disk error")
        return real_remove(p)
    u.os.remove = broken_remove
    try:
        u.apply_update("2" * 40, quiet, data=make_zip("2", v2))
        raise AssertionError("실패해야 함")
    except u.UpdateError:
        pass
    finally:
        u.os.remove = real_remove
    assert u.local_version() == "1" * 40 and not u.install_incomplete()
    with open(os.path.join(d, "templates", "close_text", "keep.png"), "rb") as f:
        assert f.read() == b"k", "실패 후 이전 파일로 되돌리지 않음"
    assert "templates/close_text/new.png" not in files_in(d)

    # 4) 잠금: 다른 프로세스가 잡고 있으면 AlreadyRunning, 끝나면 잡을 수 있음
    d = fresh_dir()
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import sys, updater as u; u.set_base(sys.argv[1]); u.acquire_lock(); print('locked', flush=True); "
         "sys.stdin.read()", d],
        cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "locked"
    try:
        u.acquire_lock()
        raise AssertionError("두 번째 실행이 잠금을 잡음")
    except u.AlreadyRunning:
        pass
    zp = os.path.join(tempfile.gettempdir(), "wr_lock_test.zip")
    with open(zp, "wb") as f:
        f.write(make_zip("z", BASE_FILES))
    assert u.install(d, zp, "z" * 40, quiet) == 2, "실행 중인데 설치가 파일을 바꿈"
    assert u.local_version() is None
    holder.stdin.close()
    holder.wait(10)
    u.acquire_lock()
    u.release_lock()
    assert u.install(d, zp, "z" * 40, quiet) == 0
    os.remove(zp)

    # 5) run.py: 첫 실행 UPDATED + pip 실패 → 실행 안 함, 같은 SHA 로 다시 실행(CURRENT) → 설치 재시도 후 실행
    d = fresh_dir()
    u.apply_update("a" * 40, quiet, data=make_zip("a", BASE_FILES))
    import run
    u.auto_update_enabled = lambda: True
    u.check_and_update = lambda apply=True: u.UPDATED
    pip_ok["v"] = False
    assert run.update(False) is False, "부품 설치 실패인데 실행함"
    u.check_and_update = lambda apply=True: u.CURRENT
    pip_ok["v"] = True
    n = calls["pip"]
    assert run.update(False) is True and calls["pip"] == n + 1, "같은 SHA 재실행에서 설치를 건너뜀"
    u.check_and_update = lambda apply=True: u.BROKEN
    assert run.update(False) is False

    if os.name != "nt":
        # 6) 실행 권한: GitHub ZIP 에 실행 파일로 기록된 것만 실행 가능하게 설치 (업데이트로 바뀌어도 유지)
        files = {**BASE_FILES, "run_guide.command": "#!/bin/bash\necho hi\n"}
        modes = {"run_guide.command": 0o100755}
        d = fresh_dir()
        u.apply_update("e" * 40, quiet, data=make_zip("e", files, modes=modes))
        cmd = os.path.join(d, "run_guide.command")
        assert os.access(cmd, os.X_OK), "run_guide.command 실행 권한이 사라짐"
        assert not os.access(os.path.join(d, "run.py"), os.X_OK), "일반 파일에 실행 권한이 생김"
        files["run_guide.command"] = "#!/bin/bash\necho v2\n"
        u.apply_update("f" * 40, quiet, data=make_zip("f", files, modes=modes))
        assert os.access(cmd, os.X_OK), "업데이트 후 run_guide.command 실행 권한이 사라짐"

        # 7) adb 내려받기 (macOS 동작을 흉내: 가짜 platform-tools ZIP)
        adb_files = {"adb": "#!/bin/sh\nexit 0\n", "lib64/libx.dylib": "x", "lib64/link.dylib": "libx.dylib",
                     "NOTICE.txt": "n"}
        adb_modes = {"adb": 0o100755, "lib64/link.dylib": 0o120777}
        d = fresh_dir()
        z = zipfile.ZipFile(io.BytesIO(make_zip("", adb_files, root="platform-tools/", modes=adb_modes)))
        out = os.path.join(d, "pt")
        u._extract_dir(z, "platform-tools/", out)
        assert os.access(os.path.join(out, "adb"), os.X_OK), "adb 실행 권한이 사라짐"
        assert os.path.islink(os.path.join(out, "lib64", "link.dylib")), "폴더 안 링크를 만들지 않음"
        for bad_name, bad_mode, data in (("../evil", 0o100644, "x"),                # 폴더 밖 경로
                                         ("evil_link", 0o120777, "../../etc"),     # 폴더 밖을 가리키는 링크
                                         ("abs_link", 0o120777, "/etc/passwd")):   # 절대 경로 링크
            z = zipfile.ZipFile(io.BytesIO(make_zip("", {bad_name: data}, root="platform-tools/",
                                                    modes={bad_name: bad_mode})))
            try:
                u._extract_dir(z, "platform-tools/", os.path.join(d, "bad"))
                raise AssertionError(f"위험한 ZIP 항목을 풀었음: {bad_name}")
            except u.UpdateError:
                pass

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        downloads = []
        good_zip = make_zip("", adb_files, root="platform-tools/", modes=adb_modes)
        real_urlopen = u.urllib.request.urlopen
        real_is_mac = u.IS_MAC
        try:
            u.IS_MAC = True
            u.urllib.request.urlopen = lambda req, timeout=None: (downloads.append(req.full_url), Resp(good_zip))[1]
            d = fresh_dir()
            assert real_ensure_adb(quiet) and os.access(u.adb_path(), os.X_OK), "adb 를 준비하지 못함"
            assert real_ensure_adb(quiet) and len(downloads) == 1, "이미 있는 adb 를 다시 내려받음"
            assert not os.path.exists(os.path.join(d, u.ADB_DIR + ".tmp")), "임시 폴더가 남음"

            def offline_open(req, timeout=None):
                raise OSError("offline")
            u.urllib.request.urlopen = offline_open
            d = fresh_dir()
            assert not real_ensure_adb(quiet), "내려받기 실패인데 준비 완료로 봄"
            assert not os.path.exists(u.adb_path()) and not os.path.exists(os.path.join(d, u.ADB_DIR + ".tmp"))
            u.IS_MAC = False
            assert real_ensure_adb(quiet), "Windows·Linux 에서는 adb 를 내려받지 않아야 함 (할 일 없음 = True)"
        finally:
            u.urllib.request.urlopen = real_urlopen
            u.IS_MAC = real_is_mac
finally:
    u.set_base(ORIG_BASE)
print("ok")
