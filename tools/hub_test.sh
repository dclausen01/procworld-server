#!/usr/bin/env bash
# Hub-Abnahme (T109). Ohne Argument: startet einen eigenen Hub auf 127.0.0.1:18766 mit Wegwerf-Daten (Welt testwelt, Passwort test).
# Mit HUB=host:port (laufender Dienst): HUB=<tailscale-ip>:8766 tools/hub_test.sh  -- schreibt dann in dessen testwelt.
set -u
cd "$(dirname "$0")/.."
if [ -n "${HUB:-}" ]; then
  exec python3 tools/hub_test.py "$HUB" testwelt test ${DATA:-}
fi
D=$(mktemp -d); trap 'kill $P 2>/dev/null; rm -rf "$D"' EXIT
PW_BIND=127.0.0.1 PW_HUB_PORT=18766 PW_DATA=$D WORLD_testwelt=test python3 hub.py 2>"$D/hub.log" & P=$!
sleep 1
python3 tools/hub_test.py 127.0.0.1:18766 testwelt test "$D"; rc=$?
kill $P; wait $P 2>/dev/null; tail -5 "$D/hub.log"; exit $rc
