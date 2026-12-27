#!/usr/bin/env python3
"""On-Air sign server — the sign plus a phone remote, stdlib only.

Run it on the Pi next to onair-kiosk.html:

    python3 onair_server.py            # port 8080
    python3 onair_server.py --port 80  # needs root

Then:
    sign    ->  http://<pi>:8080/          (Chromium kiosk on the panel)
    remote  ->  http://<pi>:8080/control   (your phone)

Tap a message on the remote and the sign pins to it; tap CYCLE to resume
rotating. State lives in memory and survives page reloads, not reboots — the
library below is the single source of truth for both pages.

The /state and /set shapes match what coord's /api/onair/state will serve, so
pointing the sign at coord later is a URL change, not a rewrite.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------------------
# THE LIBRARY — edit freely. Order here is the cycle order.
# ---------------------------------------------------------------------------
HERE_DIR = os.path.dirname(os.path.abspath(__file__))

FALLBACK = [
    {"title": "ON AIR",  "sub": "session live, do not knock", "rgb": "255 43 54"},
    {"title": "OFF AIR", "sub": "come on in", "rgb": "70 80 92", "bulb": "white"},
]


def load_messages(packs_dir=None, holidays_dir=None):
    """Every *.json in packs/ and holidays/, in filename order, concatenated.

    This is the whole customization story: edit a pack, delete one, or drop in
    your own. A file named local-*.json is yours and git is told to ignore it,
    so a private family pack can sit beside the shipped ones without ever being
    committed.

    packs/ is what the sign says all year. holidays/ is one file per holiday,
    and nothing in it ever shows outside that holiday's dates, so the files can
    stay where they are from one year to the next. Deleting a holiday file is
    how you opt out of that holiday for good.

    A pack that will not parse is NAMED and SKIPPED rather than taking the sign
    down with it, because a blank wall tells you nothing about which file you
    broke. If nothing at all loads, the sign runs on FALLBACK and says so --
    it never comes up with an empty library and no explanation.
    """
    import glob

    dirs = [packs_dir or os.path.join(HERE_DIR, "packs"),
            holidays_dir or os.path.join(HERE_DIR, "holidays")]
    d = dirs[0]
    paths = []
    for one in dirs:
        paths.extend(sorted(glob.glob(os.path.join(one, "*.json"))))
    out, loaded, bad = [], [], []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                items = json.load(fh)
            if not isinstance(items, list):
                raise ValueError("a pack must be a JSON list of messages")
            for i, m in enumerate(items):
                if not isinstance(m, dict) or "title" not in m or "rgb" not in m:
                    raise ValueError(f"entry {i} needs at least 'title' and 'rgb'")
                m.setdefault("sub", "")
            out.extend(items)
            loaded.append(f"{os.path.basename(path)}({len(items)})")
        except Exception as exc:
            bad.append(f"{os.path.basename(path)}: {exc}")

    for b in bad:
        print(f"packs   SKIPPED {b}", flush=True)
    if out:
        print(f"packs   {len(out)} messages from {' '.join(loaded)}", flush=True)
    else:
        print(f"packs   NO MESSAGES LOADED from {d} -- running on the built-in pair",
              flush=True)
        out = list(FALLBACK)
    return out, loaded, bad


MESSAGES, PACKS_LOADED, PACKS_BAD = load_messages()

# ---------------------------------------------------------------------------
# SEASONS — which messages are eligible on a given day, by local date.
#
# A season is (start_month, start_day) to (end_month, end_day), inclusive, and
# may wrap the new year. A message with no "season" is GENERAL: it is what the
# sign draws from when no season is running. "nightmare" deliberately spans
# Halloween through Christmas, because that is the entire joke of that movie.
# ---------------------------------------------------------------------------
SEASONS = {
    "halloween":    ((10, 18), (10, 31)),
    "thanksgiving": ((11, 1), (11, 30)),
    "christmas":    ((12, 1), (12, 25)),
    "nightmare":    ((10, 18), (12, 25)),
    "newyear":      ((12, 26), (1, 2)),
}

PACIFIC = "America/Los_Angeles"


def _now_local():
    """Now, in the operator's clock. Pacific if the zone database has it.

    A sign that rolls over at the wrong midnight is a sign that lies for a day,
    so when the zone is unavailable this says so in /state ('tz') rather than
    quietly using UTC and looking correct.
    """
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo(PACIFIC)), PACIFIC
    except Exception as exc:
        return datetime.datetime.now().astimezone(), f"system-local ({PACIFIC} unavailable: {exc})"


def _in_season(name, day):
    span = SEASONS.get(name)
    if not span:
        return False
    (sm, sd), (em, ed) = span
    start, end, today = (sm, sd), (em, ed), (day.month, day.day)
    if start <= end:
        return start <= today <= end
    return today >= start or today <= end        # a season that wraps new year


def _pool_for(day):
    """Which messages are eligible on this date: in-season, else general."""
    pool = [i for i, m in enumerate(MESSAGES) if _in_season(m.get("season"), day)]
    if not pool:
        pool = [i for i, m in enumerate(MESSAGES) if not m.get("season")]
    return pool or list(range(len(MESSAGES)))     # every message seasonal


def _regime_start(day):
    """The date the current pool took effect: the latest season boundary so far.

    A boundary is a season's first day or the day after its last. Indexing the
    walk off THIS instead of off the absolute day number is what makes the
    rotation honest. Keyed on the day number alone, the walk restarts at an
    arbitrary offset whenever the pool changes, and measured over three years
    that put the same message up two days running twice (2026-11-10 and
    2028-01-02) and, once patched over, cost the no-repeat guarantee instead.
    """
    marks = []
    for (sm, sd), (em, ed) in SEASONS.values():
        for yr in (day.year - 1, day.year):
            try:
                marks.append(datetime.date(yr, sm, sd))
                marks.append(datetime.date(yr, em, ed) + datetime.timedelta(days=1))
            except ValueError:                    # a Feb 29 window in a common year
                pass
    past = [m for m in marks if m <= day]
    return max(past) if past else datetime.date(day.year - 1, 1, 1)


def _daily_index(day, _depth=0):
    """The one message for this whole local day.

    Seasonal when a season is running, general otherwise. The pool is shuffled
    once per regime with a fixed seed and then WALKED one step per day from the
    day that regime began, so the pick is stable all day, different tomorrow,
    and cannot repeat until the pool is used up — which a plain hash-per-day
    would not guarantee.

    The one remaining way to show the same thing twice is a regime whose first
    pick happens to equal yesterday's, so the whole order is rotated by one in
    that case. Rotating the ORDER rather than that single day keeps the walk
    unique inside the regime; nudging the day alone does not, and that is the
    mistake this comment exists to stop someone repeating.
    """
    pool = _pool_for(day)
    start = _regime_start(day)
    order = list(pool)
    random.Random(f"onair-{start.isoformat()}-{len(pool)}").shuffle(order)
    if _depth == 0 and len(order) > 1:
        yesterday = _daily_index(start - datetime.timedelta(days=1), _depth=1)
        if order[0] == yesterday:
            order = order[1:] + order[:1]
    return order[(day - start).days % len(order)]


def _next_local_midnight(now):
    tomorrow = (now + datetime.timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return tomorrow.timestamp()


_lock = threading.Lock()
_state = {"mode": "daily", "index": 0, "dwell": 8000, "pin_until": None}
_ptt_owned = False   # True while the radio (not you) is holding the sign
_ptt_prev = None     # what was showing before the radio took it, to restore on unkey
_cycle_epoch = time.monotonic()   # when the current rotation started
_bulb = {"enabled": False}        # door-bulb health, reported in /state
_weather = {"enabled": False}     # outside conditions, reported in /state

# Which screens have actually ASKED for the sign lately, by address.
#
# Written because a screen can be wrong in a way nothing here could see. On
# 2026-11-21 the Pi rebooted; the TV's kiosk browser tried to load the page
# while the server was down, landed on the BROWSER's own "cannot reach host"
# page, and stayed there. The page never loaded, so the page's own retry loop
# never ran, and the watchdog on coord -- which asks only whether the kiosk app
# is in the foreground -- kept reporting "ok: sign is foreground" for two days
# while the screen showed an error. The app WAS in the foreground. That was
# never the question.
#
# A screen that is showing the sign fetches /state every few seconds. So the
# honest measurement is the fetch, not the window, and it needs no adb, no
# cooperation from the TV, and it catches an error page, a crash, a powered-off
# screen and a dead network identically.
_clients = {}                     # ip -> {"last": epoch, "path": str, "agent": str}


def _current_index_locked():
    """What every screen should be showing right now. Caller holds _lock.

    The server owns the rotation clock so that every screen and the door bulb
    agree. When each screen cycled on its own timer, no two screens matched and
    nothing outside a browser could know what was up.
    """
    now, _tz = _now_local()

    if _state["mode"] == "pinned":
        # A pin you set by hand holds until midnight and then lets go, so the
        # sign cannot sit on last Tuesday's joke for a week. A pin the RADIO
        # took has no expiry (pin_until None); unkeying is what releases it.
        until = _state.get("pin_until")
        if until is not None and now.timestamp() >= until:
            _state["mode"] = "daily"
            _state["pin_until"] = None
        else:
            return _state["index"]

    if _state["mode"] == "daily":
        return _daily_index(now.date())

    step = int((time.monotonic() - _cycle_epoch) * 1000 // max(1000, _state["dwell"]))
    return step % len(MESSAGES)

HERE = HERE_DIR


CONTROL_PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>On-Air Remote</title>
<style>
  :root { --ground:#0A0C0F; --ground-2:#151A20; --line:#242C36; --ink:#E7ECF3; --ink-dim:#8A94A3; }
  * { box-sizing:border-box; margin:0; padding:0; -webkit-tap-highlight-color:transparent; }
  body {
    background:var(--ground); color:var(--ink); min-height:100vh;
    font-family:'Segoe UI',system-ui,-apple-system,sans-serif;
    padding:20px 16px calc(20px + env(safe-area-inset-bottom));
  }
  h1 { font-size:.78rem; letter-spacing:.22em; text-transform:uppercase;
       color:var(--ink-dim); font-weight:600; margin-bottom:14px; }
  .grid { display:grid; gap:10px; grid-template-columns:1fr; }
  @media (min-width:520px) { .grid { grid-template-columns:1fr 1fr; } }
  button {
    display:flex; flex-direction:column; align-items:flex-start; gap:4px;
    width:100%; min-height:74px; padding:14px 16px; cursor:pointer;
    background:var(--ground-2); color:var(--ink);
    border:1px solid var(--line); border-left:4px solid var(--c,#555);
    border-radius:8px; text-align:left; font:inherit;
    transition:background .12s ease, border-color .12s ease;
  }
  button:active { background:#1E252D; }
  button[aria-pressed="true"] { background:#1B2129; border-color:var(--c); }
  button[aria-pressed="true"] .t { color:var(--c); }
  .t { font-size:1.06rem; font-weight:650; letter-spacing:.01em; line-height:1.15; }
  .s { font-size:.8rem; color:var(--ink-dim); font-family:ui-monospace,Consolas,monospace; }
  .modes { display:flex; gap:10px; margin-bottom:16px; }
  .modes button { flex:1; min-height:58px; justify-content:center; align-items:center; }
  #daily { border-left-color:#61DBD9; }
  #cycle { border-left-color:#A6E22E; }
  .modes .t { font-size:.95rem; letter-spacing:.14em; text-transform:uppercase; }
  #status { margin-top:18px; font-size:.78rem; color:var(--ink-dim);
            font-family:ui-monospace,Consolas,monospace; text-align:center; }
</style></head><body>
<h1>On-Air Remote</h1>
<div class="modes">
  <button id="daily"><span class="t">Status of the day</span></button>
  <button id="cycle"><span class="t">Cycle all</span></button>
</div>
<div class="grid" id="grid"></div>
<div id="status">loading…</div>
<script>
var MSGS = [], cur = null;

function render() {
  var g = document.getElementById("grid");
  g.innerHTML = "";
  MSGS.forEach(function (m, i) {
    var b = document.createElement("button");
    b.style.setProperty("--c", "rgb(" + m.rgb + ")");
    b.setAttribute("aria-pressed", String(cur && cur.mode === "pinned" && cur.index === i));
    b.innerHTML = '<span class="t"></span><span class="s"></span>';
    b.querySelector(".t").textContent = m.title;
    b.querySelector(".s").textContent = m.sub || "";
    b.onclick = function () { send({ mode: "pinned", index: i }); };
    g.appendChild(b);
  });
  document.getElementById("cycle").setAttribute("aria-pressed", String(cur && cur.mode === "cycle"));
  document.getElementById("daily").setAttribute("aria-pressed", String(cur && cur.mode === "daily"));
  var line = "offline";
  if (cur && cur.mode === "cycle") line = "cycling all " + MSGS.length;
  else if (cur && cur.mode === "daily")
    line = "status of the day" + (cur.season ? " · " + cur.season : "") +
           " · " + (MSGS[cur.showing] || {}).title;
  else if (cur)
    line = "pinned · " + MSGS[cur.index].title +
           (cur.pin_expires ? " · until midnight" : "");
  document.getElementById("status").textContent = line;
}

function send(body) {
  fetch("/set", { method: "POST", headers: { "Content-Type": "application/json" },
                  body: JSON.stringify(body) })
    .then(function (r) { return r.json(); })
    .then(function (d) { cur = d; render(); })
    .catch(function () { document.getElementById("status").textContent = "sign unreachable"; });
}

document.getElementById("cycle").onclick = function () { send({ mode: "cycle" }); };
document.getElementById("daily").onclick = function () { send({ mode: "daily" }); };

function load() {
  fetch("/state", { cache: "no-store" })
    .then(function (r) { return r.json(); })
    .then(function (d) { MSGS = d.messages; cur = d; render(); })
    .catch(function () { document.getElementById("status").textContent = "sign unreachable"; });
}
load();
setInterval(load, 5000);
</script></body></html>
"""


