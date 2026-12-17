#!/bin/bash
# URSim kit for macOS. Starts Universal Robots' simulator in Docker, ready for
# UR Robot Bridge. Needs only Docker Desktop.
#
#   bash ursim.sh up       start URSim, set it up, and point the app at it
#   bash ursim.sh home     move the tool back to the middle of the box
#   bash ursim.sh unstop   clear a protective stop
#   bash ursim.sh status   is URSim running, and what is it doing?
#   bash ursim.sh logs     URSim's own log, when it will not start
#   bash ursim.sh down     stop URSim, and put the app back on the fake robot
#
# URSim's files are kept in ~/Documents/ur-robot-bridge/ursim, so the safety
# confirmation is done once. Every port is open to this computer only.

set -euo pipefail

IMAGE="universalrobots/ursim_e-series:5.26"
NAME="ursim"
MODEL="UR10"
PORTS="6080 29999 30001-30004"
PENDANT="http://localhost:6080/vnc.html?autoconnect=true&resize=scale"

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA="${URSIM_DATA:-$HOME/Documents/ur-robot-bridge/ursim}"
if [ "$(uname)" = "Darwin" ]; then
  SETTINGS="$HOME/Library/Application Support/ur-robot-bridge"
else
  SETTINGS="${XDG_CONFIG_HOME:-$HOME/.config}/ur-robot-bridge"
fi
APP_CONFIG="$SETTINGS/arm.toml"
MARK="# Written by the URSim kit."

say() { printf '%s\n' "$*"; }
fail() { printf '\n%s\n' "$*" >&2; exit 1; }

need_docker() {
  command -v docker >/dev/null 2>&1 || fail "Docker was not found. Install Docker Desktop from docker.com, open it once, then run this again."
  docker info >/dev/null 2>&1 || fail "Docker Desktop is not running. Open it, wait until it says it is running, then run this again."
}

state() { docker inspect -f '{{.State.Status}}' "$NAME" 2>/dev/null || true; }

helper() {  # run the helper inside the running container
  docker exec "$NAME" python3 -u /kit/ursim_helper.py "$@"
}

copy_kit() {  # the helper and config go into the data folder, which the container sees as /kit
  mkdir -p "$DATA/kit"
  cp "$KIT/ursim_helper.py" "$KIT/arm.toml" "$DATA/kit/"
}

seed() {  # URSim's default programs folder, the first time only
  if [ -f "$DATA/programs/default.installation" ]; then return; fi
  say "Copying URSim's default settings (first time only)"
  mkdir -p "$DATA/programs"
  docker rm -f "$NAME-seed" >/dev/null 2>&1 || true
  docker create --name "$NAME-seed" --platform linux/amd64 -e "ROBOT_MODEL=$MODEL" "$IMAGE" >/dev/null
  docker cp "$NAME-seed:/ursim/programs.$MODEL/." "$DATA/programs" >/dev/null
  docker rm -f "$NAME-seed" >/dev/null
}

start() {
  local args=(run -d --name "$NAME" --platform linux/amd64 -e "ROBOT_MODEL=$MODEL"
    -v "$DATA/programs:/ursim/programs.$MODEL" -v "$DATA/kit:/kit:ro")
  for p in $PORTS; do args+=(-p "127.0.0.1:$p:$p"); done
  docker "${args[@]}" "$IMAGE" >/dev/null
}

point_app_at_ursim() {
  mkdir -p "$SETTINGS"
  if [ -f "$APP_CONFIG" ] && ! head -n 1 "$APP_CONFIG" | grep -qF "$MARK"; then
    say "UR Robot Bridge already has an arm config at $APP_CONFIG, so it was left alone."
    say "This laptop may be set up for a real arm. Ask an instructor before changing it."
    return
  fi
  cp "$KIT/arm.toml" "$APP_CONFIG"
  say "UR Robot Bridge will drive URSim the next time it opens"
}

put_app_back() {
  if [ -f "$APP_CONFIG" ] && head -n 1 "$APP_CONFIG" | grep -qF "$MARK"; then
    rm "$APP_CONFIG"
    say "UR Robot Bridge is back on the fake robot"
  fi
}

up() {
  need_docker
  copy_kit
  case "$(state)" in
    running) say "URSim is already running" ;;
    *)
      docker rm -f "$NAME" >/dev/null 2>&1 || true
      if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
        say "Downloading URSim. This is about 3 GB and happens once."
        docker pull --platform linux/amd64 "$IMAGE"
      fi
      seed
      start
      say "Starting URSim. This takes a minute or two, longer the first time."
      ;;
  esac
  for _ in $(seq 1 120); do
    curl -s -o /dev/null "http://localhost:6080/vnc.html" && break
    sleep 2
  done
  say "The pendant opens in your browser: $PENDANT"
  if [ -z "${URSIM_NO_BROWSER:-}" ]; then
    open "$PENDANT" 2>/dev/null || xdg-open "$PENDANT" >/dev/null 2>&1 || true
  fi
  helper setup /kit/arm.toml
  point_app_at_ursim
  say ""
  say "URSim is ready. Open UR Robot Bridge, and it drives URSim."
  say "When you are done: bash ursim.sh down"
}

down() {
  need_docker
  if [ -n "$(state)" ]; then
    helper status >/dev/null 2>&1 && docker exec "$NAME" python3 -c "
import socket; s=socket.create_connection(('127.0.0.1',29999),3); s.recv(200); s.sendall(b'power off\n'); s.recv(200)" >/dev/null 2>&1 || true
    docker rm -f "$NAME" >/dev/null
    say "URSim stopped"
  else
    say "URSim is not running"
  fi
  put_app_back
}

running_or_fail() {
  need_docker
  [ "$(state)" = "running" ] || fail "URSim is not running. Start it with: bash ursim.sh up"
}

case "${1:-}" in
  up) up ;;
  down) down ;;
  home) running_or_fail; helper home /kit/arm.toml ;;
  unstop) running_or_fail; helper unstop ;;
  status)
    need_docker
    s="$(state)"
    say "URSim: ${s:-not started}"
    if [ "$s" = "running" ]; then helper status; fi
    if [ -f "$APP_CONFIG" ] && head -n 1 "$APP_CONFIG" | grep -qF "$MARK"; then
      say "UR Robot Bridge: drives URSim"
    elif [ -f "$APP_CONFIG" ]; then
      say "UR Robot Bridge: has its own arm config"
    else
      say "UR Robot Bridge: fake robot"
    fi
    ;;
  logs) need_docker; docker logs --tail 60 "$NAME" ;;
  *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
