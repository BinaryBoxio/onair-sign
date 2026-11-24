# Customizing the sign

Everything the sign can say is in `packs/`. Nothing is in the code.

## A message

```json
{ "title": "IN A MEETING", "sub": "do not knock", "rgb": "239 68 68" }
```

| field | required | what it does |
|---|---|---|
| `title` | yes | the big line |
| `rgb` | yes | the color, three numbers 0-255, space separated |
| `sub` | no | the small line under it |
| `season` | no | only show this one during a season (below) |
| `bulb` | no | `"white"` makes the door bulb go plain white instead of colored |
| `bulb_rgb` | no | a different color for the BULB than for the screen (below) |

## Packs

Every `*.json` in `packs/` is loaded in filename order and concatenated, which
is why the shipped ones are numbered. To make your own, drop a file in:

```
packs/50-my-house.json
```

A file named `local-*.json` anywhere in `packs/` is ignored by git, so put the
ones about your own family there and they will not be committed if you fork this.

To remove a whole category, delete its file. To rename or reorder, rename the
file. The server names any pack it could not read, both in its log and in
`/state`, and keeps running on the ones it could — so a typo costs you one pack,
not the sign.

Restart the server after editing:

```bash
sudo systemctl restart onair      # or just rerun the script
```

## Seasons

A message with a `season` only appears while that season is running, and while
ANY season is running the status of the day comes from the seasonal set instead
of the everyday one. Windows are at the top of `onair_server.py`:

```python
SEASONS = {
    "halloween":    ((10, 18), (10, 31)),
    "thanksgiving": ((11, 10), (11, 30)),
    "christmas":    ((12, 1), (12, 26)),
    "nightmare":    ((10, 18), (12, 26)),
}
```

`(month, day)` to `(month, day)`, inclusive, and a season may wrap the new year.
Add your own — a birthday week, a vacation, the first day of school — by adding a
window here and tagging messages with its name.

## The status of the day

The sign picks one message per local day. It shuffles the eligible set once per
season with a fixed seed and then steps one per day, so the pick is stable all
day, different tomorrow, and cannot repeat until the set is used up.

Pick one by hand (on the remote, or on the sign itself) and your pick holds until
**midnight local time**, then the day takes over again. The clock is Pacific by
default; change `PACIFIC` in `onair_server.py` to your own zone.

## The door bulb

Optional. It needs a Tuya / Smart Life color bulb and `pip install tinytuya`.

```bash
python3 onair_server.py --bulb-id <device id> --bulb-key <local key> --bulb-ip <ip>
```

Getting the id and local key means registering a free Tuya IoT developer account
and linking your Smart Life app to it; `tinytuya wizard` walks through it. Keep
the key out of git — pass it from a file only you can read, as the service unit
in `install/` does.

**A lamp cannot emit brown.** It can only emit dim orange, and the dim value that
looks closest on a bulb is too dark to read as text on a screen. That is what
`bulb_rgb` is for: the screen uses `rgb`, the bulb uses `bulb_rgb`.

```json
{ "title": "GRAVY INCIDENT", "sub": "we do not talk about it",
  "rgb": "150 75 25", "bulb_rgb": "120 55 10" }
```

Every color change is read back from the bulb and re-checked every 30 seconds. A
bulb that was switched off at the wall comes back white, and the watcher notices
and re-colors it. If it cannot be reached, `/state` reports `bulb.ok: false` with
the reason — it never reports the color it last tried to send as though it stuck.

## The API

| | |
|---|---|
| `GET /state` | what is showing, the whole library, pack health, bulb health, and `clients`: every screen that has fetched the sign, by address, with how many seconds ago |
| `POST /set` | `{"mode":"daily"}`, `{"mode":"cycle"}`, or `{"mode":"pinned","index":N}` |

That is the whole interface. Anything that can make an HTTP request can drive the
sign — a wall button, a home-automation rule, a script that pins ON AIR when your
microphone goes live.