def ptt_watch(host, port, index, period=0.25):
    """Pin the sign to ON AIR while the rig is keyed, via hamlib rigctld.

    Transmitting always wins — whatever you had pinned, the sign says ON AIR
    while you are actually on the air, because that is the one thing it must
    never get wrong. On unkey it restores exactly what was showing before,
    rather than dumping you back to the cycle.
    """
    global _ptt_owned, _ptt_prev
    import socket
    import time

    was = None
    while True:
        try:
            sock = socket.create_connection((host, port), timeout=3)
            sock.settimeout(3)
            with sock:
                while True:
                    sock.sendall(b"\\get_ptt\n")
                    reply = sock.recv(64).decode("utf-8", "replace").strip()
                    first = reply.split("\n")[0].strip()
                    keyed = first.isdigit() and int(first) > 0

                    if keyed != was:
                        was = keyed
                        with _lock:
                            if keyed:
                                if not _ptt_owned:
                                    _ptt_prev = (_state["mode"], _state["index"])
                                _ptt_owned = True
                                _state["mode"] = "pinned"
                                _state["index"] = index
                            elif _ptt_owned:
                                _ptt_owned = False
                                mode, idx = _ptt_prev or ("cycle", 0)
                                _state["mode"] = mode
                                _state["index"] = idx
                                _ptt_prev = None
                    time.sleep(period)
        except Exception:
            was = None
            time.sleep(3)


