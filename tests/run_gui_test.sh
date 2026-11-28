#!/bin/sh
# GUI test under Xvfb with the add-on installed in a throwaway profile.
# Usage: tests/run_gui_test.sh <test document> [FreeCAD]   (run tests/run_tests.sh first)
set -e
REPO=$(cd "$(dirname "$0")/.." && pwd)
DOC=$1
FC=${2:-freecad}
H=$(mktemp -d)
mkdir -p "$H/.config/FreeCAD" "$H/.local/share/FreeCAD/v26-3/Mod" "$H/.cache"
ln -s "$REPO" "$H/.local/share/FreeCAD/v26-3/Mod/freecad-inprocess-stock-dev"
export OUT="$H" TEST_DOC="$DOC"
HOME=$H XDG_CONFIG_HOME=$H/.config XDG_DATA_HOME=$H/.local/share XDG_CACHE_HOME=$H/.cache \
    timeout 300 xvfb-run -a -s "-screen 0 1600x1000x24" "$FC" "$REPO/tests/test_gui.py" >/dev/null 2>&1 || true
cat "$H/gui.log"
echo "screenshots: $H/gui_window.png $H/gui_toolbar.png"
