# ON AIR sign

A status sign for a door. One small computer serves a web page; every screen you
point at it shows the same thing at the same time, and a smart bulb outside the
door can be made to match the color.

It exists because "is Dad in a meeting or just messing around in the shop?" is a
question a family asks all day, and a sign answers it without anyone knocking.
The statuses are meant to be funny. That is the point: a sign nobody reads is a
sign nobody obeys.

![the sign](docs/sign.png)

## What it does

- **A settings page in the browser.** Open `/settings` on any phone or laptop
  on your network and set the weather location, your own weather station, how
  long each message holds, and your own messages. It saves to `config.json` and
  the sign picks it up at once, with no restart and no ssh. Start it with
  `--no-settings` if you would rather it stayed read-only.
- **Write your own messages, as many as you like.** Each one on that page is a
  little sign you type straight into: the big words, the line underneath, and a
  colour from the picker or a row of presets, glowing the way the wall will.
  *Show on the sign* puts that one up right there and then.
- **Two ways to drive it, and you can mix them freely.** Set the status yourself
  when it matters, or leave it alone and let it pick a new one every day. You do
  not have to choose once: setting one by hand is always a tap away, and the
  sign goes back to running itself the next morning.
- **Set it yourself.** Tap the sign, or use the phone remote at `/control`, and
  your pick holds **until midnight**. So a status you put up on Tuesday is not
  still up on Friday, which is how a sign stops being believed.
- **Or let it pick.** Each day it chooses on its own, from the holiday set when
  a holiday is running and the everyday set otherwise. Stable all day, different
  tomorrow, and it will not repeat until it has used the whole set.
- **Your own words.** Every status is a line in a plain text file you edit, so
  "FEEDING THE GOATS" is one line away. Nothing is baked into the code.
- **One status, every screen.** The server owns the clock, so a wall panel, a TV,
  and a phone all show the same message. Nothing drifts.
- **Holidays arrive and leave on their own.** `holidays/` has one file per
  holiday, and nothing in a file shows outside that holiday's dates. Write them
  once; they come back next year without being touched.
- **An optional weather line** along the foot of the sign: what it is doing
  outside, from your own weather station if you have one, and what is coming,
  from the US National Weather Service. Both off until you turn them on.
- **Peak wind, if you have a station.** The sign keeps the hardest it has blown
  in the last day in the corner of the bottom row, with the time it happened,
  and `/wind` has the whole picture: now, today's peak, the all-time record and
  a board of the ten strongest winds it has seen. It survives a reboot. Whether
  it may call these gusts depends on how often your station publishes, so it
  times that itself and says which it has: at three seconds a reading is the
  gust window a weather service uses, and at ten it is an average that reads
  lower for the same air. Reflash your station and the wording follows within
  a minute, because a number in a comment cannot notice.
- **Optional smart bulb.** A Tuya / Smart Life color bulb outside the door can
  hold the color of whatever the sign is showing. Every color change is read back
  from the bulb, and a bulb that cannot be read reports as not OK rather than as
  holding a color it never took.
- **Screens update themselves.** Change the page and every screen picks it up
  within seconds. You do not walk around the house reloading browsers.
- **No cloud, no account, no sign-up.** It is Python and the standard library.
  Everything but the forecast keeps working when the internet does not.

## Hardware

Anything that runs Python 3.9+ and anything with a browser. The reference build:

| part | note |
|---|---|
| Raspberry Pi (any model with wifi) | serves the page, drives the panel |
| a small HDMI touchscreen | 10.1" is a good door size |
| a color smart bulb | optional, Tuya / Smart Life / most "works with Alexa" RGB bulbs |

A spare tablet, an old phone, or a TV browser works just as well as a panel. See
[docs/HARDWARE.md](docs/HARDWARE.md).

## Try it right now

```bash
git clone https://github.com/BinaryBoxio/onair-sign.git onair
cd onair
python3 onair_server.py          # port 8080
```

| | |
|---|---|
| the sign | `http://localhost:8080/` |
| the phone remote | `http://localhost:8080/control` |

Nothing is installed and nothing is changed. Ctrl-C stops it.

To put it on a door for real, including the kiosk browser, the service, the
weather and the bulb: **[INSTALL.md](INSTALL.md)**, which starts at a blank SD
card.

## Customize it

Everything the sign can say lives in `packs/*.json` and `holidays/*.json`.
Nothing is in the code. Edit one, delete one, or add your own:

```json
[
  { "title": "IN A MEETING", "sub": "do not knock", "rgb": "239 68 68" }
]
```

`title` is the big line, `sub` the small one, `rgb` the color as three numbers.
A file named `local-*.json` is yours and git ignores it, so your family's
in-jokes never end up in a commit even if you fork this. Full detail, including
holiday windows and the bulb's `bulb_rgb` trick for colors a lamp cannot emit:
[CUSTOMIZE.md](CUSTOMIZE.md).

## A note on what is checked

The sign reports what it could not do rather than going quiet. That is most of
the design.

- A pack that will not parse is named in the log and in `/state` and skipped,
  instead of taking the sign down. If no pack loads at all, the sign says so and
  runs on a built-in pair rather than showing a blank wall.
- The bulb reports `ok: false` with the error instead of the color it was last
  sent.
- A weather reading older than ten minutes is reported as stale, never as
  current. A configured station that cannot be reached says so. Weather you
  never configured says nothing at all, because a source nobody asked for is not
  a source that failed.
- If the time zone database is missing, the sign says which clock it is actually
  using, because a sign that rolls over at the wrong midnight is a sign that lies
  for a day.
- `/state` lists `clients`: every screen that has fetched the sign, by address,
  with how many seconds ago. That is how you tell whether a screen is really
  working, and it is the only honest way: a kiosk browser stuck on its own error
  page still looks like a running kiosk browser to everything else.

## Checking the layout

The bottom band of the sign carries four things: the forecast, the peak wind,
the mode and the clock. They sit on two columns, and the whole point is that
they stay there. `tools/test_band.py` renders the real page headless at both a
4:3 panel and a 16:9 TV, reads the live boxes, and asserts there are only ever
two x positions:

    python tools/test_band.py

It needs Chrome or Chromium, and refuses rather than passing if it cannot find
one. It carries three controls that re-break the layout in the ways it has
actually broken before; `--break=clock`, `--break=flex` and `--break=wrap` each
run a deliberately broken page the gate has to reject.

## Checking the messages

The sign shows one message a day and promises two things: it never repeats two
days running, and a holiday's window is long enough to show most of what you
wrote for it. `tools/test_seasons.py` measures both by walking five years of
real dates and counting what each season actually showed:

    python tools/test_seasons.py

No browser and no network. It carries five controls, each a mistake this
library really made: `--control one-message`, `empty-season`, `unknown-season`,
`short-window` and `overlap`. Each runs a deliberately broken library the gate
has to reject.

## License

MIT. See [LICENSE](LICENSE).
