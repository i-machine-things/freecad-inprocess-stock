#!/bin/sh
# Remake the README screenshots (docs/images) in FreeCAD 26.3, with the add-on installed in a
# throwaway profile. Usage: [SHOW=1] docs/make_screenshots.sh [FreeCAD]
# Runs under Xvfb, or on your own screen with SHOW=1. Qt runs on X11 (XWayland on a Wayland
# desktop) with its scale factor rounded to 1, so images are pixel for pixel.
set -e
REPO=$(cd "$(dirname "$0")/.." && pwd)
FC=${1:-freecad}
H=$(mktemp -d)
mkdir -p "$H/.config/FreeCAD" "$H/.local/share/FreeCAD/v26-3/Mod" "$H/.cache" "$REPO/docs/images"
ln -s "$REPO" "$H/.local/share/FreeCAD/v26-3/Mod/freecad-inprocess-stock-dev"
export IMAGES="$REPO/docs/images"
export QT_QPA_PLATFORM=xcb QT_SCALE_FACTOR_ROUNDING_POLICY=Round
run() {  # run [xvfb-run ...]: FreeCAD on the throwaway profile, under the given wrapper
    HOME=$H XDG_CONFIG_HOME=$H/.config XDG_DATA_HOME=$H/.local/share XDG_CACHE_HOME=$H/.cache \
        timeout 300 "$@" "$FC" "$REPO/docs/make_screenshots.py" >/dev/null 2>&1
}
status=0
if [ "$SHOW" = 1 ]; then run || status=$?; else run xvfb-run -a -s "-screen 0 1600x1000x24" || status=$?; fi
cat "$IMAGES/make_screenshots.log" 2>/dev/null || echo "no log: FreeCAD did not run the script"
rm -f "$IMAGES/make_screenshots.log"
rm -rf "$H"
ls -l "$IMAGES"
exit $status
