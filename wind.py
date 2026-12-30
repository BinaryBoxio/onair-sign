#!/usr/bin/env python3
"""Peak wind for the On-Air sign: the hardest it blew, and when.

WHAT THIS CAN HONESTLY CLAIM, AND WHAT IT CANNOT.

A weather service's "gust" is the highest THREE-SECOND wind in a period. A cup
anemometer read by an ESPHome `pulse_counter` counts switch closures and
divides by its update interval, so every value it publishes is a MEAN over
that interval, not a peak inside it. Whether this file may say "gust" therefore
depends entirely on a number in someone's firmware.

SO IT DOES NOT TAKE THAT NUMBER ON TRUST. It times the gaps between the values
arriving and reports the window it actually observed, because the alternative
was tried and failed inside one afternoon: this file was written on 2026-12-30
against a ten-second interval, correctly, with the interval in a comment, and
the firmware was reflashed to three seconds the same day. A sentence in a
docstring cannot notice that. A measurement can, and does, within a minute of
starting.

At or under GUST_S the window is a gust window and the summary says gust. Above
it the number is an average over that many seconds, which reads LOWER than a
gust for the same air, because a short burst inside a long calm window is gone
before this file sees it. `basis` and `window_s` carry whichever it is into
every summary, so the sign and the page repeat a measurement instead of a
belief.

THE INSTRUMENT HAD TO CHANGE TO MEASURE THIS. The sign already read the
station once a minute, which is plenty for "how cold is it" and useless for a
peak: the station publishes every ten seconds, so a once-a-minute reader sees
one value in six and the highest of a thin sample is systematically below the
real one. Peaks are recorded from a stream held open instead, which sees every
value the station publishes. A missed sample is invisible in the output, which
is exactly why the sampler, not the summary, had to be fixed.

NOTHING HERE REPORTS A ZERO IT DID NOT MEASURE. With no samples in a window
the answer is None with a reason, never 0 mph, because a sign reading "peak 0"
on a windy day is a lie and a sign reading nothing is merely quiet.
"""

from __future__ import annotations

import json
import os
import time

# Ten-minute buckets: a rolling twenty-four hours is 144 of them, plus the
# partial one at the live edge. The whole file is a few kilobytes, which
# matters because this lives on an SD card that must outlive the sign.
BUCKET_S = 600
WINDOW_S = 86400
KEEP = WINDOW_S // BUCKET_S + 1

# The oldest bucket can reach up to BUCKET_S before the window starts, so the
# window is twenty-four hours give or take ten minutes. Named here rather than
# left for a reader to work out, because a verdict names its own slack.
WINDOW_SLACK_S = BUCKET_S

# The all-time board. One entry per hour, so a single gale cannot fill it with
# ten readings of its own strongest ten minutes.
TOP_N = 10
TOP_SPACING_S = 3600

# At or under this many seconds between readings, each reading covers a short
# enough window to be called a gust. Three seconds is the meteorological gust
# window; four is the bar, so a station publishing nominal 3 s does not fall
# below the line on a late packet.
GUST_S = 4.0

# How many gaps to keep when measuring the publish interval. A minute or so of
# them at any plausible rate: long enough for the median to ignore a reconnect,
# short enough to follow a firmware change within a minute of it landing.
GAPS_KEPT = 40

# A reading above this is not weather. The anemometer is a reed switch, and a
# bouncing or shorted one counts closures as fast as the input filter allows,
# which would set an all-time record no wind ever beats and poison the board
# permanently. The highest surface gust ever recorded on earth is 253 mph
# (Barrow Island, 1996), so anything above this is the instrument, not the air.
SANE_MAX_MPH = 253.0