def _bulb_reads_as(st, want, tol=12):
    """True only if a status read shows the bulb on and holding `want`.

    Handles both Tuya bulb layouts: type A (dps 1/2/5, colour as rrggbb...)
    and type B (dps 20/21/24, colour as hhhhssssvvvv).
    """
    import colorsys
    dps = (st or {}).get("dps") or {}
    a = "1" in dps
    if dps.get("1" if a else "20") is not True:
        return False
    kind, rgb = want
    if dps.get("2" if a else "21") != kind:
        return False
    if kind == "white":
        return True
    raw = dps.get("5" if a else "24") or ""
    try:
        if a:
            got = (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
        else:
            h, s, v = int(raw[0:4], 16), int(raw[4:8], 16), int(raw[8:12], 16)
            got = tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h / 360, s / 1000, v / 1000))
    except ValueError:
        return False
    return all(abs(x - y) <= tol for x, y in zip(got, rgb))


def bulb_watch(dev_id, key, ip, version, recheck=30.0):
    """Hold a Tuya colour bulb on the colour of whatever the sign is showing.

    Every change is read back from the bulb, and the bulb is re-read every
    `recheck` seconds. A bulb switched off at the wall comes back WHITE, so a
    watcher that only wrote on change would leave the door wrong until the next
    status change; the recheck is what puts it right on its own.

    A bulb that cannot be read is reported NOT ok in /state, never as holding
    the colour it was last sent. The sign never waits on the bulb.
    """
    global _bulb
    try:
        import tinytuya
    except ImportError as e:
        with _lock:
            _bulb = {"enabled": True, "ok": False, "error": f"tinytuya not importable: {e}"}
        print(f"bulb    DISABLED: tinytuya not importable ({e})", flush=True)
        return

    applied = None      # the index last CONFIRMED on the bulb, not merely sent
    last_check = 0.0
    fails = 0
    dev = None

    while True:
        with _lock:
            idx = _current_index_locked()
        m = MESSAGES[idx]
        # A message may carry "bulb_rgb" when the screen colour and the bulb
        # colour cannot be the same value. Brown is the case that forced it: a
        # lamp emits no brown, only dim orange, and the dim RGB that gets
        # closest on the bulb is too dark to read as text on the screen.
        want = ("white", None) if m.get("bulb") == "white" else \
               ("colour", tuple(int(x) for x in (m.get("bulb_rgb") or m["rgb"]).split()))
        now = time.monotonic()
        if idx == applied and now - last_check < recheck:
            time.sleep(0.3)
            continue
        try:
            if not ip:
                found = tinytuya.find_device(dev_id) or {}
                ip = found.get("ip")
                if not ip:
                    raise RuntimeError("bulb not found on the LAN by scan")
            if dev is None:
                dev = tinytuya.BulbDevice(dev_id, ip, key, version=version)
                dev.set_socketTimeout(3)
                dev.set_socketRetryLimit(1)
            st = dev.status()        # also teaches tinytuya the bulb layout
            if "dps" not in (st or {}):
                raise RuntimeError(f"no status from bulb at {ip}: {str(st)[:120]}")
            if not _bulb_reads_as(st, want):
                dev.turn_on()
                if want[0] == "white":
                    dev.set_white_percentage(100, 0)
                else:
                    dev.set_colour(*want[1])
                time.sleep(0.4)
                st = dev.status()
                if not _bulb_reads_as(st, want):
                    raise RuntimeError(f"bulb did not take {want}: {str((st or {}).get('dps'))[:160]}")
            applied, last_check, fails = idx, now, 0
            with _lock:
                _bulb = {"enabled": True, "ok": True, "ip": ip,
                         "holding": m["title"], "checked": int(time.time())}
        except Exception as e:
            fails += 1
            applied, dev = None, None
            with _lock:
                _bulb = {"enabled": True, "ok": False, "ip": ip, "error": str(e)[:200],
                         "fails": fails, "checked": int(time.time())}
            print(f"bulb    FAIL ({fails}) at {ip}: {e}", flush=True)
            if fails % 3 == 0:
                ip = None    # DHCP may have moved it; rescan by id next pass
            time.sleep(min(30, 2 * fails))


