#!/bin/bash
# Sets up Blender for the station twin on a Mac. In Terminal, type "bash "
# with the space, drag this file in, and press Return.
#
#   bash setup.sh                      use the newest Blender in Applications
#   bash setup.sh /path/to/Blender.app use this one
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
stop() { printf '\n%s\n' "$*" >&2; exit 1; }

version() { /usr/bin/defaults read "$1/Contents/Info" CFBundleShortVersionString 2>/dev/null | cut -d' ' -f1; }

app="${1:-}"
if [ -z "$app" ]; then
  app="$(for a in /Applications/Blender*.app /Applications/Blender*/Blender*.app "$HOME"/Applications/Blender*.app; do
    if [ -x "$a/Contents/MacOS/Blender" ]; then printf '%s\t%s\n' "$(version "$a")" "$a"; fi
  done | sort -t. -k1,1n -k2,2n -k3,3n | tail -n 1 | cut -f2-)"
fi
[ -n "$app" ] || stop "Blender was not found in Applications. Install Blender 5.2 LTS or newer from blender.org, then run this again."
blender="${app%/}/Contents/MacOS/Blender"
[ -x "$blender" ] || stop "There is no Blender at $app"
if /usr/bin/pgrep -x Blender >/dev/null; then
  stop "Blender is open. Save your work and quit it, then run this again."
fi
"$blender" -b --python-exit-code 1 -P "$HERE/setup_station.py" 2>&1 | sed -n 's/^\[setup\] //p'
exit "${PIPESTATUS[0]}"
