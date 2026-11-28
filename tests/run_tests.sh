#!/bin/sh
# Run the headless tests against FreeCAD 26.3 on a throwaway profile.
# Usage: tests/run_tests.sh [FreeCADCmd]   (default: freecad-cmd on PATH)
set -e
REPO=$(cd "$(dirname "$0")/.." && pwd)
FC=${1:-freecad-cmd}
H=$(mktemp -d)
mkdir -p "$H/.config/FreeCAD" "$H/.local/share/FreeCAD/v26-3/Mod" "$H/.cache"
ln -s "$REPO" "$H/.local/share/FreeCAD/v26-3/Mod/freecad-inprocess-stock-dev"
export INPROCESS_STOCK_REPO="$REPO" OUT="$H"
echo "profile: $H"
HOME=$H XDG_CONFIG_HOME=$H/.config XDG_DATA_HOME=$H/.local/share XDG_CACHE_HOME=$H/.cache \
    "$FC" "$REPO/tests/test_model.py" </dev/null 2>&1 | grep -v '^$'
echo "test document: $H/inprocess_test.FCStd"
