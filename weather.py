#!/usr/bin/env python3
"""Weather for the On-Air sign: what it is doing outside, and what is coming.

Two sources, deliberately independent, because they answer different questions
and fail in different ways.

  NOW      the operator's own station on the wall at the lab (ESPHome, on the
           LAN). Its /events stream carries every sensor as JSON, so this needs
           no library and no cloud: one HTTP read, take the first full pass of
           states, close. This is the real air over his own deck, not an
           airport eight miles off.

  COMING   the National Weather Service hourly forecast and active alerts for
           that point. Free, no key, no account. The station cannot see the
           future and the forecast cannot see his deck, so neither substitutes
           for the other.

RULES THIS FILE HOLDS, AND WHY.

A reading that could not be taken is never shown as a reading. Each source
carries its own `ok` and `error`, and a station reading older than STALE_S is
reported stale rather than printed as if it were current: a sign showing
yesterday's temperature in today's font is worse than a sign showing nothing,
because nobody can tell.

The threshold for "weather is coming" is SET FROM A MEASUREMENT, not chosen.
Read 2026-12-22 at the lab, the next eight hours ran 6, 8, 9, 10, 11, 15, 18
and 18 percent: that is Oregon December background, a day nobody would call
rain coming. So the bar sits at 40 percent, which that quiet day does not
reach. An NWS watch or warning is always worth saying whatever the numbers do.

Nothing here raises. Every entry point returns a dict, and a failure is a field
in it, because this runs in a background thread on a sign that must keep
showing the time even when the internet is out.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

# Your own weather station, if you have one: an ESPHome device publishing its
# sensors as a Server-Sent-Events stream on your LAN, no DNS and no cloud.
# There is no default, because a sign is a thing on someone else's wall and a
# baked-in address would be a guess about their network. Set it with
# --weather-station, or leave it off and run on the forecast alone.
STATION_URL = None

# Where the sign is, used only to ask the NWS which forecast grid covers it.
# No default, deliberately: a location is personal, it leaves the building in
# every forecast request, and nobody's house belongs in a public repository.
# Set it with --weather-lat and --weather-lon.
LAT, LON = None, None

# A seam, and it had to exist. With the host baked into the call, a gate trying
# to prove "the forecast failing must not read as nothing coming" silently
# reached the real NWS instead and passed on a quiet day, measuring nothing.
# That is the control-shares-the-instrument trap: the test looked green while
# the branch it claimed to exercise never ran.
API_BASE = "https://api.weather.gov"

# NWS asks automated clients to identify themselves. A product name and a
# project link, never the operator's name or address: this request leaves the
# house and his identity is not the NWS's business.
USER_AGENT = "OnAirSign/1.0 (door status sign; github.com/BinaryBoxio/onair-sign)"

# A station reading older than this is reported as stale, never as current.
STALE_S = 600

# Measured, not chosen: see the module docstring.
RAIN_SOON_PCT = 40
SOON_HOURS = 6

_COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def _compass(deg):
    if deg is None:
        return None
    return _COMPASS[int((float(deg) % 360) / 22.5 + 0.5) % 16]


def _c_to_f(c):
    return None if c is None else c * 9.0 / 5.0 + 32.0


def _kmh_to_mph(k):
    return None if k is None else k * 0.621371


# The sensors a reading is not complete without. Everything else is a bonus:
# a probe that is unplugged reads None forever and must never hold up a read.
_WANTED = ("sensor/Air temperature", "sensor/Air humidity", "sensor/Air pressure",
           "sensor/Wind speed", "sensor/Wind direction")


def read_station(url=STATION_URL, timeout=8, sweep_s=6.0):
    """One pass of the station's live sensors.

    STOPPING AT THE FIRST REPEATED ID WAS WRONG, and it failed the way bad
    instruments fail: rarely, under load, and reporting a confident negative.
    ESPHome dumps every current state when a client connects, and its event
    queue DROPS events it cannot send fast enough. With the sign, the peak
    recorder and a browser all on the little ESP32 at once, a dump can lose
    the air temperature on the way out. The old reader then met a repeat with
    no temperature in hand and declared the station offline, on a wall, while
    the station sat there working. Measured 2026-12-30: two reads in three.

    So this waits for the sensors it actually needs instead, and gives up only
    on a deadline. The normal case is unchanged in speed: the full dump lands
    in under half a second, and this returns as soon as it holds everything.
    A dump missing a value costs sweep_s and catches the next publish of it.
    """
    out = {"ok": False, "error": None, "temp_f": None, "wind_mph": None,
           "gust_mph": None, "wind_from": None, "humidity": None,
           "pressure_hpa": None, "dew_f": None, "rain_rate": None}
    if not url:
        out["error"] = "no station configured (--weather-station)"
        return out
    seen = {}
    deadline = time.monotonic() + sweep_s
    try:
        req = urllib.request.Request(url, headers={"Accept": "text/event-stream"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("data: "):
                    try:
                        d = json.loads(line[6:])
                    except ValueError:
                        d = None
                    if d is not None:
                        sid = d.get("id", "")
                        if sid.startswith("sensor/"):
                            # The LAST value wins: a sensor that publishes
                            # twice inside the window is twice as current.
                            seen[sid] = d.get("value")
                if all(k in seen for k in _WANTED):
                    break
                if time.monotonic() >= deadline:
                    break
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        out["error"] = f"station unreachable: {exc}"
        return out
    except Exception as exc:                      # a sign must not die for this
        out["error"] = f"station read failed: {exc}"
        return out

    if not seen:
        out["error"] = "station answered but reported no sensors"
        return out

    g = seen.get
    out["temp_f"] = _c_to_f(g("sensor/Air temperature"))
    out["dew_f"] = _c_to_f(g("sensor/Dew point"))
    out["wind_mph"] = _kmh_to_mph(g("sensor/Wind speed"))
    out["wind_from"] = _compass(g("sensor/Wind direction"))
    out["humidity"] = g("sensor/Air humidity")
    out["pressure_hpa"] = g("sensor/Air pressure")
    out["rain_rate"] = g("sensor/Rain rate")

    if out["temp_f"] is None:
        out["error"] = "station is up but has no air temperature"
        return out

    out["ok"] = True
    return out


def _get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


_grid_url = None


def read_forecast(lat=LAT, lon=LON, timeout=15):
    """What the NWS expects over the next few hours, and any live alert."""
    global _grid_url
    out = {"ok": False, "error": None, "coming": None, "detail": None,
           "alert": None, "now_text": None}
    if lat is None or lon is None:
        out["error"] = "no location configured (--weather-lat / --weather-lon)"
        return out
    try:
        if _grid_url is None:
            pt = _get_json(f"{API_BASE}/points/{lat},{lon}", timeout)
            _grid_url = pt["properties"]["forecastHourly"]
        periods = _get_json(_grid_url, timeout)["properties"]["periods"][:SOON_HOURS]
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        _grid_url = None
        out["error"] = f"forecast unreachable: {exc}"
        return out
    except Exception as exc:
        _grid_url = None
        out["error"] = f"forecast read failed: {exc}"
        return out

    if not periods:
        out["error"] = "forecast answered with no periods"
        return out

    out["now_text"] = periods[0].get("shortForecast")

    worst_pct, worst_at, worst_what = 0, None, None
    for p in periods:
        pct = (p.get("probabilityOfPrecipitation") or {}).get("value") or 0
        if pct > worst_pct:
            worst_pct, worst_what = pct, p.get("shortForecast") or "precipitation"
            worst_at = (p.get("startTime") or "")[11:16]

    if worst_pct >= RAIN_SOON_PCT:
        word = "snow" if "snow" in (worst_what or "").lower() else "rain"
        out["coming"] = f"{word} {worst_pct}% by {worst_at}"
        out["detail"] = worst_what

    try:
        alerts = _get_json(
            f"{API_BASE}/alerts/active?point={lat},{lon}", timeout)
        feats = alerts.get("features") or []
        if feats:
            out["alert"] = (feats[0]["properties"].get("event") or "").strip() or None
    except Exception as exc:
        # An alert lookup that failed is not an absence of alerts, and must not
        # read as one.
        out["error"] = f"alerts not read: {exc}"

    out["ok"] = True
    return out


# A source nobody asked for is not a source that failed. These two errors mean
# "unconfigured", and the sign stays silent about them instead of reporting an
# outage at a station that was never meant to exist.
_UNSET = ("no station configured", "no location configured")


def _unconfigured(half):
    err = half.get("error") or ""
    return any(err.startswith(u) for u in _UNSET)


def summarize(station, forecast):
    """One short line for the sign, or None when nothing can be said honestly.

    Silence has two different causes and they must not be confused. A source
    that is switched off says nothing at all, because the sign would otherwise
    accuse a station that does not exist of being down. A source that IS
    configured and cannot be read says so out loud, because a missing number
    that looks like a design choice is how a dead sensor goes unnoticed.
    """
    bits = []
    live = bool(station.get("ok")) and not station.get("stale")
    if _unconfigured(station) and _unconfigured(forecast):
        return None
    if _unconfigured(station):
        pass
    elif live:
        t = station.get("temp_f")
        if t is not None:
            bits.append(f"{round(t)}\u00b0F")
        w, d = station.get("wind_mph"), station.get("wind_from")
        if w is not None:
            bits.append("calm" if w < 1
                        else f"{d + ' ' if d else ''}{round(w)} mph")
    elif station.get("stale"):
        bits.append("station quiet")
    else:
        bits.append("station offline")

    if forecast.get("alert"):
        bits.append(forecast["alert"].upper())
    elif forecast.get("coming"):
        bits.append(forecast["coming"])
    elif forecast.get("ok") and forecast.get("now_text") and not live:
        # The NWS short forecast describes the hour you are already standing
        # in, which a station on the wall measures better and more locally.
        # Printed beside a live reading it made the longest part of the line
        # the most redundant part of it, so it only speaks when nothing else
        # can say what it is doing outside right now.
        bits.append(forecast["now_text"].lower())
    elif _unconfigured(forecast):
        pass
    elif not forecast.get("ok"):
        bits.append("forecast offline")

    return " \u00b7 ".join(bits) if bits else None


def watch_station(url, on_sample, should_stop=None, timeout=60,
                  backoff=(2, 5, 15, 30, 60)):
    """Hold the station's stream open and hand over every value it publishes.

    WHY THIS EXISTS BESIDE read_station. read_station opens a connection, takes
    one sweep of current values and closes, which is the right shape for "what
    is it doing out there" on a one-minute clock. It is the wrong shape for a
    peak: the station publishes wind every ten seconds, so a reader that looks
    once a minute sees one value in six, and the highest of a thin sample is
    quietly below the real highest. The error does not announce itself, which
    is why the peak is fed from here instead.

    Never raises and never returns on its own. A dropped connection is normal
    on a battery-backed ESP32 that reboots to flash firmware, so this
    reconnects with a widening gap and reports the break through on_sample's
    owner rather than ending the thread. Runs until should_stop() is true.
    """
    tries = 0
    while not (should_stop and should_stop()):
        try:
            req = urllib.request.Request(url, headers={"Accept": "text/event-stream"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                tries = 0
                for raw in resp:
                    if should_stop and should_stop():
                        return
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data: "):
                        continue
                    try:
                        d = json.loads(line[6:])
                    except ValueError:
                        continue
                    sid = d.get("id", "")
                    if sid.startswith("sensor/"):
                        on_sample(sid, d.get("value"), None)
        except Exception as exc:
            # The caller is told, because a watcher that reconnects in silence
            # looks exactly like a calm day.
            try:
                on_sample(None, None, f"station stream dropped: {exc}")
            except Exception:
                pass
        if should_stop and should_stop():
            return
        time.sleep(backoff[min(tries, len(backoff) - 1)])
        tries += 1