def weather_watch(station_url=None, lat=None, lon=None,
                  station_every=60.0, forecast_every=900.0):
    """Keep the outside conditions fresh without ever blocking the sign.

    Two clocks, because the two sources deserve different ones: the station is
    on the LAN and costs nothing, so once a minute; the NWS is someone else's
    service, so once every fifteen. Both reads happen HERE, in a daemon thread,
    so a slow or hung source delays the weather and never the door.

    A source that fails leaves its own half marked not ok, with the reason, and
    the other half keeps working. A station reading older than weather.STALE_S
    is marked stale rather than served as current: the whole point of putting
    numbers on a wall is that someone trusts them, so a number nobody can date
    is worse than no number.
    """
    global _weather
    try:
        import weather as wx
    except Exception as exc:
        _weather = {"enabled": False, "error": f"weather module not importable: {exc}"}
        print(f"weather DISABLED: {_weather['error']}", flush=True)
        return

    station, forecast = {"ok": False, "error": "not read yet"}, {"ok": False, "error": "not read yet"}
    station_at = forecast_at = 0.0

    while True:
        now = time.time()
        try:
            if now - station_at >= station_every:
                station = wx.read_station(station_url)
                station_at = now
            if now - forecast_at >= forecast_every:
                forecast = wx.read_forecast(lat, lon)
                forecast_at = now

            shown = dict(station)
            age = time.time() - station_at
            shown["stale"] = bool(station.get("ok")) and age > wx.STALE_S

            _weather = {
                "enabled": True,
                "line": wx.summarize(shown, forecast),
                "alert": forecast.get("alert"),
                "stale": shown["stale"],
                "station": shown,
                "forecast": forecast,
                "station_age_s": int(age),
            }
        except Exception as exc:
            # A sign that goes dark because the weather thread tripped is a
            # worse failure than a sign with no weather on it.
            _weather = {"enabled": True, "line": None, "error": f"weather loop: {exc}"}
        time.sleep(5)


