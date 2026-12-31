"""GATE: the sign's bottom band sits on exactly two columns.

THE FAILURE THIS CATCHES, in prose first.

The peak wind went in between the mode and the clock on a `space-between`
flex row. That put three items at three unrelated x positions, none lining up
with the weather on the line above, and the operator's word for it was "its
all over". Fixing it by eye fixed it twice and missed a third: with the peak
far wider than the clock, the clock was still left-aligned inside its own
column and sat stranded in the middle of the row. A screenshot read as
"roughly right" each time. Pixels do not.

So the gate asserts the property, not the appearance:

  1. One LEFT margin. The weather and the mode start at the same x.
  2. One RIGHT margin. The peak and the clock END at the same x.
  3. No THIRD position. Every item in the band begins at the left margin or
     belongs to the right column. This is the one that catches the stranded
     clock, because a clock floating mid-row satisfies 1 and 2 by not being
     tested at all.
  4. The forecast is never squeezed. When the peak cannot fit beside it, the
     peak goes and the forecast stays on ONE line -- a wrapped forecast grows
     the footer upward into the message.

It measures the REAL onair-kiosk.html, unmodified, in a real 1024x768 layout,
through a same-origin frame that reads the live boxes. It never reimplements
the layout, so it cannot agree with a broken page by sharing its bug.

NOT MEASURED: how any of this looks on the actual panels (that is a photo, not
a number); font fallback on the Pi, which renders DejaVu where this box may
not; colour, brightness and the reading order they carry; and whether the
numbers the band shows are true, which is test_wind's job.
"""
import json, re, os, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
HTML = os.path.join(os.path.dirname(HERE), "onair-kiosk.html")


