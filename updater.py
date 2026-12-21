"""자동 업데이트 · 설치 · 실행 준비 상태

GitHub 저장소의 최신 커밋과 설치된 버전(.version 파일)을 비교해서,
새 버전이 있으면 ZIP 으로 내려받아 프로그램 파일을 덮어쓴다 (Git 불필요).

  python updater.py            # 확인 후 새 버전이 있으면 업데이트 (+ 필요한 부품 확인)
  python updater.py --check    # 확인만
  python updater.py --install --target 폴더 --zip 파일 --sha 커밋
                               # install.ps1 이 부름: 내려받은 ZIP 으로 설치/재설치 (자동 업데이트와 같은 절차)

- logs/, user_settings.py, mode.txt, .version 등 사용자 파일은 건드리지 않는다.
- .git 폴더가 있는 개발용 폴더에서는 자동 업데이트하지 않는다 (수정 중인 코드 보호).
- 업데이트는 ① 임시 폴더에 전부 풀고 검사 → ② 기존 파일 백업 → ③ 교체 순서로 진행하며,
  교체 중 실패하면 백업으로 전부 되돌린다. 되돌리기도 실패하면 .update_incomplete 표시를 남겨
  run.py 가 프로그램을 실행하지 않게 한다 (신·구 버전 파일이 섞인 상태로 실행 방지).
- 이전 배포에 있었고 새 배포에서 빠진 파일(.manifest 로 기록)은 지운다. 사용자가 직접 넣은 파일은 남긴다.
- 필요한 부품(pip) 준비가 끝나면 .deps_ok 에 기록한다. 기록이 없거나 requirements.txt 가 바뀌었으면
  다음 실행에서 다시 설치한다 (설치가 한 번 실패해도 같은 버전으로 다시 시작하면 이어서 시도).
- 같은 폴더에서 두 개가 동시에 실행되지 않게 .run.lock 을 잠근다 (run.py / guide_auto.py / 설치·업데이트 공통).
- macOS: 실행 파일 권한(run_guide.command 등)을 ZIP 에서 그대로 살리고, adb(Android platform-tools)가 없으면
  .platform-tools 폴더에 내려받는다. Python 은 install.sh 가 .python 폴더에 설치한다 (둘 다 업데이트가 건드리지 않음).
"""
import hashlib
import io
import json
import os
import posixpath
import py_compile
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

REPO = "l1539ym-cyber/windrunner-guide-auto"
BRANCH = "main"
UA = {"User-Agent": "windrunner-guide-auto-updater"}
REQUIRED_FILES = ("guide_auto.py", "run.py", "updater.py", "requirements.txt")
IMPORT_CHECK = "import cv2, numpy"
LOCK_ENV = "WINDRUNNER_LOCK_HELD"    # run.py 가 잠금을 잡고 자식(guide_auto.py)을 띄울 때 설정
IS_MAC = sys.platform == "darwin"
LAUNCHER = "run_guide.command" if IS_MAC else "run_guide.bat"     # 사용자가 더블클릭하는 실행 파일
ADB_ZIP_URL = "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip"   # macOS 용 adb
ADB_DIR = ".platform-tools"

KEEP = {"logs", "user_settings.py", "mode.txt", ".version", "__pycache__", ".git",
        ".update_incomplete", ".update_stage", ".update_backup", ".manifest", ".deps_ok",
        ".run.lock", ".python", ADB_DIR, ADB_DIR + ".tmp"}   # 덮어쓰거나 지우지 않을 것 (소문자로 비교)


def set_base(path):
    """설치 폴더 지정 (기본: 이 파일이 있는 폴더). install.ps1 은 임시 폴더의 updater.py 로 다른 폴더에 설치한다"""
    global BASE, VERSION_FILE, INCOMPLETE_FILE, STAGE_DIR, BACKUP_DIR, MANIFEST_FILE, DEPS_FILE, LOCK_FILE
    BASE = os.path.abspath(path)
    VERSION_FILE = os.path.join(BASE, ".version")
    INCOMPLETE_FILE = os.path.join(BASE, ".update_incomplete")
    STAGE_DIR = os.path.join(BASE, ".update_stage")
    BACKUP_DIR = os.path.join(BASE, ".update_backup")
    MANIFEST_FILE = os.path.join(BASE, ".manifest")
    DEPS_FILE = os.path.join(BASE, ".deps_ok")
    LOCK_FILE = os.path.join(BASE, ".run.lock")


