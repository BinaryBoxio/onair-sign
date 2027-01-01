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

Two folders, loaded in filename order and concatenated.

| folder | when its messages can appear |
|---|---|
| `packs/` | all year |
| `holidays/` | only during that holiday's dates |

The shipped packs are numbered so their order is obvious. To make your own, drop
a file in:

```
packs/50-my-house.json
```

A file named `local-*.json` in either folder is ignored by git, so put the ones
about your own family there and they will not be committed if you fork this.

To remove a whole category, delete its file. To rename or reorder, rename the
file. The server names any pack it could not read, both in its log and in
`/state`, and keeps running on the ones it could — so a typo costs you one pack,
not the sign.

Restart the server after editing:

```bash
sudo systemctl restart onair      # or just rerun the script
```

## Holidays

One file per holiday in `holidays/`, and every message in it carries a `season`
naming its window:

```
holidays/christmas.json      every message has  "season": "christmas"
holidays/new-year.json       "season": "yearend" before midnight,
                             "season": "newyear" after it
```

A message with a `season` only appears while that window is open, and while ANY
window is open the status of the day comes from the holiday set instead of the
everyday one. The windows are at the top of `onair_server.py`:

```python
SEASONS = {
    "halloween":    ((10, 18), (10, 31)),
    "thanksgiving": ((11, 1), (11, 30)),
    "christmas":    ((12, 1), (12, 25)),
    "nightmare":    ((10, 18), (12, 25)),
    "yearend":      ((12, 26), (12, 31)),
    "newyear":      ((1, 1), (1, 20)),
}
```

`(month, day)` to `(month, day)`, inclusive, and a window may wrap the new year.
Add your own, a birthday week or the first day of school, by adding a window
here and a file in `holidays/` whose messages name it.

Two things to get right when you do, both of which this project got wrong
first and now has a gate for:

- **Make the window longer than the pack.** The sign shows exactly one message
  a day, so the window is a hard cap on how many of a holiday's messages can
  ever appear. Thirty messages in an eight-day window shows eight of them and
  buries the rest, and the only symptom is jokes you wrote that never turn up.
- **Do not overlap two windows unless you mean to.** A day's pool is every
  live season put together, so a short window laid over a long one does not
  get those days to itself: five messages merged into a pool of thirty show up
  about one day in six. `nightmare` overlaps on purpose, because it is meant
  to be a rare surprise through Halloween and Christmas. New Year's Eve cannot
  afford that, so `yearend` stops the day `newyear` starts.

`python tools/test_seasons.py` measures both by walking five years of real
dates and counting what each season actually showed.

**You never have to clear a holiday out.** Christmas messages stop on the 26th by
themselves and come back on December 1st next year. Deleting the file is how you
opt out of a holiday for good; nothing else does anything.

Two things the sign checks, because both bite quietly:

- A window with no messages means the sign names a holiday it cannot display.
- A message whose `season` is not a real window can never be shown at all, and
  looks exactly like a message you simply have not seen yet.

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

## The settings page

`http://<the sign>:8080/settings` does most of this file from a browser: the
weather, the rotation, and your own messages. It writes `config.json` and
`packs/local-*.json`, which are the same two files described here, so the page
and a text editor are interchangeable and neither hides anything from the other.

Under **Your messages** each entry is drawn the way the sign draws it: black
ground, the big words in white, the colour in the glow and the little bar. Type
into it and that is the message. The square on the left opens your browser's
colour picker for any colour at all; the round swatches beside it are nine that
read well as big type across a room. *Add a message* gives you another, as many
as you want, and *Show on the sign* saves the pack and puts that one up until
midnight, so you can stand back and look at it before you keep it.

Everything below is what the page is writing, and what to do when you want
something the page does not cover: a holiday window of your own, the bulb, or a
message with a `bulb_rgb` trick.

## The weather line

Off unless you configure it, in two independent halves. Full setup is in
[INSTALL.md](INSTALL.md); the short version:

```bash
python3 onair_server.py \
  --weather-lat 44.0582 --weather-lon -121.3153 \
  --weather-station http://192.0.2.10/events
```

`--weather-lat` and `--weather-lon` fetch the forecast from the US National
Weather Service. Free, keyless, US only. Use a nearby crossroads rather than your
own doorstep: the coordinates leave the building in every request and nothing
needs them to be exact.

`--weather-station` reads your own ESPHome weather station's event stream over
your LAN. Nothing goes to a cloud service and the reading never leaves the house.

The line is kept short on purpose, because it sits a few inches under the
status's own second line and two long lines of the same small type read as one
block of fine print from across the room. A quiet day with a station reporting is
`43°F · SSW 7 mph` and nothing else; rain, snow or a warning gets added only when
there is something to say.

Either half can be used without the other, and the sign distinguishes carefully
between the two kinds of silence. A source you never configured says nothing. A
source you DID configure and cannot be read says `station offline` or
`forecast offline` out loud, because a missing number that looks like a design
choice is exactly how a dead sensor goes unnoticed for a week.

## The API

| | |
|---|---|
| `GET /state` | what is showing, the whole library, pack health, bulb health, and `clients`: every screen that has fetched the sign, by address, with how many seconds ago |
| `POST /set` | `{"mode":"daily"}`, `{"mode":"cycle"}`, or `{"mode":"pinned","index":N}` |

That is the whole interface. Anything that can make an HTTP request can drive the
sign — a wall button, a home-automation rule, a script that pins ON AIR when your
microphone goes live.
