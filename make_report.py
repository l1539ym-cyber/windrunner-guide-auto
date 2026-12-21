"""버그 제보용 파일 묶기

실행하면 바탕화면에 windrunner_bug_report_날짜_시간.zip 을 만든다 (바탕화면에 쓸 수 없으면 windrunner 폴더). 들어가는 것:
  - logs/ 의 최근 3일치 로그 (guide_*.log)
  - logs/ 의 오류 화면 캡처 최근 20장 중 고른 것 (*.png, 목록을 보여 주고 물어봄)
  - 지금 게임 화면 캡처 1장 (MuMu / BlueStacks 가 켜져 있고, 넣겠다고 한 경우)
  - 환경 정보 (OS/Python/OpenCV 버전, ADB 기기, 화면 해상도·밀도, 설정값. 사용자 폴더 경로는 가림:
    Windows %USERPROFILE%, macOS ~)
  - 상황설명.txt (제보할 때 적을 내용 양식)

주의: 로그·캡처에는 게임 닉네임이 보일 수 있다. 공개 게시판(GitHub Issues)에 올릴 때는 확인 후 올릴 것.
"""
import datetime as dt
import glob
import os
import platform
import subprocess
import sys
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE, "logs")
MAX_SHOTS = 20
HOME_MASK = "%USERPROFILE%" if os.name == "nt" else "~"
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

TEMPLATE = """[윈드러너 자동화 오류 제보]

1. 언제 발생했나요? (날짜/시간, 대략이라도)
   예) 11월 11일 20시 50분쯤

2. 어떤 문제가 있었나요?
   예) 소환 미션인데 뽑기를 안 하고 계속 기다림 / 클리어인데 수령을 안 함 / 엉뚱한 곳을 누름

3. 그때 게임 화면은 어땠나요?
   예) 처음 보는 스테이지(초록 숲 배경), 패배 창, 이벤트 팝업 등

4. 매번 그런가요, 가끔 그런가요?

5. 기타
"""


def desktop():
    try:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)   # CSIDL_DESKTOPDIRECTORY
        if buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def redact(text):
    """공개 게시판용: 사용자 폴더 경로(계정 이름 포함)를 %USERPROFILE% (macOS 는 ~) 로 가림"""
    home = os.path.expanduser("~")
    if home and len(home) > 3:
        for h in {home, home.replace("\\", "/")}:
            i = text.lower().find(h.lower())
            while i >= 0:
                text = text[:i] + HOME_MASK + text[i + len(h):]
                i = text.lower().find(h.lower(), i + len(HOME_MASK))
    return text


def _mtime(f):
    try:
        return os.path.getmtime(f)
    except OSError:
        return 0


def parse_choice(answer, n):
    """캡처 포함 여부 답 → 포함할 번호(1부터) 목록. 빈 답/y = 전부, n = 없음, '1,3,5-7' = 그 번호만"""
    a = answer.strip().lower().replace(" ", "")
    if a in ("", "y", "yes", "ㅛ", "all"):
        return list(range(1, n + 1))
    if a in ("n", "no", "ㅜ", "0"):
        return []
    out = []
    for part in a.split(","):
        if "-" in part:
            lo, _, hi = part.partition("-")
            if lo.isdigit() and hi.isdigit():
                out += range(int(lo), int(hi) + 1)
        elif part.isdigit():
            out.append(int(part))
    return sorted({i for i in out if 1 <= i <= n})


def ask(prompt):
    try:
        return input(prompt)
    except (EOFError, OSError):
        return ""


def choose_shots(pngs, has_current):
    """포함할 캡처를 사용자가 고름 → (고른 PNG 목록, 지금 화면 포함 여부)"""
    if not pngs and not has_current:
        return [], False
    print()
    print("제보 파일에 넣을 화면 캡처 (닉네임·채팅 등이 보일 수 있습니다. 공개 게시판에 올린다면 확인하세요)")
    items = [os.path.basename(f) for f in pngs] + (["(지금 게임 화면)"] if has_current else [])
    for i, name in enumerate(items, 1):
        print(f"  {i:2d}. {name}")
    print(f"  - 사진은 {LOG_DIR} 폴더에서 미리 볼 수 있습니다.")
    picked = parse_choice(ask("모두 넣으려면 Enter, 넣지 않으려면 n, 일부만 넣으려면 번호(예: 1,3,5-7): "), len(items))
    shots = [pngs[i - 1] for i in picked if i <= len(pngs)]
    return shots, has_current and len(items) in picked


def env_info():
    try:
        with open(os.path.join(BASE, ".version"), encoding="utf-8") as f:
            ver = f.read().strip()[:7]
    except OSError:
        ver = "개발용 폴더(.git)" if os.path.isdir(os.path.join(BASE, ".git")) else "알 수 없음"
    os_name = (f"macOS {platform.mac_ver()[0]} ({platform.machine()})" if sys.platform == "darwin"
               else platform.platform())
    lines = [f"생성 시각: {dt.datetime.now():%Y-%m-%d %H:%M:%S}",
             f"프로그램 버전: {ver}",
             f"OS: {os_name}",
             f"Python: {sys.version.split()[0]} ({sys.executable})"]
    try:
        import cv2, numpy
        lines += [f"OpenCV: {cv2.__version__}", f"numpy: {numpy.__version__}"]
    except Exception as e:
        lines.append(f"OpenCV/numpy 불러오기 실패: {e}")
    return lines