set_base(os.path.dirname(os.path.abspath(__file__)))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


class UpdateError(RuntimeError):
    """업데이트 실패 (기존 버전은 그대로 / 또는 되돌림 완료)"""


class BrokenInstall(RuntimeError):
    """업데이트 실패 후 되돌리기도 실패 → 설치 상태를 믿을 수 없음"""


class AlreadyRunning(RuntimeError):
    """같은 폴더에서 이미 실행 중 (또는 설치·업데이트 중)"""


def _say(msg):
    print(msg, flush=True)


def _write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip() or None
    except (OSError, UnicodeDecodeError):
        return None


# ----------------------------- 실행 잠금 -----------------------------
_lock_fh = None


def acquire_lock():
    """설치 폴더 잠금. 이미 다른 프로세스가 잡고 있으면 AlreadyRunning.
    프로세스가 끝나면(창을 닫거나 강제 종료돼도) 운영체제가 잠금을 풀어 준다."""
    global _lock_fh
    if _lock_fh is not None:
        return
    os.makedirs(BASE, exist_ok=True)
    try:
        f = open(LOCK_FILE, "a+b")
    except OSError as e:
        raise AlreadyRunning(f"잠금 파일을 열 수 없음 ({e})")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise AlreadyRunning(BASE)
    _lock_fh = f