def _bucket(t):
    return int(t // BUCKET_S) * BUCKET_S


def _local_midnight(t):
    lt = time.localtime(t)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def _event(mph, at, frm):
    return {"mph": round(float(mph), 1), "at": int(at), "from": frm}


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def describe(window_s):
    """What the sign is allowed to call the number, given the window measured."""
    if window_s is None:
        return ("highest wind recorded, over a window not yet measured: "
                "whether this is a gust or an average is unknown")
    if window_s <= GUST_S:
        return ("highest %g-second gust, the window a weather service uses"
                % round(window_s, 1))
    return ("highest %g-second average wind, which reads below a 3-second gust"
            % round(window_s, 1))


class WindLog:
    """Peaks over time, small enough to keep on the card and survive a reboot.

    Every mutation happens in memory; `save` is called by the owner on its own
    clock, because the thing that must not be lost is the record, and the thing
    that must not be worn out is the card.
    """

    def __init__(self, path, keep=KEEP, top_n=TOP_N):
        self.path = path
        self.keep = keep
        self.top_n = top_n
        self.buckets = []          # [{t, mph, at, from}], oldest first
        self.top = []              # [{mph, at, from}], strongest first
        self.since = None
        self.samples = 0
        self.rejected = 0          # readings refused as not-weather
        self.gaps = []             # seconds between arrivals, for the window
        self._last_at = None
        self.dirty = False

    @property
    def window_s(self):
        """The station's publish interval, as observed rather than as declared.

        None until there are enough gaps to be sure, because a guess here
        decides whether the sign is allowed to print the word gust.
        """
        if len(self.gaps) < 5:
            return None
        return round(_median(self.gaps), 1)

    # ---- the stream feeds this ----------------------------------------

    def record(self, mph, frm=None, when=None):
        """One reading from the station. Returns True if the all-time record fell."""
        if mph is None:
            return False
        try:
            mph = float(mph)
        except (TypeError, ValueError):
            return False
        if mph != mph or mph < 0 or mph > SANE_MAX_MPH:    # NaN, negative, absurd
            self.rejected += 1
            self.dirty = True
            return False

        now = time.time() if when is None else float(when)
        if self._last_at is not None:
            gap = now - self._last_at
            # A reconnect leaves a long gap that is the network, not the
            # station's interval. The median would survive a few, but there is
            # no reason to feed it any.
            if 0 < gap <= 120:
                self.gaps.append(gap)
                del self.gaps[:-GAPS_KEPT]
        self._last_at = now
        if self.since is None:
            self.since = int(now)
        self.samples += 1
        self.dirty = True

        was = self.top[0]["mph"] if self.top else None
        self._put_bucket(mph, now, frm)
        self._put_top(mph, now, frm)
        self._prune(now)
        return was is not None and self.top and self.top[0]["mph"] > was

    def _put_bucket(self, mph, now, frm):
        t = _bucket(now)
        if self.buckets and self.buckets[-1]["t"] == t:
            b = self.buckets[-1]
            if mph > b["mph"]:
                b.update(mph=round(mph, 1), at=int(now), **{"from": frm})
            return
        # Out-of-order arrival (the clock stepped back over NTP) lands in the
        # bucket it belongs to rather than opening a new one at the end, which
        # would leave the list unsorted and the window wrong ever after.
        for b in reversed(self.buckets):
            if b["t"] == t:
                if mph > b["mph"]:
                    b.update(mph=round(mph, 1), at=int(now), **{"from": frm})
                return
            if b["t"] < t:
                break
        self.buckets.append(dict(_event(mph, now, frm), t=t))
        self.buckets.sort(key=lambda b: b["t"])

    def _put_top(self, mph, now, frm):
        mph = round(mph, 1)
        for e in self.top:
            if abs(e["at"] - now) <= TOP_SPACING_S:
                if mph > e["mph"]:
                    e.update(_event(mph, now, frm))
                    self.top.sort(key=lambda e: -e["mph"])
                return
        if len(self.top) >= self.top_n and mph <= self.top[-1]["mph"]:
            return
        self.top.append(_event(mph, now, frm))
        self.top.sort(key=lambda e: -e["mph"])
        del self.top[self.top_n:]

    def _prune(self, now):
        cut = _bucket(now) - (self.keep - 1) * BUCKET_S
        if self.buckets and self.buckets[0]["t"] < cut:
            self.buckets = [b for b in self.buckets if b["t"] >= cut]

    # ---- what the sign and the page read ------------------------------

    def _peak_since(self, start, now):
        best = None
        for b in self.buckets:
            if b["t"] + BUCKET_S <= start or b["at"] < start:
                continue
            if best is None or b["mph"] > best["mph"]:
                best = b
        return None if best is None else _event(best["mph"], best["at"], best.get("from"))

    def summary(self, now=None):
        now = time.time() if now is None else float(now)
        win = self.window_s
        out = {
            "basis": describe(win),
            "is_gust": None if win is None else win <= GUST_S,
            "window_s": win,
            "window_slack_s": WINDOW_SLACK_S,
            "since": self.since,
            "samples": self.samples,
            "rejected": self.rejected,
            "peak_24h": None,
            "peak_today": None,
            "record": self.top[0] if self.top else None,
            "top": list(self.top),
            "not_measured": [],
        }
        if win is None:
            out["not_measured"].append(
                "the station's publish interval has not been measured yet, so "
                "whether these are gusts or averages is not yet known")
        if not self.samples:
            out["not_measured"].append(
                "nothing recorded yet: the station has not been read since this "
                "sign started, so there is no peak to report")
            return out
        out["peak_24h"] = self._peak_since(now - WINDOW_S, now)
        out["peak_today"] = self._peak_since(_local_midnight(now), now)
        if out["peak_24h"] is None:
            out["not_measured"].append(
                "no reading in the last 24 hours: the station has been "
                "unreachable, so the peak is unknown, not zero")
        if self.since is not None and now - self.since < WINDOW_S:
            out["not_measured"].append(
                "recording started %d hours ago, so the 24 hour peak covers "
                "less than a full day" % int((now - self.since) / 3600))
        return out

    # ---- the card -----------------------------------------------------

    def load(self):
        """Read what the last run left. A file that cannot be understood is
        kept, not overwritten: a corrupt record is still evidence, and a sign
        that silently resets the operator's all-time record has destroyed the
        one thing here that cannot be measured again."""
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                d = json.load(fh)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            try:
                os.replace(self.path, self.path + ".unreadable")
            except OSError:
                pass
            return f"wind log unreadable, kept as {os.path.basename(self.path)}.unreadable: {exc}"
        if not isinstance(d, dict) or d.get("version") != 1:
            return f"wind log is version {d.get('version') if isinstance(d, dict) else '?'}, not 1"
        try:
            self.buckets = [b for b in d.get("buckets", [])
                            if isinstance(b, dict) and "t" in b and "mph" in b]
            self.buckets.sort(key=lambda b: b["t"])
            self.top = [e for e in d.get("top", [])
                        if isinstance(e, dict) and "mph" in e][:self.top_n]
            self.top.sort(key=lambda e: -e["mph"])
            self.since = d.get("since")
            self.samples = int(d.get("samples") or 0)
            self.rejected = int(d.get("rejected") or 0)
        except Exception as exc:
            return f"wind log could not be loaded: {exc}"
        return None

    def save(self):
        if not self.dirty:
            return None
        tmp = self.path + ".tmp"
        body = {"version": 1, "since": self.since, "samples": self.samples,
                "rejected": self.rejected, "buckets": self.buckets, "top": self.top}
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(body, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except OSError as exc:
            return f"could not write the wind log: {exc}"
        self.dirty = False
        return None


def sign_line(s):
    """The one short thing the sign has room for, or None.

    None when there is nothing honest to say, so the slot takes no space at
    all rather than printing a dash the operator has to interpret.
    """
    p = (s or {}).get("peak_24h")
    if not p:
        return None
    when = time.strftime("%H:%M", time.localtime(p["at"]))
    frm = (p.get("from") + " ") if p.get("from") else ""
    # "gust" only once the window has been measured and is short enough to
    # earn the word. Until then the neutral "peak", which claims nothing.
    word = "gust" if (s or {}).get("is_gust") else "peak"
    return "%s %s%g mph %s" % (word, frm, round(p["mph"]), when)