def _page_build():
    """A token that changes when the kiosk page on disk changes.

    THE FAILURE THIS CLOSES. A screen loads the page once and then polls /state
    forever, so a change to the HTML reaches nobody: on 2026-12-22 the weather
    went live on the server and both screens kept running the page they had
    loaded hours earlier, with no element to put it in. Nothing was broken and
    nothing showed, which is the worst shape a fault can take.

    Fails toward NOT reloading. If the file cannot be stat'd this returns None
    and the page leaves itself alone, because a reload loop on a wall sign is a
    far worse fault than a stale page: one is unreadable, the other is merely
    behind.
    """
    try:
        st = os.stat(os.path.join(HERE, "onair-kiosk.html"))
        return f"{int(st.st_mtime)}-{st.st_size}"
    except OSError:
        return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet; this runs headless on a wall
        pass

    def _note_client(self, path):
        ip = self.client_address[0] if self.client_address else "?"
        with _lock:
            _clients[ip] = {"last": time.time(), "path": path,
                            "agent": (self.headers.get("User-Agent") or "")[:80]}

    def _send(self, code, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode("utf-8"), "application/json")

    def _snapshot(self):
        with _lock:
            s = dict(_state)
            s["showing"] = _current_index_locked()
            s["bulb"] = dict(_bulb)
            s["weather"] = dict(_weather)
            s["page_build"] = _page_build()
            now, tz = _now_local()
            s["tz"] = tz
            s["local_date"] = now.date().isoformat()
            active = [n for n in SEASONS if _in_season(n, now.date())]
            s["season"] = ", ".join(active) or None
            now_e = time.time()
            s["clients"] = sorted(
                ({"ip": ip, "seconds_ago": int(now_e - c["last"]),
                  "path": c["path"], "agent": c["agent"]}
                 for ip, c in _clients.items()),
                key=lambda c: c["seconds_ago"])
            s["packs"] = PACKS_LOADED
            s["packs_bad"] = PACKS_BAD
            s["pin_expires"] = (
                datetime.datetime.fromtimestamp(s["pin_until"]).strftime("%Y-%m-%d %H:%M")
                if s.get("pin_until") else None)
        s["messages"] = MESSAGES
        return s

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        self._note_client(path)

        if path == "/":
            page = os.path.join(HERE, "onair-kiosk.html")
            if not os.path.exists(page):
                self._send(500, b"onair-kiosk.html not found next to this script", "text/plain")
                return
            with open(page, "rb") as fh:
                self._send(200, fh.read(), "text/html; charset=utf-8")
            return

        if path == "/control":
            self._send(200, CONTROL_PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path == "/state":
            self._json(self._snapshot())
            return

        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if self.path.split("?", 1)[0].rstrip("/") != "/set":
            self._send(404, b"not found", "text/plain")
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            self._json({"error": "bad json"}, 400)
            return

        mode = body.get("mode")
        if mode not in ("cycle", "pinned", "daily"):
            self._json({"error": "mode must be 'cycle', 'pinned' or 'daily'"}, 400)
            return

        global _ptt_owned, _ptt_prev, _cycle_epoch
        with _lock:
            # You just chose deliberately; drop any pending radio restore.
            _ptt_owned = False
            _ptt_prev = None
            if mode == "cycle":
                _cycle_epoch = time.monotonic()   # resuming starts from the top
            _state["mode"] = mode
            _state["pin_until"] = None
            if mode == "pinned":
                try:
                    idx = int(body.get("index"))
                except (TypeError, ValueError):
                    self._json({"error": "index required when pinning"}, 400)
                    return
                if not 0 <= idx < len(MESSAGES):
                    self._json({"error": "index out of range"}, 400)
                    return
                _state["index"] = idx
                # Your pick owns the sign until midnight, then the day takes over.
                _state["pin_until"] = _next_local_midnight(_now_local()[0])

        self._json(self._snapshot())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--rigctld", metavar="HOST:PORT",
                    help="poll hamlib rigctld and auto-pin ON AIR while keyed, e.g. 127.0.0.1:4532")
    ap.add_argument("--ptt-index", type=int, default=0,
                    help="which MESSAGES entry to show while transmitting (default 0)")
    ap.add_argument("--bulb", metavar="NAME",
                    help="Tuya colour bulb to hold on the sign's colour, by its Smart Life name")
    ap.add_argument("--bulb-ip", help="bulb LAN address (scanned for by id if omitted)")
    ap.add_argument("--bulb-version", type=float, default=3.3)
    ap.add_argument("--weather-station", default=None, metavar="URL",
                    help="an ESPHome weather station's SSE stream on your LAN, "
                         "e.g. http://192.0.2.10/events (optional)")
    ap.add_argument("--weather-lat", type=float, default=None, metavar="LAT",
                    help="your latitude, for the US National Weather Service "
                         "forecast (optional; US only)")
    ap.add_argument("--weather-lon", type=float, default=None, metavar="LON",
                    help="your longitude, paired with --weather-lat")
    ap.add_argument("--no-weather", dest="weather", action="store_false",
                    help="do not read the weather station or the forecast")
    ap.add_argument("--bulb-devices", default=os.path.join(HERE, "secrets", "tuya-devices.json"),
                    help="0600 JSON of name/id/key pulled from the Tuya cloud")
    args = ap.parse_args()

    if args.bulb:
        global _bulb
        try:
            with open(args.bulb_devices) as fh:
                dev = next(d for d in json.load(fh) if d.get("name") == args.bulb)
        except (OSError, ValueError, StopIteration) as e:
            with _lock:
                _bulb = {"enabled": True, "ok": False,
                         "error": f"bulb {args.bulb!r} not in {args.bulb_devices}: {type(e).__name__}"}
            print(f"bulb    DISABLED: {_bulb['error']}", flush=True)
        else:
            threading.Thread(target=bulb_watch,
                             args=(dev["id"], dev["key"], args.bulb_ip, args.bulb_version),
                             daemon=True).start()
            print(f"bulb    {args.bulb!r} at {args.bulb_ip or 'scan'} follows the sign", flush=True)

    if args.weather and (args.weather_station or
                         (args.weather_lat is not None and args.weather_lon is not None)):
        threading.Thread(
            target=weather_watch,
            kwargs={"station_url": args.weather_station,
                    "lat": args.weather_lat, "lon": args.weather_lon},
            daemon=True).start()
    elif args.weather:
        print("weather OFF: no --weather-station and no --weather-lat/--weather-lon",
              flush=True)
        print("weather station + NWS forecast follow the sign", flush=True)
    else:
        print("weather DISABLED (--no-weather)", flush=True)

    if args.rigctld:
        rc_host, _, rc_port = args.rigctld.partition(":")
        t = threading.Thread(target=ptt_watch,
                             args=(rc_host or "127.0.0.1", int(rc_port or 4532), args.ptt_index),
                             daemon=True)
        t.start()
        print(f"ptt     rigctld {rc_host}:{rc_port} -> '{MESSAGES[args.ptt_index]['title']}'")

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"sign    http://{args.host}:{args.port}/")
    print(f"remote  http://{args.host}:{args.port}/control")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()