def release_lock():
    global _lock_fh
    if _lock_fh is None:
        return
    try:
        if os.name == "nt":
            import msvcrt
            _lock_fh.seek(0)
            msvcrt.locking(_lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    _lock_fh.close()
    _lock_fh = None


ALREADY_RUNNING_MSG = ("이 폴더의 자동화가 이미 실행 중입니다 (또는 설치·업데이트 중). "
                       "같은 화면을 두 프로그램이 동시에 누르지 않도록 시작하지 않습니다.\n"
                       "  이미 열려 있는 검은 창을 사용하거나, 그 창을 닫은 뒤 다시 실행하세요.")


# ----------------------------- 설정 / 버전 -----------------------------
def install_incomplete():
    """지난 업데이트가 중간에 끊겨 파일이 섞였을 수 있으면 True"""
    return os.path.exists(INCOMPLETE_FILE)


def auto_update_enabled():
    """user_settings.py 의 AUTO_UPDATE (없으면 True). guide_auto.py 와 같은 설정을 run.py 에서도 사용"""
    path = os.path.join(BASE, "user_settings.py")
    if not os.path.exists(path):
        return True
    try:
        return bool(runpy.run_path(path).get("AUTO_UPDATE", True))
    except Exception as e:
        print(f"[업데이트] user_settings.py 를 읽지 못함 ({e}) - 기본값(자동 업데이트 켬) 사용", flush=True)
        return True


def is_dev_folder():
    return os.path.isdir(os.path.join(BASE, ".git"))


def local_version():
    return _read(VERSION_FILE)


def remote_info(timeout=10):
    """GitHub 최신 커밋 → (sha, 커밋 메시지 첫 줄, 날짜)"""
    url = f"https://api.github.com/repos/{REPO}/commits/{BRANCH}"
    req = urllib.request.Request(url, headers={**UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    msg = d["commit"]["message"].splitlines()[0]
    return d["sha"], msg, d["commit"]["committer"]["date"]


def update_available():
    """새 버전이 있으면 (sha, 메시지, 날짜), 없거나 확인 실패면 None"""
    if is_dev_folder():
        return None
    try:
        sha, msg, date = remote_info()
    except Exception:
        return None
    return (sha, msg, date) if sha != local_version() else None


# ----------------------------- 필요한 부품 (pip) -----------------------------
def _deps_key():
    """requirements.txt 내용 + 이 Python → 이 값이 .deps_ok 와 같으면 부품 준비 완료"""
    h = hashlib.sha256()
    try:
        with open(os.path.join(BASE, "requirements.txt"), "rb") as f:
            h.update(f.read())
    except OSError:
        h.update(b"(no requirements.txt)")
    h.update(os.path.normcase(os.path.abspath(sys.executable)).encode("utf-8", "ignore"))
    h.update(sys.version.encode())
    return h.hexdigest()


def _pip_install():
    """True = 성공. 이미 맞는 버전이 설치돼 있으면 pip 는 인터넷 없이도 성공한다.
    --only-binary: 이 컴퓨터용 완성본(wheel)만 받는다. 최신 opencv-python 이 새 macOS 용 wheel 만 있을 때
    소스에서 직접 빌드(오래 걸리고 실패)하지 않고, 이 컴퓨터에서 쓸 수 있는 이전 버전을 받게 한다."""
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                        "--only-binary=:all:", "-r", os.path.join(BASE, "requirements.txt")])
    return r.returncode == 0


def _imports_ok():
    return subprocess.run([sys.executable, "-c", IMPORT_CHECK]).returncode == 0


def deps_ready():
    """지난번 부품 준비가 끝났고 (requirements.txt 그대로) 지금도 불러와지면 True"""
    return _read(DEPS_FILE) == _deps_key() and _imports_ok()


def ensure_deps(log=_say, tries=2, wait=5):
    """필요한 부품 준비. 이미 준비돼 있으면 바로 True. 아니면 pip 설치 → 불러오기 확인 → .deps_ok 기록.
    실패하면 기록하지 않으므로 다음 실행 때 다시 시도한다."""
    key = _deps_key()
    if _read(DEPS_FILE) == key:
        if _imports_ok():
            return True
        log("[부품] 설치 기록은 있지만 불러오기 실패 - 다시 설치합니다")
    try:
        os.remove(DEPS_FILE)
    except OSError:
        pass
    for i in range(tries):
        if not _pip_install():
            log("[부품] 부품 설치(pip) 실패")
        elif not _imports_ok():
            log(f"[부품] 부품 설치는 끝났지만 불러오기({IMPORT_CHECK}) 실패")
        else:
            _write_atomic(DEPS_FILE, key)
            return True
        if i + 1 < tries:
            log(f"[부품] {wait}초 후 부품 설치를 다시 시도합니다...")
            time.sleep(wait)
    return False


# ----------------------------- adb (macOS) -----------------------------
def adb_path():
    """macOS 에서 이 프로그램이 내려받아 쓰는 adb 위치"""
    return os.path.join(BASE, ADB_DIR, "adb")


def _runs(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=15).returncode == 0
    except Exception:
        return False


def _extract_dir(z, prefix, dest):
    """ZIP 안의 prefix 폴더를 dest 에 풀기 (실행 권한·폴더 안을 가리키는 링크 유지, 밖으로 나가는 경로는 거부)"""
    base = os.path.realpath(dest)
    for info in z.infolist():
        name = info.filename
        if not name.startswith(prefix) or name.endswith("/"):
            continue
        parts = _safe_parts(name[len(prefix):], name)
        out = os.path.join(dest, *parts)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            target = z.read(info).decode("utf-8")
            resolved = os.path.realpath(os.path.join(os.path.dirname(out), target))
            if os.path.isabs(target) or os.path.commonpath([resolved, base]) != base:
                raise UpdateError(f"폴더 밖을 가리키는 링크: {name!r}")
            os.symlink(target, out)
            continue
        with z.open(info) as src, open(out, "wb") as f:
            shutil.copyfileobj(src, f)
        if mode & 0o111:
            os.chmod(out, 0o755)


def ensure_adb(log=_say):
    """macOS: adb(Android platform-tools)를 설치 폴더의 .platform-tools 에 준비. 그 밖의 OS 는 할 일 없음(True).
    이미 있으면 바로 True. 내려받기·확인에 실패하면 False (기존 것은 그대로, 다음 실행 때 다시 시도)"""
    if not IS_MAC:
        return True
    if _runs([adb_path(), "version"]):
        return True
    final = os.path.join(BASE, ADB_DIR)
    tmp = final + ".tmp"
    log("[부품] adb (Android platform-tools) 내려받는 중... (약 10MB)")
    try:
        shutil.rmtree(tmp, ignore_errors=True)
        req = urllib.request.Request(ADB_ZIP_URL, headers=UA)
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            os.makedirs(tmp)
            _extract_dir(z, "platform-tools/", tmp)
        if not _runs([os.path.join(tmp, "adb"), "version"]):
            raise UpdateError("내려받은 adb 가 실행되지 않음")
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
    except Exception as e:
        log(f"[부품] adb 내려받기 실패 (인터넷 연결 확인, 다음 실행 때 다시 시도): {e}")
        shutil.rmtree(tmp, ignore_errors=True)
        return False
    log("[부품] adb 준비 완료")
    return True


# ----------------------------- 파일 교체 -----------------------------
def safe_rel(name, root):
    """ZIP 항목 이름 → 설치 폴더 기준 상대 경로 조각들. 폴더 밖으로 나가는 경로면 UpdateError"""
    if not name.startswith(root):
        raise UpdateError(f"예상하지 못한 ZIP 항목: {name!r}")
    return _safe_parts(name[len(root):], name)


def _safe_parts(rel, shown=None):
    shown = rel if shown is None else shown
    if "\\" in rel or ":" in rel or rel.startswith("/") or "\0" in rel:
        raise UpdateError(f"허용하지 않는 경로: {shown!r}")
    norm = posixpath.normpath(rel)
    parts = norm.split("/")
    if norm in (".", "") or norm.startswith("../") or norm == ".." or any(p in ("", ".", "..") for p in parts):
        raise UpdateError(f"설치 폴더 밖을 가리키는 경로: {shown!r}")
    dst = os.path.realpath(os.path.join(BASE, *parts))
    base = os.path.realpath(BASE)
    if os.path.commonpath([dst, base]) != base or dst == base:
        raise UpdateError(f"설치 폴더 밖을 가리키는 경로: {shown!r}")
    return parts


def _download(sha):
    url = f"https://github.com/{REPO}/archive/{sha}.zip"
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _stage(data, stage):
    """ZIP 을 stage 폴더에 전부 풀고 검사 → 교체할 상대 경로 목록"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if not names:
            raise UpdateError("내려받은 ZIP 이 비어 있음")
        root = names[0].split("/")[0] + "/"          # windrunner-guide-auto-<sha>/
        rels = []
        for n in names:
            if n == root or n.endswith("/"):
                if n != root:
                    safe_rel(n, root)
                continue
            parts = safe_rel(n, root)
            if parts[0].lower() in KEEP:
                continue
            dst = os.path.join(stage, *parts)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with z.open(n) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out)
            if os.name != "nt" and (z.getinfo(n).external_attr >> 16) & 0o111:
                os.chmod(dst, 0o755)                  # 더블클릭 실행 파일(run_guide.command 등)의 실행 권한 유지
            rels.append(parts)
    names = {"/".join(p) for p in rels}
    for need in REQUIRED_FILES:
        if need not in names:
            raise UpdateError(f"내려받은 파일이 올바르지 않음 ({need} 없음)")
    for parts in rels:                                # 문법 오류가 있는 코드는 설치하지 않음
        if parts[-1].endswith(".py"):
            try:
                py_compile.compile(os.path.join(stage, *parts), cfile=os.path.join(tempfile.gettempdir(),
                                   "windrunner_check.pyc"), doraise=True)
            except py_compile.PyCompileError as e:
                raise UpdateError(f"내려받은 코드 검사 실패: {'/'.join(parts)}: {e.msg}")
    return rels


def read_manifest():
    """지난 배포가 설치한 파일 목록 (없으면 빈 집합 = 아무것도 지우지 않음)"""
    text = _read(MANIFEST_FILE)
    return {l.strip() for l in text.splitlines() if l.strip()} if text else set()


def _stale_files(new_rels):
    """이전 배포에 있었고 새 배포에서 빠진 파일 (지울 대상). 사용자 파일·이상한 경로는 제외"""
    new = {"/".join(p) for p in new_rels}
    out = []
    for rel in sorted(read_manifest() - new):
        try:
            parts = _safe_parts(rel)
        except UpdateError:
            continue
        if parts[0].lower() in KEEP:
            continue
        if os.path.isfile(os.path.join(BASE, *parts)):
            out.append(parts)
    return out


def _swap(rels, stage, backup, removes=()):
    """기존 파일을 백업하고 새 파일로 교체 + 빠진 파일 삭제. 실패하면 되돌림"""
    done = []        # (dst, 백업 경로 또는 None=새로 생긴 파일)
    try:
        for parts in rels:
            dst = os.path.join(BASE, *parts)
            bak = None
            if os.path.exists(dst):
                bak = os.path.join(backup, *parts)
                os.makedirs(os.path.dirname(bak), exist_ok=True)
                shutil.copy2(dst, bak)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.replace(os.path.join(stage, *parts), dst)
            done.append((dst, bak))
        for parts in removes:
            dst = os.path.join(BASE, *parts)
            bak = os.path.join(backup, *parts)
            os.makedirs(os.path.dirname(bak), exist_ok=True)
            shutil.copy2(dst, bak)
            os.remove(dst)
            done.append((dst, bak))
    except Exception as e:
        problems = []
        for dst, bak in reversed(done):
            try:
                if bak:
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    tmp = dst + ".restore"
                    shutil.copy2(bak, tmp)
                    os.replace(tmp, dst)
                else:
                    os.remove(dst)
            except Exception as e2:
                problems.append(f"{dst}: {e2}")
        if problems:
            raise BrokenInstall(f"교체 실패({e}) 후 되돌리기도 실패: " + "; ".join(problems))
        raise UpdateError(f"파일 교체 실패 - 이전 버전으로 되돌림: {e}")
    for parts in removes:                       # 비게 된 폴더 정리 (실패해도 무관)
        d = os.path.dirname(os.path.join(BASE, *parts))
        while os.path.normcase(d) != os.path.normcase(BASE):
            try:
                os.rmdir(d)
            except OSError:
                break
            d = os.path.dirname(d)


def apply_update(sha, log=_say, data=None):
    """해당 커밋의 ZIP 을 받아(data 가 있으면 그것으로) 프로그램 파일을 교체. 성공하면 True.
    실패하면 UpdateError (이전 버전 그대로) 또는 BrokenInstall (파일이 섞였을 수 있음).
    성공하면 이전에 남은 .update_incomplete 표시도 지운다 (모든 파일이 이 버전으로 맞춰졌으므로)."""
    if data is None:
        data = _download(sha)
    for d in (STAGE_DIR, BACKUP_DIR):
        shutil.rmtree(d, ignore_errors=True)
    try:
        os.makedirs(STAGE_DIR)
        rels = _stage(data, STAGE_DIR)
        removes = _stale_files(rels)
        had_incomplete = install_incomplete()
        _write_atomic(INCOMPLETE_FILE, sha)                          # 교체 중 꺼져도 알 수 있게
        try:
            _swap(rels, STAGE_DIR, BACKUP_DIR, removes)
        except UpdateError:
            if not had_incomplete:
                os.remove(INCOMPLETE_FILE)                             # 되돌리기 성공 = 이전 버전 정상
            raise
        if removes:
            log(f"[업데이트] 새 버전에서 빠진 파일 {len(removes)}개 정리: "
                + ", ".join("/".join(p) for p in removes[:5]) + (" ..." if len(removes) > 5 else ""))
        _write_atomic(MANIFEST_FILE, "\n".join(sorted("/".join(p) for p in rels)) + "\n")
        _write_atomic(VERSION_FILE, sha)
        os.remove(INCOMPLETE_FILE)
    finally:
        for d in (STAGE_DIR, BACKUP_DIR):
            shutil.rmtree(d, ignore_errors=True)
    return True


UPDATED, CURRENT, SKIPPED, FAILED, BROKEN = "updated", "current", "skipped", "failed", "broken"


def check_and_update(log=_say, apply=True):
    """새 버전이 있으면 업데이트 (apply=False 면 확인만).
    반환: UPDATED / CURRENT(최신 또는 확인 불가) / SKIPPED(새 버전 있지만 적용 안 함) /
          FAILED(실패, 이전 버전 그대로) / BROKEN(파일이 섞였을 수 있음 → 실행하면 안 됨)
    부품(pip) 준비는 여기서 하지 않는다 → ensure_deps()"""
    if is_dev_folder():
        log("[업데이트] 개발용 폴더(.git 있음) - 자동 업데이트 안 함")
        return CURRENT
    try:
        sha, msg, date = remote_info()
    except Exception as e:
        log(f"[업데이트] 최신 버전 확인 실패 (인터넷 연결 확인) - 지금 버전으로 실행: {e}")
        return BROKEN if install_incomplete() else CURRENT
    cur = local_version()
    if sha == cur and not install_incomplete():
        log(f"[업데이트] 최신 버전입니다 ({sha[:7]})")
        return CURRENT
    log(f"[업데이트] 새 버전 발견: {cur[:7] if cur else '알 수 없음'} → {sha[:7]}  \"{msg}\" ({date[:10]})")
    if not apply:
        log("[업데이트] 자동 업데이트가 꺼져 있어 적용하지 않음 (user_settings.py 의 AUTO_UPDATE)")
        return BROKEN if install_incomplete() else SKIPPED
    try:
        apply_update(sha, log)
    except BrokenInstall as e:
        log(f"[업데이트] 업데이트 실패, 이전 버전으로 되돌리지도 못함: {e}")
        return BROKEN
    except Exception as e:
        log(f"[업데이트] 업데이트 실패 - 이전 버전 그대로 실행: {e}")
        return BROKEN if install_incomplete() else FAILED
    log("[업데이트] 업데이트 완료")
    return UPDATED


def install(target, zip_path, sha, log=_say):
    """install.ps1 용: 내려받은 ZIP 으로 target 폴더에 설치/재설치.
    자동 업데이트와 같은 절차(검사 → 백업 → 교체 → 빠진 파일 정리 → 버전 기록)를 쓰고,
    부품까지 준비되면 0. 실행 중인 자동화가 있으면 건드리지 않고 2."""
    set_base(target)
    if is_dev_folder():
        log(f"설치 실패: {BASE} 는 개발용 폴더(.git 있음)라 덮어쓰지 않습니다.")
        return 1
    try:
        acquire_lock()
    except AlreadyRunning:
        log("설치 실패: " + ALREADY_RUNNING_MSG)
        return 2
    try:
        with open(zip_path, "rb") as f:
            data = f.read()
        try:
            apply_update(sha, log, data=data)
        except BrokenInstall as e:
            log(f"설치 실패 (파일이 섞였을 수 있음 - 다시 설치하세요): {e}")
            return 1
        except Exception as e:
            log(f"설치 실패 (이전 파일 그대로): {e}")
            return 1
        log(f"프로그램 파일 설치 완료 ({sha[:7]})")
        if not ensure_deps(log):
            log("부품(opencv-python, numpy) 설치 실패 - 인터넷 연결을 확인하세요. "
                f"{LAUNCHER} 을 실행하면 다시 시도합니다.")
            return 3
        if not ensure_adb(log):                    # 실패해도 설치는 끝남 (실행할 때 다시 내려받기 시도)
            log(f"adb 는 {LAUNCHER} 을 실행할 때 다시 내려받습니다.")
        return 0
    finally:
        release_lock()


def _arg(name):
    a = sys.argv[1:]
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else None


if __name__ == "__main__":
    if "--install" in sys.argv:
        target, zip_path, sha = _arg("--target"), _arg("--zip"), _arg("--sha")
        if not (target and zip_path and sha):
            print("사용법: python updater.py --install --target 폴더 --zip 파일 --sha 커밋")
            sys.exit(1)
        sys.exit(install(target, zip_path, sha))
    if "--check" in sys.argv:
        print("설치된 버전:", local_version(), "/ 개발용 폴더:", is_dev_folder())
        try:
            print("최신 버전:", remote_info())
        except Exception as e:
            print("확인 실패:", e)
        sys.exit(0)
    try:
        acquire_lock()
    except AlreadyRunning:
        print(ALREADY_RUNNING_MSG)
        sys.exit(2)
    status = check_and_update()
    sys.exit(0 if status != BROKEN and ensure_deps() and ensure_adb() else 1)
