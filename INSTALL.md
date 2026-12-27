# Installing the sign

From a blank Raspberry Pi to a sign on the door. Allow about an hour, most of
which is the Pi writing its own SD card.

If you only want to see it working first, skip to
[Try it in two minutes](#try-it-in-two-minutes) on whatever computer you are
reading this on. Nothing there is permanent.

---

## Try it in two minutes

You need Python 3.9 or newer and nothing else. No pip install, no account, no
internet after the clone.

```bash
git clone https://github.com/BinaryBoxio/onair-sign.git onair
cd onair
python3 onair_server.py
```

Then open `http://localhost:8080/` in a browser. That is the sign. Open
`http://localhost:8080/control` on your phone, on the same wifi, replacing
`localhost` with the computer's address, and you have the remote.

Press Ctrl-C to stop it. Nothing was installed and nothing was changed.

---

## What you need for the real thing

| part | why | notes |
|---|---|---|
| a Raspberry Pi | serves the page and drives the screen | any model with wifi; a Pi 4 is comfortable, a Pi Zero 2 W is enough if it only serves |
| a screen | the sign itself | a 10.1 inch HDMI panel is a good door size |
| two power supplies | one for the Pi, one for the screen | most panels will not run off the Pi's USB |
| an SD card | 16 GB is plenty | |

You do not have to use a Pi at all. Any always-on computer can serve the page,
and the sign itself can be an old tablet, a spare phone, or a TV with a browser.
See [docs/HARDWARE.md](docs/HARDWARE.md) for cheaper builds.

Optional, both covered later:

- A **color smart bulb** outside the door, which follows the sign's color.
- A **weather line** along the foot of the sign.
- A **settings page** at `/settings`.

---

## Step 1 — put an operating system on the Pi

Use the official Raspberry Pi Imager on your normal computer.

1. Choose your Pi model, then **Raspberry Pi OS (64-bit)** with a desktop. The
   desktop version matters: the sign is shown by a full-screen browser, and the
   Lite version has no graphical session to show it in.
2. Before writing, open the settings (the gear, or "Edit settings"):
   - set the **hostname** to something you will recognize, for example `onair`
   - set a **username and password**, and remember them
   - enter your **wifi** name and password
   - turn on **SSH**
3. Write the card, put it in the Pi, and power it on.

Give it two or three minutes on the first boot. Then from your computer:

```bash
ssh <your-username>@onair.local
```

If `onair.local` is not found, your network does not do that kind of name
lookup. Find the Pi's address in your router's device list and use that instead.

## Step 2 — get the code onto the Pi

```bash
sudo apt update
sudo apt install -y git chromium-browser
git clone https://github.com/BinaryBoxio/onair-sign.git ~/onair
cd ~/onair
```

On recent Raspberry Pi OS the browser package is just `chromium`. If
`chromium-browser` is not found, install `chromium` instead.

## Step 3 — check it runs before installing anything

```bash
python3 onair_server.py
```

It should print the number of messages it loaded and the address it is serving
on. Open that address from another machine's browser to confirm the sign
appears, then press Ctrl-C.

If it prints `NO MESSAGES LOADED`, something is wrong with the `packs/` folder.
It will tell you which file and why. The sign deliberately refuses to come up
pretending to be fine.

## Step 4 — install it as a service

```bash
bash install/install.sh
```

The installer lists every file it will write outside the project folder and asks
once before writing anything. It will:

- check your Python version and refuse if it is too old
- load every message pack and **refuse if any of them is broken**, because a
  service that starts with an empty library is harder to diagnose than a
  refusal here
- write a systemd service so the sign starts at boot
- optionally set up the full-screen browser on the Pi's own screen

When it finishes:

```bash
systemctl status onair
```

Reboot the Pi. It should come back by itself with the sign on screen.

## Step 5 — point other screens at it

Anything with a browser can be a second sign, and they all stay in step because
the server owns the clock. Open `http://onair.local:8080/` on:

- a tablet or old phone in a stand
- a TV, using any kiosk browser app
- another computer

A screen with a touchscreen can tap the sign to open the picker. A TV cannot, so
drive it from the phone remote at `/control`.

Screens update themselves when you change the page. You do not need to walk
around reloading them.

---

## The settings page

Open `http://<the sign>:8080/settings` from any phone or laptop on your network.

It sets the weather location, your own weather station, how long each message
holds while cycling, what the sign does when nothing is pinned, and your own
messages. Everything saves to `config.json` beside the script and reaches the
running sign immediately. You do not have to restart it and you do not have to
come back here.

A few things it does on purpose:

- **It refuses rather than half-saving.** A latitude out of range, a colour that
  is not three numbers, a holiday that is not one of the real windows: the whole
  request is turned down and the reason is printed next to the button. Nothing
  on disk changes until every field is good.
- **It only writes packs named `local-*`.** The packs that came with the sign are
  shown but not editable, because they are replaced the next time you update and
  your edit would vanish without warning.
- **It tells you where each setting came from**, so a setting that is not doing
  what you expect takes one look rather than a guess. A value you set on the page
  overrides the same value on the command line.
- **There is no login.** Anyone who can reach the sign can change it, which was
  already true of the phone remote. That is the right trade for a sign on your
  own wall; if it is not right for yours, start the server with `--no-settings`
  and the page becomes read-only.

Everything below still works exactly as it did. The flags are the defaults and
`config.json` overrides whatever it names, so an install that never opens the
page behaves identically.

## Optional: the weather line

The sign can put one line under the clock saying what it is doing outside and
whether anything is coming. Both halves are off unless you turn them on, and the
sign says nothing at all about weather you never configured.

**A forecast**, from the US National Weather Service. Free, no account, no key.
Find your latitude and longitude to four decimal places, then add to the command:

```
--weather-lat 44.0582 --weather-lon -121.3153
```

Use a nearby crossroads rather than your own doorstep. The coordinates leave the
building in every forecast request, and nothing about the sign needs them to be
exact.

This is the US forecast service only. Outside the US this half will not work, and
the sign will say `forecast offline` rather than pretend.

**Your own weather station**, if you have one. It must be an ESPHome device that
publishes its sensors as a Server-Sent-Events stream on your own network:

```
--weather-station http://192.0.2.10/events
```

The sign reads it directly over the LAN. No cloud service is involved and the
reading never leaves your house.

What it will and will not say:

- A reading older than ten minutes is reported as **station quiet**, never as the
  current temperature. A number nobody can date is worse than no number.
- A station that cannot be reached says **station offline**. It never leaves the
  last temperature sitting there looking current.
- Rain under 40 percent in the next six hours is not mentioned. That threshold
  came from measuring an ordinary wet-season afternoon, where every hour sat
  between 6 and 18 percent, so the line stays quiet on a normal rainy day and
  speaks up when something is actually coming.
- A National Weather Service watch or warning overrides the numbers and shows in
  amber, whatever the percentages say.
- With a station reporting, the forecast's description of the current hour is
  left off. Your own station measures that better, and printing both made the
  longest part of the line the most redundant part of it. Without a station it
  is the only thing that can say what it is doing outside, so it stays.

To change these settings on an installed service:

```bash
sudo systemctl edit onair
```

and add your own `ExecStart` with the flags you want, then:

```bash
sudo systemctl daemon-reload && sudo systemctl restart onair
```

## Optional: the door bulb

A Tuya or Smart Life color bulb outside the door can hold the color of whatever
the sign is showing, so the hallway tells you before you get there.

```bash
sudo apt install -y python3-venv
python3 -m venv ~/onair/venv
~/onair/venv/bin/pip install tinytuya
```

Getting the bulb's id and local key means registering a free Tuya IoT developer
account and linking your Smart Life app to it. `tinytuya wizard` walks through
it. The full detail is in [CUSTOMIZE.md](CUSTOMIZE.md).

Keep the key out of git. Pass it from a file only you can read, as the service
unit does. The installer never writes a key.

---

## When something is wrong

The sign is built to tell you rather than go quiet, so start by asking it:

```bash
curl -s http://localhost:8080/state | python3 -m json.tool
```

| what you see | what it means |
|---|---|
| `packs_bad` lists a file | that pack has a syntax error; the rest still loaded |
| the sign shows two messages only | no pack loaded at all; check the folder and the log |
| `bulb.ok` is `false` | the reason is right beside it; the sign never reports a color it could not confirm |
| `weather.line` says `station offline` | the station is configured and unreachable |
| no weather line at all | no weather is configured, which is not a fault |
| `tz` names a fallback | the time zone database is missing, so the day rolls over on a clock you did not choose |

The service log:

```bash
journalctl -u onair -n 50 --no-pager
```

**The screen is blank or shows a browser error.** The sign's own retry loop
cannot help here, because that loop lives in the page and the page never loaded.
Relaunch the browser on the Pi:

```bash
pkill -x chromium; bash install/run-kiosk.sh &
```

**Checking whether a screen is really working.** Ask the server, not the screen.
`/state` includes `clients`: every screen that has fetched the sign, by address,
with how many seconds ago. A screen that is showing the sign fetches every two
seconds. A screen that has not fetched in minutes is not showing anything,
whatever is apparently on it.

This matters more than it sounds. A kiosk browser sitting on its own error page
still looks like a running kiosk browser to anything that asks the operating
system. The fetch is the only honest measurement.
