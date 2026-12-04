#!/bin/sh
# SPDX-License-Identifier: MIT
# Zeal's environment, from a fresh clone: a virtual environment (.venv) with Zeal
# and everything its tests need, then the browser side (Node, Playwright).
#
#   ./setup.sh                 # uses python3 (3.9 or later)
#   PYTHON=python3.12 ./setup.sh
#   ZEAL_SETUP_NO_NODE=1 ./setup.sh   # the Python side only
#   . .venv/bin/activate && npm test
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
"$PY" - <<'PYEOF'
import sys
v = sys.version_info[:2]
if v < (3, 9):
    sys.exit("Zeal needs Python 3.9 or later; %s is %d.%d (set PYTHON=...)" % (sys.executable, v[0], v[1]))
print("Python %d.%d: %s" % (v[0], v[1], sys.executable))
PYEOF
[ -d .venv ] || "$PY" -m venv .venv
. .venv/bin/activate
# macOS's Python 3.9 comes with pip 21: too old to install a pyproject.toml project as editable
python -m pip install --quiet --upgrade pip setuptools wheel
python -m pip install --quiet -e ".[dev]"
python -m zeal build > /dev/null && echo "zeal build: ok (build/)"
if [ -n "$ZEAL_SETUP_NO_NODE" ]; then
  echo "ZEAL_SETUP_NO_NODE: the browser side (npm install, Chromium) skipped."
elif command -v npm > /dev/null 2>&1; then
  npm install --silent
  npx playwright install chromium
else
  echo "No npm: the Python side is ready; the browser tests (npm test) need Node 18 or later."
fi
echo
echo "Ready. Next:"
echo "  . .venv/bin/activate"
echo "  python -m pytest -q        # the Python tests"
echo "  npm test                   # build, Python tests, browser tests"
echo "  python -m zeal serve       # http://127.0.0.1:8765/"
