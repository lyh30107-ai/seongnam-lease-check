#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
if [ ! -x .venv/bin/python ]; then
  interpreter=""
  for candidate in python3.11 python3.12 python3.13 python3; do
    if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
      interpreter="$candidate"
      break
    fi
  done
  if [ -z "$interpreter" ]; then
    echo "Python 3.11 이상이 필요합니다. Python 3.11 또는 3.12를 설치한 뒤 다시 실행하세요." >&2
    exit 1
  fi
  "$interpreter" -m venv .venv
fi
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo "이 프로젝트의 .venv가 Python 3.11 미만입니다. .venv 폴더를 다른 이름으로 보관한 뒤 다시 실행하세요." >&2
  exit 1
fi
if ! cmp -s requirements.txt .venv/lease-ready; then
  .venv/bin/python -m pip install -r requirements.txt
  cp requirements.txt .venv/lease-ready
fi
exec .venv/bin/python scripts/demo_inbox.py
