#!/usr/bin/env bash
# Install Overhead on Raspberry Pi OS Lite. Run as the normal user from the
# cloned repo:   ./deploy/install.sh      (it calls sudo where needed)
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="$(id -un)"
if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your normal user, not root (it uses sudo itself)." >&2
  exit 1
fi

echo "== system packages"
sudo apt-get update
sudo apt-get install -y git python3-venv python3-pip
# Prebuilt ARM packages; pip fills in anything apt doesn't have.
for pkg in python3-pygame python3-requests python3-qrcode python3-holidays python3-dateutil; do
  sudo apt-get install -y "$pkg" || echo "   ($pkg not available from apt; pip will install it)"
done

echo "== python environment"
python3 -m venv --system-site-packages "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

echo "== screen and touch permissions"
sudo usermod -aG video,render,input "$RUN_USER"

echo "== Wi-Fi and shutdown permissions (the radar runs without a login session)"
sudo tee /etc/polkit-1/rules.d/50-overhead.rules >/dev/null <<EOF
// Overhead: let the radar's user scan, join and forget Wi-Fi networks,
// and power the Pi off from MENU -> POWER -> SHUT DOWN.
polkit.addRule(function (action, subject) {
  if (subject.user !== "$RUN_USER") {
    return polkit.Result.NOT_HANDLED;
  }
  if (action.id.indexOf("org.freedesktop.NetworkManager.") === 0 ||
      action.id.indexOf("org.freedesktop.login1.power-off") === 0) {
    return polkit.Result.YES;
  }
});
EOF

echo "== no login prompt hidden behind the radar"
# The radar draws over tty1. A login prompt there would also receive any
# keyboard typing (e.g. a Wi-Fi password). SSH still works.
# Undo with: sudo systemctl unmask getty@tty1
sudo systemctl disable getty@tty1.service 2>/dev/null || true
sudo systemctl mask getty@tty1.service

echo "== systemd service"
sed -e "s|@APP_DIR@|$APP_DIR|g" -e "s|@USER@|$RUN_USER|g" "$APP_DIR/deploy/overhead.service" \
  | sudo tee /etc/systemd/system/overhead.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable overhead.service

echo "== quiet boot (straight to the radar: no boot text, cursor or logo)"
# console=tty3 moves boot messages off the screen you see; quiet, loglevel=3
# and systemd.show_status=false cut most of the rest. Read them over SSH
# with: journalctl -b. Undo: copy cmdline.txt.bak back over cmdline.txt.
CMDLINE=/boot/firmware/cmdline.txt
[ -f "$CMDLINE" ] || CMDLINE=/boot/cmdline.txt
if [ -f "$CMDLINE" ]; then
  OLD_LINE=$(head -n 1 "$CMDLINE")
  NEW_LINE=$(printf '%s' "$OLD_LINE" | sed 's/console=tty1/console=tty3/')
  for opt in consoleblank=0 vt.global_cursor_default=0 logo.nologo quiet loglevel=3 systemd.show_status=false; do
    case " $NEW_LINE " in
      *" $opt "*) ;;
      *) NEW_LINE="$NEW_LINE $opt" ;;
    esac
  done
  if [ "$NEW_LINE" != "$OLD_LINE" ]; then
    sudo cp "$CMDLINE" "$CMDLINE.bak"
    printf '%s\n' "$NEW_LINE" | sudo tee "$CMDLINE" >/dev/null
  fi
fi

echo "== screen"
# DSI touchscreens (the ribbon-cable kind) are found at boot by
# display_auto_detect, which Raspberry Pi OS turns on by default. Put it back
# if it was removed. A screen that still stays dark needs its own line from
# its instructions, often dtoverlay=vc4-kms-dsi-7inch.
CONFIG=/boot/firmware/config.txt
[ -f "$CONFIG" ] || CONFIG=/boot/config.txt
if [ -f "$CONFIG" ] && ! grep -q "^display_auto_detect=1" "$CONFIG"; then
  sudo cp "$CONFIG" "$CONFIG.bak"
  printf '\n[all]\ndisplay_auto_detect=1\n' | sudo tee -a "$CONFIG" >/dev/null
fi
# No rainbow square at power-on.
if [ -f "$CONFIG" ] && ! grep -q "^disable_splash=1" "$CONFIG"; then
  sudo cp "$CONFIG" "$CONFIG.bak"
  printf '\n[all]\ndisable_splash=1\n' | sudo tee -a "$CONFIG" >/dev/null
fi

echo "== SD card protection"
sudo bash "$APP_DIR/deploy/protect-sd.sh"

echo
echo "Done. Reboot to start the radar:   sudo reboot"
echo "Logs:   journalctl -u overhead -f"
