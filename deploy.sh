#!/usr/bin/env bash
# Bootstrap the interactive deploy tool: check OS and Python, prepare gateway/.venv, then run gateway/deploy.py.
set -euo pipefail

case "$(uname -s)" in
  Darwin | Linux) ;;
  *)
    echo "deploy.sh supports macOS and Linux only." >&2
    exit 1
    ;;
esac

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GATEWAY="$ROOT/gateway"
VENV="$GATEWAY/.venv"
PYTHON_BIN="${PYTHON:-python3}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python 3.11 or newer is required; '$PYTHON_BIN' was not found. Set PYTHON=/path/to/python3.11+ and run again." >&2
  exit 1
fi
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "Python 3.11 or newer is required; $PYTHON_BIN is $("$PYTHON_BIN" --version 2>&1). Set PYTHON=python3.13 ./deploy.sh" >&2
  exit 1
fi

VENV_PY="$VENV/bin/python"
if [ ! -x "$VENV_PY" ]; then
  echo "Creating gateway/.venv ..."
  if ! "$PYTHON_BIN" -m venv "$VENV"; then
    echo "Could not create gateway/.venv with $PYTHON_BIN. Install python3-venv or set PYTHON=python3.13 ./deploy.sh" >&2
    exit 1
  fi
fi
if ! "$VENV_PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "gateway/.venv uses Python older than 3.11. Remove gateway/.venv and run again with PYTHON=python3.13 ./deploy.sh" >&2
  exit 1
fi

# Stamp inside the venv records the requirement files the installed packages came from, so status and stop work offline.
STAMP="$VENV/.deploy-requirements.stamp"
WANT="$("$VENV_PY" - "$GATEWAY/requirements-deploy.txt" "$GATEWAY/requirements.txt" <<'PY'
import hashlib
import sys

digest = hashlib.sha256()
version = '.'.join(str(part) for part in sys.version_info[:3])
digest.update(f'python {version}'.encode() + b'\0')
for name in sys.argv[1:]:
    digest.update(name.rsplit('/', 1)[-1].encode() + b'\0')
    with open(name, 'rb') as handle:
        digest.update(handle.read())
print(digest.hexdigest())
PY
)"
HAVE="$(cat "$STAMP" 2>/dev/null || true)"
if [ "$HAVE" != "$WANT" ]; then
  if ! "$VENV_PY" -m pip --version >/dev/null 2>&1; then
    echo "Repairing gateway/.venv (pip is missing) ..."
    if ! "$PYTHON_BIN" -m venv "$VENV"; then
      echo "Could not repair gateway/.venv with $PYTHON_BIN. Remove gateway/.venv and set PYTHON=python3.13 ./deploy.sh" >&2
      exit 1
    fi
    if ! "$VENV_PY" -m pip --version >/dev/null 2>&1; then
      echo "gateway/.venv still has no pip. Remove gateway/.venv and run again with PYTHON=python3.13 ./deploy.sh" >&2
      exit 1
    fi
  fi
  echo "Installing Python dependencies into gateway/.venv (internet connection needed for this stage) ..."
  if ! "$VENV_PY" -m pip install --disable-pip-version-check -r "$GATEWAY/requirements-deploy.txt"; then
    echo "Dependency install failed; see the failing package above. This stage needs an internet connection; connect and run again." >&2
    echo "If a package has no wheel for this Python, try: PYTHON=python3.13 ./deploy.sh" >&2
    exit 1
  fi
  printf '%s\n' "$WANT" > "$STAMP.tmp"
  mv "$STAMP.tmp" "$STAMP"
fi

exec "$VENV_PY" "$GATEWAY/deploy.py" "$@"
