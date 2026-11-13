#!/usr/bin/env bash
# Install the sign as a service on a Raspberry Pi (or any systemd Linux), and
# optionally bring up a full-screen browser on this machine's own display.
#
# It tells you every file it will touch outside this folder and asks once. It
# never writes a bulb key; the bulb takes its secret from a root-only file you
# create yourself, so nothing secret lands in a unit file or in git.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USER_NAME="${SUDO_USER:-$USER}"
PORT="${PORT:-8080}"
UNIT=/etc/systemd/system/onair.service
AUTOSTART="$HOME/.config/autostart/onair-kiosk.desktop"

echo "ON AIR sign installer"
echo "  folder : $HERE"
echo "  user   : $USER_NAME"
echo "  port   : $PORT"
echo
echo "This will write:"
echo "  $UNIT                     (systemd service, needs sudo)"
echo "  $AUTOSTART   (full-screen browser at login, optional)"
echo

if ! command -v python3 >/dev/null; then
  echo "REFUSED: python3 not found. Install it first." >&2
  exit 1
fi
python3 - <<'PY' || { echo "REFUSED: need Python 3.9 or newer." >&2; exit 1; }
import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)
PY

# The packs must load before anything is installed: a service that comes up with
# an empty library is harder to diagnose than a refusal here.
if ! python3 - "$HERE" <<'PY'
import importlib.util, sys
root = sys.argv[1]
spec = importlib.util.spec_from_file_location("srv", root + "/onair_server.py")
m = importlib.util.module_from_spec(spec)
sys.argv = ["srv"]
spec.loader.exec_module(m)
msgs, loaded, bad = m.load_messages(root + "/packs")
if bad:
    print("packs that will not load: " + "; ".join(bad))
    sys.exit(1)
if msgs == m.FALLBACK:
    print("no packs loaded at all")
    sys.exit(1)
print(f"packs OK: {len(msgs)} messages")
PY
then
  echo "REFUSED: fix the packs above first." >&2
  exit 1
fi

read -r -p "Proceed? [y/N] " ans
[[ "${ans:-}" =~ ^[Yy]$ ]] || { echo "nothing written."; exit 0; }

sudo tee "$UNIT" >/dev/null <<UNITEOF
[Unit]
Description=ON AIR sign server
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$HERE
ExecStart=/usr/bin/python3 $HERE/onair_server.py --port $PORT
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNITEOF

sudo systemctl daemon-reload
sudo systemctl enable --now onair.service
sleep 2

# Read the sign back from the server. A green "started" is not a working sign.
if curl -sf "http://127.0.0.1:$PORT/state" | grep -q '"messages"'; then
  n=$(curl -sf "http://127.0.0.1:$PORT/state" | python3 -c 'import sys,json;print(len(json.load(sys.stdin)["messages"]))')
  echo "OK  serving $n messages on port $PORT"
else
  echo "FAILED: the service started but /state did not answer. Check:" >&2
  echo "  sudo journalctl -u onair -n 50 --no-pager" >&2
  exit 1
fi

if command -v chromium >/dev/null || command -v chromium-browser >/dev/null; then
  read -r -p "Also run a full-screen browser on this machine's display at login? [y/N] " k
  if [[ "${k:-}" =~ ^[Yy]$ ]]; then
    mkdir -p "$(dirname "$AUTOSTART")"
    sed "s|__PORT__|$PORT|g" "$HERE/install/run-kiosk.sh" > "$HERE/run-kiosk.sh"
    chmod +x "$HERE/run-kiosk.sh"
    cat > "$AUTOSTART" <<DESKEOF
[Desktop Entry]
Type=Application
Name=ON AIR sign
Exec=$HERE/run-kiosk.sh
X-GNOME-Autostart-enabled=true
DESKEOF
    echo "OK  browser will start at login. Run $HERE/run-kiosk.sh to start it now."
  fi
fi

echo
echo "sign   : http://$(hostname -I 2>/dev/null | awk '{print $1}'):$PORT/"
echo "remote : http://$(hostname -I 2>/dev/null | awk '{print $1}'):$PORT/control"