def main():
    now = dt.datetime.now()
    name = f"windrunner_bug_report_{now:%Y%m%d_%H%M}.zip"
    out = os.path.join(desktop(), name)
    info = env_info()
    shot_png = None

    # 지금 화면 + ADB 정보 (실패해도 계속)
    try:
        sys.path.insert(0, BASE)
        import guide_auto as ga
        ga.init_adb()
        info += [f"ADB: {ga.ADB}", f"기기: {ga.DEV}"]
        for what, args in (("화면", ("wm", "size")), ("화면 밀도", ("wm", "density"))):
            try:
                info.append(f"{what}: " + ga.adb("shell", *args, retry=True).decode().strip())
            except Exception:
                pass
        img = ga.screencap(check_size=False)
        import cv2
        shot_png = cv2.imencode(".png", img)[1].tobytes()
        if (img.shape[1], img.shape[0]) == ga.SCREEN_SIZE:
            info.append(f"현재 화면 판정: {ga.read_screen(img)[0]}")
            info.append(f"기본 화면 판정 점수: {ga.hud_summary(img)}")
        else:
            info.append(f"현재 화면 판정: 지원하지 않는 해상도 {img.shape[1]}x{img.shape[0]} (900x1600 필요)")
        info.append(f"설정: INTERVAL_SEC={ga.INTERVAL_SEC}, AFTER_SUMMON_WAIT_SEC={ga.AFTER_SUMMON_WAIT_SEC}, "
                    f"RETRY_ON_DEFEAT={ga.RETRY_ON_DEFEAT}, RETRY_LIMIT={ga.RETRY_LIMIT}")
    except SystemExit as e:
        info.append(f"게임 화면 캡처 안 됨 (종료 코드 {e.code}, 위 안내 참고)")
    except Exception as e:
        info.append(f"게임 화면 캡처 안 됨: {e!r}")

    logs = sorted(glob.glob(os.path.join(LOG_DIR, "guide_*.log")))[-3:]
    pngs = sorted(glob.glob(os.path.join(LOG_DIR, "*.png")), key=_mtime)[-MAX_SHOTS:]
    pngs, with_current = choose_shots(pngs, bool(shot_png))
    current = shot_png if with_current else None
    try:
        n_logs, n_shots, skipped = write_zip(out, info, logs, pngs, current, now)
    except OSError as e:               # 바탕화면에 쓸 수 없음 (macOS 에서 터미널의 바탕화면 접근을 거부한 경우 등)
        print(f"\n바탕화면에 만들지 못해 windrunner 폴더에 만듭니다 ({e})")
        try:
            os.remove(out)
        except OSError:
            pass
        out = os.path.join(BASE, name)
        n_logs, n_shots, skipped = write_zip(out, info, logs, pngs, current, now)

    print()
    print("버그 제보 파일을 만들었습니다:")
    print("  " + out)
    print(f"  (로그 {n_logs}개, 화면 캡처 {n_shots}장)")
    if skipped:
        print(f"  ※ 만드는 동안 사라진 파일 {len(skipped)}개는 빼고 만들었습니다: " + ", ".join(skipped[:5]))
    print()
    print("이 파일을 아래 중 한 곳으로 보내 주세요.")
    print("  - 이메일: windrunner-bug.harmonics426@slmail.me  (제목에 [윈드러너 오류])")
    print("  - GitHub: https://github.com/l1539ym-cyber/windrunner-guide-auto/issues/new?template=bug_report.md")
    print("※ 캡처에 게임 닉네임이 보일 수 있습니다. 공개 게시판에 올릴 때는 확인해 주세요.")
    try:                               # 파일이 있는 폴더를 열고 그 파일을 선택해 보여 줌
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", out])
        elif os.name == "nt":
            subprocess.Popen(["explorer", "/select,", out])
    except Exception:
        pass


def write_zip(out, info, logs, pngs, current_png, now):
    """제보 ZIP 작성 → (로그 수, 캡처 수, 빠진 파일). 파일 하나가 사라져도(로그 정리 등) 나머지는 넣음"""
    n_logs = n_shots = 0
    skipped = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("상황설명.txt", TEMPLATE.encode("utf-8-sig"))
        z.writestr("환경정보.txt", redact("\n".join(info) + "\n").encode("utf-8-sig"))
        for f in logs:
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    z.writestr("logs/" + os.path.basename(f), redact(fh.read()).encode("utf-8"))
                n_logs += 1
            except OSError:
                skipped.append(os.path.basename(f))
        for f in pngs:
            try:
                z.write(f, "screens/" + os.path.basename(f))
                n_shots += 1
            except OSError:
                skipped.append(os.path.basename(f))
        if current_png:
            z.writestr(f"screens/current_{now:%Y%m%d_%H%M%S}.png", current_png)
            n_shots += 1
    return n_logs, n_shots, skipped


if __name__ == "__main__":
    main()
