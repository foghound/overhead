#!/usr/bin/env bash
# Cut routine SD card writes so the card lasts for years and a power cut
# mid-write is unlikely to hurt. install.sh runs this; it is safe to run again.
#
# Why not a read-only root (raspi-config's overlay file system)? The radar
# must write sometimes: settings from the phone page, saved Wi-Fi networks,
# and software updates. Those writes are rare and atomic (write a temp file,
# fsync, rename), so the risky part is the operating system's own chatter,
# which this script turns off:
#
#   logs        kept in RAM (journalctl still works; logs reset at reboot)
#   swap        swap file on the card off; compressed swap in RAM (zram)
#   /tmp        in RAM
#   atime       no write on every file read (noatime)
#   apt timers  no daily package-list downloads (updates come from the app)
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  exec sudo "$0" "$@"
fi

echo "== logs in RAM"
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/overhead.conf <<'EOF'
# Overhead: keep the journal in RAM to spare the SD card.
[Journal]
Storage=volatile
RuntimeMaxUse=16M
EOF
systemctl restart systemd-journald
rm -rf /var/log/journal   # old on-card logs
if systemctl is-enabled rsyslog >/dev/null 2>&1; then
  systemctl disable --now rsyslog   # duplicates the journal into /var/log
fi

echo "== swap"
if command -v dphys-swapfile >/dev/null 2>&1; then
  dphys-swapfile swapoff || true
  dphys-swapfile uninstall || true
  systemctl disable --now dphys-swapfile || true
  # 512 MB is tight while pip installs; zram gives swap without the card.
  if apt-get install -y zram-tools; then
    printf 'ALGO=zstd\nPERCENT=50\n' > /etc/default/zramswap
    systemctl enable zramswap
    systemctl restart zramswap || true
  fi
else
  echo "   no dphys-swapfile (newer OS images already use zram); leaving swap as is"
fi

echo "== /tmp in RAM"
if [ "$(findmnt -n -o FSTYPE /tmp || true)" = "tmpfs" ]; then
  echo "   already tmpfs"
elif [ -f /usr/share/systemd/tmp.mount ]; then
  cp /usr/share/systemd/tmp.mount /etc/systemd/system/tmp.mount
  systemctl enable tmp.mount   # takes effect at the next boot
fi

echo "== noatime on the root file system"
if awk '$2 == "/" && $4 !~ /noatime/ { found = 1 } END { exit !found }' /etc/fstab; then
  cp /etc/fstab /etc/fstab.bak
  awk 'BEGIN { OFS = "\t" } $2 == "/" && $4 !~ /noatime/ { $4 = $4 ",noatime" } { print }' \
    /etc/fstab.bak > /etc/fstab
else
  echo "   already set"
fi

echo "== no daily apt or man-db jobs"
for t in apt-daily.timer apt-daily-upgrade.timer man-db.timer; do
  systemctl disable --now "$t" 2>/dev/null || true
done

echo "SD card protection on (some changes apply after a reboot)."
