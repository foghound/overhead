# overhead

A desk display that shows the planes flying near your house, plus the weather radar, styled like an 80s-90s cockpit display (or a Star Trek LCARS PADD). Runs on a Raspberry Pi, most settings are cahnged from another device over wifi, and self-updates. 

![The radar in its cockpit style, showing the sample traffic from --demo](sample-images/cockpit-flight.png)

More screens, in all three styles, are in [sample-images](sample-images/).

## Table of Contents

- [Install on the Pi](#install-on-the-pi)
  - [The setup I used](#the-setup-i-used)
    - [The case](#the-case)
  - [Installation steps](#installation-steps)
- [Run it on a PC (development)](#run-it-on-a-pc-development)
- [Screens](#screens)
  - [Styles](#styles)
  - [Welcome setup](#welcome-setup)
  - [The greeting](#the-greeting)
- [LCARS](#lcars)
  - [LCARS font](#lcars-font)
  - [Stardate](#stardate)
- [Technical Notes](#technical-notes)
- [Updating](#updating)
- [API keys](#api-keys)
- [Data sources](#data-sources)

## Install on the Pi
### The setup I used

The setup this is built for is a Raspberry Pi 3 A+ with a Hosyond 5 inch, 800 x 480 IPS DSI touchscreen (capacitive, so pinch works). Heatsink was added to the Pi to avoid overheating. The screen connects w/ a ribbon cable that comes in the box, but you can probz work w/ hdmi and usb. it didn't work for me, the USB was too finicky on the first monitor I tried, but ymmv

Everything is drawn at 1024 x 600 and shrunk to fit smaller screens, so a 1024 x 600 HDMI touchscreen works too (that's what I started with but the original screen was a lemon).

#### The case

Case is 3D printed + done! It's a wedge that leans the screen back 20°, w/ the Pi tucked behind the screen & honeycomb vents on the sides. Back says AIRPLANE MODE: ON, b/c of course it does. 4 M2.5 x 10 screws go through the bezel into hex standoffs glued in the shell.

Print files (STLs, 3MF, OpenSCAD source) + assembly notes are in [overhead-demo/print](https://github.com/foghound/overhead-demo/tree/main/print). Bambu profiles coming eventually (probz).

I'm new at futzing with hardware. If you read this and think the setup sucks, let me know. Happy to list other configs and improve my own. :-)

#### Modifications I'd like to make down the road:

* installing a battery for wireless/portability functionality
* a speaker + sound effects (would be super sick with the LCARS theme)
* adding an ADS-B receiver for free data

### Installation steps
1. Flash Raspberry Pi OS Lite (32-bit) w/ Raspberry Pi Imager. In its settings, set the hostname (`overhead`), user, Wi-Fi and timezone, and turn on SSH.
2. Put the heatsink on. W/ the Pi unplugged, connect the screen's ribbon cable to the Pi's DSI port (the slot labeled DISPLAY). If the screen came w/ power jumper wires, put em in the pi's 5V and GND pins. If you're using HDMI, plug in HDMI + USB for touch.
3. Clone the latest release and install:

   ```sh
   sudo apt install -y git
   git clone https://github.com/foghound/overhead.git ~/overhead
   cd ~/overhead && git checkout "$(git tag -l 'v*' --sort=-v:refname | head -1)"
   ./deploy/install.sh
   sudo reboot
   ```

   DSI screen still dark after the reboot? Add `dtoverlay=vc4-kms-dsi-7inch` to the end of `/boot/firmware/config.txt` (or whatever line your screen's instructions give) and reboot again.

   HDMI screen cut off on one side? The Pi picked the wrong screen mode. Add `video=HDMI-A-1:1024x600@60` (w/ your screen's size) to the end of the line in `/boot/firmware/cmdline.txt`, keeping it all on one line, and reboot.

   Private fork? Clone over SSH (`git@github.com:<owner>/overhead.git`) w/ a read-only deploy key: run `ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519` on the Pi, then add `~/.ssh/id_ed25519.pub` under the repo's Settings → Deploy keys.

4. It starts on boot. Tap MENU → PHONE SETUP and scan the QR code w/ your phone. On a computer, go to the address shown there and type the access code instead (it works once, for 10 min). Set your address, a name for the greeting and (optionally) a birthday. Press EXEC. That stuff stays in `settings.json` on the Pi and never goes in git.

Logs: `journalctl -u overhead -f`. Restart: `sudo systemctl restart overhead`.

install.sh also lets the app manage Wi-Fi and power off the Pi, hides the login prompt and the boot text on the screen (so it goes straight to the radar; see boot messages over SSH w/ `journalctl -b`), and runs `deploy/protect-sd.sh` to go easy on the SD card (logs and `/tmp` live in RAM, so logs reset every reboot). Use a decent A1 card.

## Run it on a PC (development)

Python 3.11+.

```sh
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # Linux/macOS: .venv/bin/pip
python -m radar --demo --windowed                  # sample traffic + weather, no network
python -m radar --windowed                         # live data (set the address first)
python -m radar --demo --windowed --size 800x480   # preview a smaller screen
python -m radar --demo --screenshot out.png --state aircraft   # flight|aircraft|weather|conditions|menu|boot|wifi|wifi_entry|setup|setup_address|setup_look|guide1-4|startover|setup_mode|reset
python -m radar --demo --windowed --setup          # start in the welcome setup, like a first start
python -m radar --demo --windowed --no-wifi        # start offline, to try the Wi-Fi steps (add --setup for the welcome)
```

The phone page is on port 8080 (the MENU QR code has the address + key; a computer gets a box for the code shown under it). Esc quits, F12 saves a screenshot. In `--demo`, W fakes a Wi-Fi drop, and the fake networks' password is `radar1234`. Settings live in `settings.json` (git ignores it; set `OVERHEAD_DATA_DIR` to move it). Check new screens on the real panel, b/c a monitor shows them way bigger.

Tests: `pip install pytest`, then `python -m pytest`.

## Screens

| Button | What it does |
| --- | --- |
| TFC | Planes, TCAS style. Hollow diamond = traffic, filled = nearby, amber circle = close, red square = emergency squawk. Tap a plane for its details. Small circles are airports (turn them off on the phone page). Tap one for its name, longest runway, and the planes on the radar flying to it (INBOUND) or from it (OUTBOUND) |
| WX | Weather radar in airborne colors (green, yellow, red, magenta). Tap it for current conditions + the next 24 h |
| RNG ▲ ▼ | Range, 5 to 120 NM. Pinch works too, or Ctrl + scroll on a PC |
| LOCK | Stays on this screen at this zoom. Tap again to unlock |
| VIEW | ARC (what's ahead) or ROSE (all 360°), for planes and weather. Tap to switch |
| MENU | View, style, palette, start over, phone setup, Wi-Fi, updates, power, about |

### Styles

MENU → STYLE switches between three (see them all in [sample-images](sample-images/)):

- Cockpit: the 1988 nav display.
- Console: a panel of old monitors w/ a phosphor sweep. Tap the lit FLIGHT or WEATHER key to hide the side column. Uses more CPU than the others b/c of the sweep.
- LCARS: the Star Trek look (more below).

VIEW works in all three, on the plane radar and the weather radar: ARC shows what's ahead (the way the arc faces), ROSE shows all 360°. Tap the VIEW key on either radar to switch both (Cockpit: above TFC; Console: above LOCK; LCARS: bottom right of the radar). Pick which way the arc faces on the phone page.

Palettes: Default Neon, Mono Green, Desert Duo, Enterprise and Icing. Planes are colored by type, and red is saved for emergency squawks.

### Welcome setup

On first start (or after a reset) the radar asks for Wi-Fi first if it isn't online (SKIP goes on without it), then walks through four steps: type a name for the greeting, type the home address (FIND looks it up, or SKIP and set it on the phone later), pick a look (style + palette, w/ a little preview), then a 4-page HOW TO USE OVERHEAD guide. NEXT saves each step; START RADAR finishes it and greets you by name.

MENU → START OVER has two options:

- **Setup mode:** keeps every setting, but the radar boots into the setup screens until you finish them. RESTART NOW jumps in, TURN OFF cancels it.
- **Reset all settings:** back to defaults and straight into setup. Wi-Fi, the phone pairing and API keys stay.

Giving one as a gift? Set it up at home first (Wi-Fi, address), then turn on setup mode (MENU → START OVER, or tick PROFILE → SETUP ON NEXT START on the phone page, or put `"setup_pending": true` in `settings.json`). The next time it's plugged in, it says WELCOME ABOARD and goes straight into the setup. Finishing turns the setting off. To try it on a PC: `python -m radar --demo --windowed --setup`.

### The greeting

Top left: good morning/afternoon/evening w/ the name from the phone page (or a line to match the hour, like `THE EARLY BIRD GETS THE RUNWAY`) once in each part of the day, w/ general hellos and a few fun ones in between, happy birthday on the birthday (if set), and holidays from a bunch of traditions (turn any off under HOLIDAYS on the phone page). Holidays, Election Day and the equality days get every other hour, and the usual mix gets the rest. Islamic dates are estimates, so they can be a day off. The home address sets the country (for public holidays and Mother's and Father's Day) and the state for the Election Day reminder: every US home gets it in even years, and in odd years only states w/ a statewide vote that day (VA, NJ and PA every odd year, KY and MS in their governor years; see `ODD_YEAR_STATES` in `radar/greeting.py`). Keep an eye out for a few surprises.

When a plane passes within 5 NM, the greeting may be about it for 30 seconds (`UAL622 SAYS HELLO!`, `INBOUND: DEN → BOS`). A plane taking off from an airport on the radar can do it too (`DUPAGE TRAFFIC SAYS HELLO!`). Then there's a 10 minute break, so a busy sky doesn't take over, and the same plane or airport isn't greeted twice in an hour. It happens on birthdays and holidays too, but not over an Election Day or equality message, for the hour after an update, or during an emergency. The distance and times are at the top of `radar/flyover.py`.

Those only show on the flight screen. The weather screen has its own, for sun, clouds, rain, snow, storms and heat (`DON'T FORGET AN UMBRELLA!`), with the same 30 seconds and 10 minute break. What counts as hot or likely rain is at the top of `radar/skywords.py`.

## LCARS

Based on [louh/lcars](https://github.com/louh/lcars) and the LCARSMANIA design guide. The sidebar blocks are the buttons, and planes show up as ( ● ). It has its own 7 palettes from the Okudagrams color list, and emergencies are the red-alert red, F5173C, in all of them. Tap the lit FLIGHT or WEATHER block to hide the side column.

### LCARS font

The panels use Antonio, a free font b/c I'm too broke to get Helvetica Ultra Compressed (the real LCARS font). If you own it (oooh look at you, fancy pants), drop the file in a `fonts/` folder next to `settings.json`, name it `HelveticaLTStd-UltraComp.otf`, `lcars.otf` or `lcars.ttf`, and restart.

### Stardate

LCARS shows a stardate under the date, like `SD 41766.9` on Christmas 2026. The first two digits are the year: TNG season 1 (2364) is 41xxx, and the radar treats 2026 as 2364, so each real year adds 1000. The last three count through the year, starting at the March equinox so it follows the sun. The math is in `radar/stardate.py`.

It stays under Picard's 78xxx until 2063. If this repo is still used in 2063, i'll be impressed. Feel free to update the calculation then if I don't.

## Technical Notes

- Plug it in to turn it on. MENU → POWER has SLEEP and SHUT DOWN (tap the one you want).
- The Pi has no clock battery, so after a power cut the time shows `--:--` until it gets the time from the internet.
- Radar and weather swap every 5 min so the screen doesn't burn in. Change it under POWER on the phone page, or LOCK to stop it.
- On start it waits up to 14 s for Wi-Fi, then loads the data. No Wi-Fi by then opens the Wi-Fi page, and connecting goes back to the start screen to load. If the Wi-Fi drops later for 45 s, the Wi-Fi page opens. NetworkManager saves the passwords, not the app.
- MENU → ABOUT has a QR code to my GitHub (change `AUTHOR_URL` in `radar/config.py` if you fork this).

## Updating

On the radar: MENU → CHECK UPDATE → INSTALL (or use the phone page). If a new version crashes 3 times in a row, it goes back to the last one.

Some updates also change the Pi's own settings (like hiding the boot text), which the radar can't do by itself. For those, SSH into the Pi, go to the overhead folder, then:

```sh
./deploy/install.sh
sudo reboot
```

## API keys

Get your own keys, don't use mine. Planes come from two places, adsb.lol and OpenSky, and the radar uses both at once: whichever has the newest position for a plane wins. Both work w/o a key, but you'll want the free ones:

| | No key | Free key |
| --- | --- | --- |
| [adsb.lol](https://api.adsb.lol/docs) | 500 requests a day | 1,000 a day (more if you feed them data) |
| [OpenSky](https://opensky-network.org) | 400 a day | 4,000 a day w/ a free account |

W/ both free keys the planes update about every 12 s. W/o keys it's more like every couple minutes. The radar spaces its requests out so they last all day (it only uses about 85% of each daily limit, so restarts and range changes can't push it over), stops asking while the screen sleeps at night, and keeps the planes gliding along their heading between updates. If a site does say its limit is used up, the radar stops asking it until the limit resets and shows DAILY LIMIT · BACK at the time it will.

If both are out of requests or not answering, the radar falls back to [adsb.fi](https://adsb.fi)'s open data (no key, personal non-commercial use only, credit to adsb.fi) once every 30 s and shows BACKUP FEED: ADSB.FI until they're back.

To set them up, open the phone page → DATA:

- adsb.lol: paste your key.
- OpenSky: make an account, create an API client on your account page, and paste its client ID and secret.

Then hit EXEC. Keys live in `settings.json` on the Pi, which git ignores. The phone page only shows the last 4 characters, and each key only goes to its own site. Never put a key in the code or commit it.

Heads up: the no-key limits are per IP, so running the radar on your PC at home uses up the Pi's share too. Same w/ a key: a PC and a Pi using the same adsb.lol key share its 1,000 a day.

## Data sources

| Data | Source |
| --- | --- |
| Aircraft | [adsb.lol](https://api.adsb.lol/docs) + [OpenSky Network](https://opensky-network.org), merged (free keys recommended, see [API keys](#api-keys)); [adsb.fi](https://adsb.fi) open data as the backup |
| Routes | [adsbdb.com](https://www.adsbdb.com), a best guess, hence "ROUTE MAY VARY" |
| Weather radar | Iowa Environmental Mesonet NEXRAD composite |
| Conditions | [Open-Meteo](https://open-meteo.com) |
| Address → lat/lon | OpenStreetMap Nominatim |
| Airports | [OurAirports](https://ourairports.com/data/) (public domain), downloaded once and saved on the Pi |

Fonts: [Obel Mono](https://typographic.systems/obel-mono) and [Antonio](https://github.com/googlefonts/antonioFont), both under the SIL Open Font License 1.1 (license files in `radar/assets/fonts/`).

Aircraft icons (the aircraft panel): shapes from [tar1090](https://github.com/wiedehopf/tar1090) (GPL-2.0-or-later) and the UFO from [Tabler Icons](https://github.com/tabler/tabler-icons) (MIT). They keep those licenses, not this repo's MIT: see `radar/assets/icons/LICENSES.txt`.
