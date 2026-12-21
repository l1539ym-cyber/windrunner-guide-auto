#!/bin/bash
# 윈드러너 가이드 미션 자동화 - macOS 설치/업데이트 스크립트 (Apple Silicon M1 이상 / Intel 맥)
#
# 사용법 (터미널에 한 줄 붙여넣기):
#   curl -fsSL https://raw.githubusercontent.com/l1539ym-cyber/windrunner-guide-auto/main/install.sh | bash
#
# 하는 일:
#   1) Python 3.12 확인 → 없으면 설치 폴더 안 .python 에 전용 Python 을 내려받음
#      (관리자 암호·Homebrew·Xcode 필요 없음, 맥에 원래 있던 Python 은 건드리지 않음)
#   2) 홈 폴더에 windrunner 폴더를 만들고 최신 프로그램을 ZIP 으로 내려받음 (Git 불필요)
#      이미 있으면 프로그램 파일만 새 버전으로 교체 (logs, user_settings.py, mode.txt 는 유지) = 재설치/업데이트
#      실제 교체는 내려받은 버전의 updater.py --install 이 한다 (Windows install.ps1 · 자동 업데이트와 같은 절차)
#      자동화가 실행 중이면 건드리지 않고 멈춤 (실행 중인 터미널 창을 닫고 다시 실행)
#   3) 필요한 부품(opencv-python, numpy)과 adb(Android platform-tools) 설치 (2와 같은 updater.py 가 처리)
#   4) Finder 로 windrunner 폴더 열기
#
# 선택 환경 변수: WINDRUNNER_DIR (설치 폴더, 기본 ~/windrunner), WINDRUNNER_SHA (설치할 커밋, 기본 main 최신),
#                 WINDRUNNER_NO_OPEN=1 (끝나고 Finder 를 열지 않음)
#
# 이 파일은 bash 3.2 (macOS 기본) 에서 돌아가야 한다. 전체를 main 함수로 감싸서, 내려받기가 중간에 끊긴
# 스크립트는 아무것도 실행하지 않는다.

