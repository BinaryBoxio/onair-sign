# Hardware

Nothing here is required. The sign is a web page; anything with a browser shows
it. This is just the build it was written on.

## The reference build

| part | what it does | notes |
|---|---|---|
| Raspberry Pi 4 or 5 | serves the page and drives the panel | a Pi Zero 2 W works for the server alone |
| 10.1" HDMI touchscreen | the sign on the door | touch is optional; a tap opens the picker |
| USB-C power, two supplies | one for the Pi, one for the panel | many panels will not run off the Pi |
| Tuya / Smart Life RGB bulb | the light outside the door | optional, see CUSTOMIZE.md |

## Cheaper versions that work just as well

- **An old tablet or phone** in a stand, browser pointed at the sign. No Pi needed
  for the display at all; run the server on any machine on the network.
- **A TV**, with a kiosk browser app pointed at the sign's URL. A TV with no
  touchscreen cannot tap the picker, so drive it from the phone remote.
- **A laptop you already have**, if the sign only needs to be up during the day.

## Mounting

The panel wants to be at eye height beside the door, angled slightly down. A
printed cradle that holds the panel and the Pi on the back of it, and clamps to a
pole or screws to the wall, is the usual answer. Whatever you make, hold the
FRAME rather than relying on gravity: a sign that falls off a door frame once
will not be remounted.

## Power and heat

An always-on panel at full brightness is the hot part, not the Pi. Give the panel
air behind it, and turn the brightness down if the room is dark anyway; the sign
is meant to be glanced at, not stared into.
