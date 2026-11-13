#!/usr/bin/env bash
export XDG_RUNTIME_DIR=/run/user/1000
export WAYLAND_DISPLAY=wayland-0
# wait for the sign server
for i in $(seq 1 30); do curl -sf http://127.0.0.1:__PORT__/state >/dev/null && break; sleep 1; done
rm -f $HOME/.config/chromium/Singleton* 2>/dev/null
# no blanking on an always-on sign
command -v wlopm >/dev/null && wlopm --on '*' 2>/dev/null || true
exec chromium --kiosk --ozone-platform=wayland --password-store=basic   --noerrdialogs --disable-infobars --disable-session-crashed-bubble   --disable-features=Translate --check-for-update-interval=31536000   --start-fullscreen 'http://127.0.0.1:__PORT__/'