main() {
    set -u
    local REPO="l1539ym-cyber/windrunner-guide-auto"
    local BRANCH="main"
    # 전용 Python: python-build-standalone (uv 등이 쓰는 독립 실행형 CPython). 체크섬은 릴리스의 SHA256SUMS 와 같음
    local PY_TAG="20241016"
    local PY_VER="3.12.7"
    local PY_SHA_ARM64="4c18852bf9c1a11b56f21bcf0df1946f7e98ee43e9e4c0c5374b2b3765cf9508"
    local PY_SHA_X64="60c5271e7edc3c2ab47440b7abf4ed50fbc693880b474f74f05768f5b657045a"
    local DIR="${WINDRUNNER_DIR:-$HOME/windrunner}"
    local PY="$DIR/.python/bin/python3"
    local TMP=""

    step() { printf '\n\033[36m[%s/4] %s\033[0m\n' "$1" "$2"; }
    ok() { printf '  \033[32mOK\033[0m  %s\n' "$1"; }
    fail() {
        printf '\n  \033[31m설치 실패: %s\033[0m\n' "$1"
        printf '\033[33m인터넷 연결을 확인하고 같은 명령을 다시 붙여넣어 보세요.\033[0m\n'
        [ -n "$TMP" ] && rm -rf "$TMP"
        exit 1
    }

    [ "$(uname -s)" = "Darwin" ] || fail "macOS 전용 설치 스크립트입니다. (Windows 는 README 의 PowerShell 명령을 사용)"
    local ARCH PY_SHA
    case "$(uname -m)" in
        arm64) ARCH="aarch64" ;;
        x86_64) ARCH="x86_64" ;;
        *) fail "지원하지 않는 CPU 입니다: $(uname -m)" ;;
    esac
    # 터미널이 Rosetta(인텔 흉내)로 실행 중이어도 M1 맥이면 M1 용 Python 을 받음 (더 빠름)
    if [ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" = "1" ]; then ARCH="aarch64"; fi
    if [ "$ARCH" = "aarch64" ]; then PY_SHA="$PY_SHA_ARM64"; else PY_SHA="$PY_SHA_X64"; fi

    TMP="$(mktemp -d "${TMPDIR:-/tmp}/windrunner.XXXXXX")" || fail "임시 폴더를 만들 수 없습니다."
    mkdir -p "$DIR" || fail "폴더를 만들 수 없습니다: $DIR"

    # ------------------------------------------------------------ 1. Python
    step 1 "Python 확인"
    if [ -x "$PY" ] && "$PY" -c 'import sys, ssl; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
        ok "이미 설치됨: $PY"
    else
        echo "  전용 Python $PY_VER 내려받는 중... (약 16MB, 관리자 암호 필요 없음)"
        local PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PY_TAG}/cpython-${PY_VER}%2B${PY_TAG}-${ARCH}-apple-darwin-install_only.tar.gz"
        curl -fL --retry 3 --progress-bar -o "$TMP/python.tar.gz" "$PY_URL" || fail "Python 내려받기 실패"
        local got
        got="$(shasum -a 256 "$TMP/python.tar.gz" | awk '{print $1}')"
        [ "$got" = "$PY_SHA" ] || fail "내려받은 Python 파일이 올바르지 않습니다 (체크섬 불일치)"
        tar -xzf "$TMP/python.tar.gz" -C "$TMP" || fail "Python 압축 풀기 실패"
        "$TMP/python/bin/python3" -c 'import ssl, json, sqlite3' || fail "내려받은 Python 이 실행되지 않습니다"
        rm -rf "$DIR/.python"
        mv "$TMP/python" "$DIR/.python" || fail "Python 설치 실패 ($DIR/.python)"
        ok "설치 완료: $PY"
    fi

    # ------------------------------------------------------------ 2. 프로그램
    step 2 "프로그램 내려받기 → $DIR"
    # 최신 커밋 번호를 먼저 알아내서 정확히 그 버전을 받음 (자동 업데이트가 버전을 비교할 때 사용)
    local SHA="${WINDRUNNER_SHA:-}"
    if [ -z "$SHA" ]; then
        SHA="$(curl -fsSL --retry 3 -H "Accept: application/vnd.github.sha" -H "User-Agent: windrunner-installer" \
            "https://api.github.com/repos/$REPO/commits/$BRANCH")" || fail "최신 버전 확인 실패"
    fi
    echo "$SHA" | grep -Eq '^[0-9a-f]{40}$' || fail "최신 버전 번호를 읽지 못했습니다: $SHA"
    curl -fL --retry 3 --progress-bar -o "$TMP/windrunner.zip" "https://github.com/$REPO/archive/$SHA.zip" \
        || fail "프로그램 내려받기 실패"
    mkdir -p "$TMP/src"
    unzip -q "$TMP/windrunner.zip" -d "$TMP/src" || fail "프로그램 압축 풀기 실패"
    local SRC
    SRC="$(find "$TMP/src" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
    [ -f "$SRC/updater.py" ] || fail "내려받은 프로그램이 올바르지 않습니다 (updater.py 없음)"
    local IS_UPDATE=0
    [ -f "$DIR/guide_auto.py" ] && IS_UPDATE=1

    # ------------------------------------------------------------ 3. 설치 + 부품
    step 3 "프로그램 설치 + 필요한 부품 설치 (opencv-python, numpy, adb)"
    # 내려받은 버전의 updater.py 가 설치 폴더를 잠그고 자동 업데이트와 같은 절차로 교체한 뒤 부품까지 준비함
    "$PY" "$SRC/updater.py" --install --target "$DIR" --zip "$TMP/windrunner.zip" --sha "$SHA" </dev/null
    local code=$?
    case "$code" in
        0) ;;
        2) fail "자동화가 실행 중입니다. run_guide.command 터미널 창을 닫고 같은 명령을 다시 붙여넣으세요." ;;
        3) fail "부품 설치(pip) 실패 - 인터넷 연결을 확인하세요. (프로그램 파일은 설치됨, run_guide.command 실행 시 다시 시도)" ;;
        *) fail "프로그램 설치 실패 (코드 $code)" ;;
    esac
    if [ "$IS_UPDATE" = 1 ]; then ok "새 버전으로 업데이트됨 (${SHA:0:7})"; else ok "설치됨 (${SHA:0:7})"; fi
    rm -rf "$TMP"
    TMP=""

    # ------------------------------------------------------------ 4. 끝
    step 4 "설치 완료"
    printf '\033[33m  설치 위치: %s\033[0m\n' "$DIR"
    printf '\033[33m  열린 Finder 창에서 run_guide.command 를 더블클릭하면 실행됩니다.\033[0m\n'
    printf '\033[33m  새 버전이 나오면 프로그램이 알아서 업데이트합니다. (다시 설치할 필요 없음)\033[0m\n'
    if [ -z "${WINDRUNNER_NO_OPEN:-}" ]; then open "$DIR"; fi
}

main "$@"
