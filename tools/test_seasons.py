"""Gate on the sign's message library and its season windows.

    python tools/test_seasons.py

Controls, each of which MUST fail. A gate that has never failed anything is
not a gate, and every one of these is a bug this library actually had:

    --control one-message      every day shows the same thing
    --control empty-season     a live window with nothing to show
    --control unknown-season   a message tagged with a season that is not a window
    --control short-window     a window shorter than its pack, so most of the
                               pack is never seen (new year, before 2027-01-01)
    --control overlap          a short window laid over a long one, so the
                               messages that must land on a particular night
                               are outvoted by the pool they were merged into

What it measures, in prose, because the checks are transcriptions of it:

 1. Every window that can go live has something to show in it.
 2. Every message's season is a real window, or it can never be shown at all.
 3. No message two days running, over five years of real dates.
 4. The walk actually varied. Two readings from a frozen instrument agree, so
    agreement on its own proves nothing.
 5. EVERY SEASON SHOWS MOST OF ITS MESSAGES. The sign shows exactly one message
    a day, so a holiday's window is a hard cap on how many of its messages can
    ever appear. This is measured by walking real dates and counting what each
    season actually showed, never by arithmetic on the window, because the
    day's pool is the union of every live season and a message competes with
    everything else in it.
"""
import sys, os, datetime, importlib.util

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "srv", os.path.join(HERE, "onair_server.py"))
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)

CONTROLS = ("one-message", "empty-season", "unknown-season",
            "short-window", "overlap")
control = None
if "--control" in sys.argv:
    control = sys.argv[sys.argv.index("--control") + 1]
    if control not in CONTROLS:
        raise SystemExit("REFUSED: unknown control %r (%s)"
                         % (control, ", ".join(CONTROLS)))

if control == "one-message":
    srv.MESSAGES = [{"title": "ONLY ONE", "sub": "", "rgb": "1 1 1"}]
elif control == "empty-season":
    srv.SEASONS = dict(srv.SEASONS, groundhog=((2, 2), (2, 2)))
elif control == "unknown-season":
    srv.MESSAGES = srv.MESSAGES + [{"title": "TYPO", "sub": "", "rgb": "1 1 1",
                                    "season": "chrismas"}]
elif control == "short-window":
    srv.SEASONS = dict(srv.SEASONS, newyear=((12, 26), (1, 2)))
elif control == "overlap":
    srv.SEASONS = dict(srv.SEASONS, yearend=((12, 29), (1, 1)),
                       newyear=((12, 26), (1, 15)))

findings, not_measured = [], []

# 1 + 2 --------------------------------------------------------------------
for name in srv.SEASONS:
    if not any(m.get("season") == name for m in srv.MESSAGES):
        findings.append("season %r is a live window with 0 messages: the sign "
                        "would name a season it cannot display" % name)

known = set(srv.SEASONS)
for m in srv.MESSAGES:
    s = m.get("season")
    if s and s not in known:
        findings.append("%r carries season %r, which is not a window: it can "
                        "never be shown" % (m["title"], s))

# 3 + 4 + 5 ----------------------------------------------------------------
FROM, TO = datetime.date(2026, 1, 1), datetime.date(2031, 1, 1)
day, prev, repeats, pools = FROM, None, [], {}
runs = {}                      # season -> list of {first, last, shown, total}
open_run = {}

while day < TO:
    idx = srv._daily_index(day)
    if idx == prev:
        repeats.append(str(day))
    prev = idx
    pool = srv._pool_for(day)
    pools.setdefault(len(pool), str(day))

    shown_season = srv.MESSAGES[idx].get("season")
    for name in srv.SEASONS:
        live = srv._in_season(name, day)
        if live:
            r = open_run.get(name)
            if r is None:
                r = open_run[name] = {"first": day, "last": day, "shown": set()}
            r["last"] = day
            if shown_season == name:
                r["shown"].add(idx)
        elif name in open_run:
            runs.setdefault(name, []).append(open_run.pop(name))
    day += datetime.timedelta(days=1)

for name, r in open_run.items():                 # still live at the walk's end
    runs.setdefault(name, []).append(r)

if repeats:
    findings.append("%d days show the same message as the day before "
                    "(first: %s)" % (len(repeats), repeats[0]))

if len(pools) < 2:
    findings.append("every day drew from a pool of the same size: the season "
                    "walk never changed, so this measured nothing")

print("library      %d messages" % len(srv.MESSAGES))
print("windows      %s" % ", ".join(sorted(srv.SEASONS)))
print("pool sizes   %s" % dict(sorted(pools.items())))
print()
print("what each season actually showed, %s to %s:" % (FROM, TO))

for name in sorted(srv.SEASONS):
    total = sum(1 for m in srv.MESSAGES if m.get("season") == name)
    if not total:
        continue                                 # already a finding above
    # A run clipped by the walk's edge understates what the season shows, so
    # it is not evidence either way and is left out rather than counted.
    whole = [r for r in runs.get(name, [])
             if r["first"] > FROM and r["last"] < TO - datetime.timedelta(days=1)]
    if len(whole) < 3:
        not_measured.append("season %r: only %d complete runs inside the walk, "
                            "too few to measure coverage" % (name, len(whole)))
        print("  %-14s NOT MEASURED (%d complete runs)" % (name, len(whole)))
        continue
    worst = min(whole, key=lambda r: len(r["shown"]))
    frac = len(worst["shown"]) / float(total)
    days = (worst["last"] - worst["first"]).days + 1
    print("  %-14s %2d of %2d messages in its worst year (%d-day window, %s)  %3.0f%%"
          % (name, len(worst["shown"]), total, days, worst["first"], frac * 100))
    if frac < 0.5:
        missed = sorted(srv.MESSAGES[i]["title"]
                        for i in range(len(srv.MESSAGES))
                        if srv.MESSAGES[i].get("season") == name
                        and i not in worst["shown"])
        findings.append(
            "season %r shows only %d of its %d messages in the %d days from "
            "%s: the majority of what is written for it is never seen. "
            "Never shown that year: %s"
            % (name, len(worst["shown"]), total, days, worst["first"],
               ", ".join(missed[:6]) + (", ..." if len(missed) > 6 else "")))

today = datetime.date.today()
pool_today = srv._pool_for(today)
print()
print("today        %s -> %d messages, seasons %s"
      % (today, len(pool_today),
         sorted({srv.MESSAGES[i].get("season") or "general" for i in pool_today})))
print()

for n in not_measured:
    print("  NOT MEASURED  %s" % n)
for f in findings:
    print("  FAIL  %s" % f)

if findings or not_measured:
    print("\nFAIL (%d findings, %d not measured)%s"
          % (len(findings), len(not_measured),
             "  [control: %s]" % control if control else ""))
    sys.exit(1)
print("PASS%s" % ("  [control: %s did NOT fail -- the gate is blind]" % control
                  if control else ""))
sys.exit(1 if control else 0)
