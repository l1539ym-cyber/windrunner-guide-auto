#!/bin/bash
# 윈드러너 가이드 미션 자동화 - macOS 버그 제보 파일 만들기 (Finder 에서 더블클릭) → make_report.py
cd "$(dirname "$0")" || exit 1
PY="$PWD/.python/bin/python3"
if [ ! -x "$PY" ]; then
    echo "[오류] Python 을 찾을 수 없습니다. README 의 맥 설치 명령(터미널 한 줄)을 다시 붙여넣어 주세요."
    read -r -n 1 -s -p "아무 키나 누르면 끝납니다..."
    exit 1
fi
"$PY" make_report.py
echo
read -r -n 1 -s -p "아무 키나 누르면 끝납니다 (그 뒤 이 창을 닫으면 됩니다)..."
echo
