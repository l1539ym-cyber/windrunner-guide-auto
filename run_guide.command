#!/bin/bash
# 윈드러너 가이드 미션 자동화 - macOS 실행 파일 (Finder 에서 더블클릭)
# 자동 업데이트와 오류 후 재시작은 run.py (Python) 가 맡는다.
# 업데이트는 이 파일을 새 파일로 바꿔 끼우므로(os.replace) 지금 실행 중인 bash 는 영향을 받지 않는다.
cd "$(dirname "$0")" || exit 1
PY="$PWD/.python/bin/python3"
if [ ! -x "$PY" ]; then
    echo "[오류] Python 을 찾을 수 없습니다. README 의 맥 설치 명령(터미널 한 줄)을 다시 붙여넣어 주세요."
    read -r -n 1 -s -p "아무 키나 누르면 끝납니다..."
    exit 1
fi
# caffeinate -i: 자동화가 도는 동안 맥이 유휴 잠자기에 들어가지 않게 함 (화면은 꺼질 수 있음, 창을 닫으면 원래대로)
if command -v caffeinate >/dev/null 2>&1; then
    caffeinate -i "$PY" run.py "$@"
else
    "$PY" run.py "$@"
fi
echo
read -r -n 1 -s -p "끝났습니다. 아무 키나 누르면 끝납니다 (그 뒤 이 창을 닫으면 됩니다)..."
echo
