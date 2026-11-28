#!/bin/sh
# Remake the README screenshots (docs/images) in FreeCAD 26.3 under Xvfb, with the
# add-on installed in a throwaway profile.  Usage: docs/make_screenshots.sh [FreeCAD]
set -e
REPO=$(cd "$(dirname "$0")/.." && pwd)
FC=${1:-freecad}
H=$(mktemp -d)
mkdir -p "$H/.config/FreeCAD" "$H/.local/share/FreeCAD/v26-3/Mod" "$H/.cache" "$REPO/docs/images"
ln -s "$REPO" "$H/.local/share/FreeCAD/v26-3/Mod/freecad-inprocess-stock-dev"
export IMAGES="$REPO/docs/images"
status=0
HOME=$H XDG_CONFIG_HOME=$H/.config XDG_DATA_HOME=$H/.local/share XDG_CACHE_HOME=$H/.cache \
    timeout 300 xvfb-run -a -s "-screen 0 1600x1000x24" "$FC" "$REPO/docs/make_screenshots.py" >/dev/null 2>&1 || status=$?
cat "$IMAGES/make_screenshots.log" 2>/dev/null || echo "no log: FreeCAD did not run the script"
rm -f "$IMAGES/make_screenshots.log"
ls -l "$IMAGES"
exit $status