def find_chrome():
    """Chrome renders the page; without one there is no measurement, and a
    gate with no measurement must refuse rather than report a pass."""
    env = os.environ.get("ONAIR_CHROME")
    if env:
        if not os.path.exists(env):
            raise SystemExit("REFUSED: ONAIR_CHROME=%r does not exist." % env)
        return env
    import shutil
    for name in ("google-chrome", "chromium", "chromium-browser",
                 "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    for guess in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/chromium-browser", "/usr/bin/chromium",
        "/usr/bin/google-chrome",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        if os.path.exists(guess):
            return guess
    raise SystemExit(
        "REFUSED: no Chrome or Chromium found, so the layout cannot be "
        "measured. Install one, or point ONAIR_CHROME at it. This gate does "
        "not pass when it cannot measure.")

# (name, viewport, weather line or None, wind line or None, season, peak_must_show)
CASES = [
    ("ordinary 4:3",      (1024, 768),
     "43\u00b0F \u00b7 SW 4 mph \u00b7 rain 61% by 18:00", "gust SW 8 mph 14:08",
     "newyear", True),
    ("alert + long label", (1024, 768),
     "47\u00b0F \u00b7 ESE 1 mph \u00b7 WINTER WEATHER ADVISORY", "gust WNW 148 mph 23:57",
     "halloween, nightmare", True),
    ("no forecast",        (1024, 768),
     None, "gust NNE 31 mph 03:40", None, True),
    ("nothing configured", (1024, 768), None, None, None, False),
    # THE CONTROL for the overflow guard: too long to share the row at 4:3.
    ("overflow 4:3",       (1024, 768),
     "47\u00b0F \u00b7 ESE 1 mph \u00b7 WINTER STORM WARNING UNTIL 4 AM", "gust WNW 148 mph 23:57",
     "halloween, nightmare", False),
    # The same line on the 16:9 TV, where it DOES fit. If the guard fires here
    # too it is firing on the text, not on the measurement.
    ("overflow 16:9",      (1920, 1080),
     "47\u00b0F \u00b7 ESE 1 mph \u00b7 WINTER STORM WARNING UNTIL 4 AM", "gust WNW 148 mph 23:57",
     "halloween, nightmare", True),
]

MEASURE = """<!doctype html><meta charset="utf-8"><title>pending</title>
<style>html,body{margin:0;padding:0;overflow:hidden}iframe{border:0;display:block}</style>
<iframe id="f" src="/kiosk?c=%s" width="%d" height="%d"></iframe>
<script>
// Reads the REAL page's live boxes. No part of the layout is recomputed here:
// a measurement that shares the subject's code agrees with its bugs.
function go(n) {
  var d = document.getElementById("f").contentDocument;
  var wx = d.getElementById("wx"), pk = d.getElementById("peak"),
      lk = d.getElementById("link"), ck = d.getElementById("clock");
  // Wait for a signal ONLY the server can produce. The first version waited
  // for the clock, which the page fills from its own tick() before any fetch
  // resolves, so every case measured the page as it looked before /state
  // arrived -- and reported that as a layout result.
  var lt = d.getElementById("linktext");
  if (!wx || !ck || !lt || lt.textContent.trim() === "cycling") {
    if (n > 80) { document.title = "M" + JSON.stringify(
      { error: "the page never took server state (linktext still 'cycling')" });
      return; }
    return setTimeout(function(){ go(n+1); }, 100);
  }
  function box(e) {
    if (!e) return null;
    var s = getComputedStyle(e);
    if (s.display === "none") return null;
    var r = e.getBoundingClientRect();
    if (!r.width && !e.textContent.trim()) return null;
    return { l: Math.round(r.left), r: Math.round(r.right),
             t: Math.round(r.top), h: Math.round(r.height),
             text: e.textContent.trim(),
             lh: Math.round(parseFloat(s.lineHeight) || r.height) };
  }
  document.title = "M" + JSON.stringify({
    wx: box(wx), peak: box(pk), link: box(lk), clock: box(ck),
    vw: d.documentElement.clientWidth
  });
}
document.getElementById("f").addEventListener("load", function(){ go(0); });
</script>
"""

class Srv(BaseHTTPRequestHandler):
    cases = {}
    break_as = None
    def log_message(self, *a): pass
    def _send(self, body, ctype):
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        u = urlparse(self.path)
        key = (parse_qs(u.query).get("c") or [None])[0]
        if key is None:
            ref = self.headers.get("Referer") or ""
            key = (parse_qs(urlparse(ref).query).get("c") or [None])[0]
        if u.path in ("/state", "/measure") and key not in Srv.cases:
            # Never default. A silent default made four renders of one case
            # look like four cases.
            self.send_response(400); self.end_headers()
            self.wfile.write(b"unknown case"); return
        if u.path == "/state":
            c = Srv.cases[key]
            self._send(json.dumps({
                "showing": 0, "mode": "daily", "dwell": 8000, "season": c["season"],
                "messages": [{"title": "ON AIR", "sub": "session live, do not knock",
                              "rgb": "255 43 54"}],
                "weather": ({"line": c["wx"], "alert": True, "stale": False}
                            if c["wx"] else None),
                "wind": ({"line": c["wind"]} if c["wind"] else None),
                "page_build": "gate", "pin_expires": None,
            }).encode(), "application/json"); return
        if u.path == "/measure":
            c = Srv.cases[key]
            self._send((MEASURE % (key, c["vp"][0], c["vp"][1])).encode(),
                       "text/html; charset=utf-8"); return
        with open(HTML, "rb") as fh:
            page = fh.read()
        if Srv.break_as:
            # The negative controls. Each re-breaks the page in the exact way
            # the layout was broken before, by overriding its CSS rather than
            # by editing the file, so the subject stays the real page.
            hurt = {
              # the stranded clock: the bug a screenshot read as "roughly right"
              "clock": b"#clock { justify-self: start; }",
              # the original: one flex row, space-between, three x positions
              "flex":  b"#band { display: flex; justify-content: space-between;"
                       b" align-items: center; }",
            }.get(Srv.break_as)
            if hurt is not None:
                page = page.replace(b"</body>",
                                    b"<style>" + hurt + b"</style></body>")
            elif Srv.break_as == "wrap":
                # The overflow guard is JavaScript, so CSS cannot disable it: a
                # first attempt to break it with a style rule changed nothing
                # and the gate "passed" a control. Break the guard's own line.
                live = b'if (needs > elWx.clientWidth + 1) elPeak.textContent = "";'
                if live not in page:
                    raise SystemExit(
                        "REFUSED: the 'wrap' control could not find the guard "
                        "it is meant to disable. A control that does not touch "
                        "its subject proves nothing.")
                page = page.replace(live, b'/* guard disabled by control */;')
            else:
                raise SystemExit("REFUSED: unknown control %r" % Srv.break_as)
        self._send(page, "text/html; charset=utf-8")

def measure(port, key, vp, profile):
    out = subprocess.run(
        [find_chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars",
         "--force-device-scale-factor=1",
         "--window-size=%d,%d" % (vp[0], vp[1] + 140),
         "--virtual-time-budget=6000", "--user-data-dir=" + profile, "--dump-dom",
         "http://127.0.0.1:%d/measure?c=%s" % (port, key)],
        capture_output=True, text=True, timeout=90)
    m = re.search(r"<title>M(\{.*?\})</title>", out.stdout, re.S)
    if not m:
        raise SystemExit("REFUSED: could not read a measurement for %r. A gate "
                         "that cannot measure must fail, never pass." % key)
    got = json.loads(m.group(1))
    if got.get("error"):
        raise SystemExit("REFUSED on case %r: %s. A gate that cannot measure "
                         "must fail, never pass." % (key, got["error"]))
    return got

def main():
    broken = None
    for a in sys.argv[1:]:
        if a.startswith("--break="):
            broken = a.split("=", 1)[1]
    if broken is not None and broken not in ("clock", "flex", "wrap"):
        raise SystemExit("REFUSED: unknown control %r (clock, flex, wrap)" % broken)
    Srv.break_as = broken
    fails, checks = [], 0
    def ck(ok, what, detail=""):
        nonlocal checks
        checks += 1
        print(("  PASS  " if ok else "  FAIL  ") + what + ("   " + detail if detail else ""))
        if not ok: fails.append(what)

    for i, (name, vp, wx, wind, season, peak_must) in enumerate(CASES):
        Srv.cases[str(i)] = dict(vp=vp, wx=wx, wind=wind, season=season)

    srv = HTTPServer(("127.0.0.1", 0), Srv)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp(prefix="bandgate")

    if broken:
        print("NEGATIVE CONTROL %r: this run MUST fail.\n" % broken)

    for i, (name, vp, wx, wind, season, peak_must) in enumerate(CASES):
        print("=== %s  %dx%d ===" % (name, vp[0], vp[1]))
        m = measure(port, str(i), vp, os.path.join(tmp, "p%d" % i))
        ck(m["vw"] == vp[0], "the frame really is %d css px wide" % vp[0],
           "[got %s]" % m["vw"])

        present = {k: m[k] for k in ("wx", "peak", "link", "clock") if m[k]}
        ck("link" in present and "clock" in present,
           "the mode and the clock are always on the sign")

        # 4. the guard: the peak shows only when it genuinely fits
        ck(("peak" in present) == peak_must,
           "the peak %s here" % ("shows" if peak_must else "steps aside"),
           "[%s]" % (present.get("peak", {}).get("text") or "absent"))

        # 1. one left margin
        if "wx" in present:
            ck(present["wx"]["l"] == present["link"]["l"],
               "weather and mode share the left margin",
               "[%d vs %d]" % (present["wx"]["l"], present["link"]["l"]))

        # 2. one right margin
        if "peak" in present:
            ck(present["peak"]["r"] == present["clock"]["r"],
               "peak and clock share the right margin",
               "[%d vs %d]" % (present["peak"]["r"], present["clock"]["r"]))

        # 3. no third x position -- the stranded clock
        left = present["link"]["l"]
        right = present["clock"]["r"]
        strays = [k for k, b in present.items()
                  if b["l"] != left and b["r"] != right]
        ck(not strays, "nothing sits at a third position",
           "[strays: %s]" % (strays or "none"))

        # 4b. the forecast is never squeezed onto two lines.
        #
        # Measured against the CLOCK, which carries the same font at the same
        # size and is always exactly one line. The first version of this check
        # compared the weather's height to its own computed line-height, which
        # is `normal` and so parses to NaN: the fallback made it compare the
        # box to itself, and a two-line forecast passed. An assertion that
        # cannot fail is not an assertion, so this one is proved by a control
        # (--break=wrap) that puts the forecast on two lines.
        if "wx" in present:
            one = present["clock"]["h"]
            ck(one > 0, "the one-line reference has a height",
               "[clock %dpx]" % one)
            ck(present["wx"]["h"] <= one + 2,
               "the forecast stays on one line",
               "[%dpx tall, one line is %dpx]" % (present["wx"]["h"], one))
        print("")

    print("not measured: how this looks on the real panels; the Pi's font "
          "fallback; colour and the reading order it carries; and whether the "
          "numbers shown are true, which is test_wind's job.")
    if broken:
        # Inverted: a control that does not get caught is the real failure.
        if fails:
            print("\nCONTROL %r CAUGHT: %d of %d checks failed, as they must."
                  % (broken, len(fails), checks))
            for f in sorted(set(fails)): print("    - " + f)
            return 0
        print("\nCONTROL %r ESCAPED: the gate passed a page it must reject. "
              "The gate is broken, not the page." % broken)
        return 1
    if fails:
        print("\nGATE FAILED: %d of %d checks\n  - %s" %
              (len(fails), checks, "\n  - ".join(fails)))
        return 1
    print("\nGATE PASSED: %d checks across %d layouts." % (checks, len(CASES)))
    return 0

if __name__ == "__main__":
    sys.exit(main())
