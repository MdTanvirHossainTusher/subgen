#!/usr/bin/env bash
# One-time preparation of a fresh Ubuntu 22.04/24.04 server (AWS, GCP, Azure, DigitalOcean, Hostinger, Oracle…):
# firewall (SSH, HTTP, HTTPS only), Docker, 4 GB swap, automatic security updates, daily backups.
#
#   sudo ./deploy/scripts/server-setup.sh            # Oracle Cloud is detected automatically
#   sudo ./deploy/scripts/server-setup.sh --oracle   # force the Oracle Cloud firewall setup
#
# Oracle Cloud's Ubuntu images ship their own iptables rules (everything but SSH is rejected) and Oracle
# warns against ufw there, so on Oracle the script opens 80/443 in those rules instead of enabling ufw.
set -euo pipefail

[[ "$(id -u)" == 0 ]] || { echo "run with sudo" >&2; exit 1; }
repo_dir="$(cd "$(dirname "$0")/../.." && pwd)"

oracle=false
for arg in "$@"; do
  case "$arg" in
    --oracle) oracle=true ;;
    *) echo "unknown option: $arg (only --oracle is supported)" >&2; exit 1 ;;
  esac
done
# Oracle's instance metadata service only answers on OCI.
if ! $oracle && curl -fs -m 2 -o /dev/null -H 'Authorization: Bearer Oracle' http://169.254.169.254/opc/v2/instance/; then
  oracle=true
fi
$oracle && echo "→ Oracle Cloud detected"

echo "→ Packages"
apt-get update -qq
apt-get install -y -qq unattended-upgrades openssl git >/dev/null

# The firewall comes before Docker, so the saved Oracle rules never contain Docker's own chains.
if $oracle; then
  echo "→ Firewall (Oracle iptables rules: SSH, HTTP, HTTPS only)"
  rules=/etc/iptables/rules.v4
  open_port() { # proto port
    local rule=(-p "$1" -m state --state NEW -m "$1" --dport "$2" -j ACCEPT)
    iptables -C INPUT "${rule[@]}" 2>/dev/null || iptables -I INPUT 1 "${rule[@]}"
    # Persist above the image's catch-all REJECT, so it survives a reboot.
    if [[ -f "$rules" ]] && ! grep -qF -- "-A INPUT ${rule[*]}" "$rules"; then
      sed -i "0,/^-A INPUT -j REJECT/s//-A INPUT ${rule[*]}\n&/" "$rules"
    fi
  }
  open_port tcp 80
  open_port tcp 443
  open_port udp 443
  [[ -f "$rules" ]] || echo "  (no $rules: rules are live but not persisted; check the image's firewall)"
else
  echo "→ Firewall (ufw: SSH, HTTP, HTTPS only)"
  apt-get install -y -qq ufw >/dev/null
  ufw allow OpenSSH >/dev/null
  ufw allow 80/tcp >/dev/null
  ufw allow 443/tcp >/dev/null
  ufw allow 443/udp >/dev/null
  ufw --force enable >/dev/null
fi

echo "→ Docker"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
if [[ -n "${SUDO_USER:-}" ]]; then usermod -aG docker "$SUDO_USER"; fi

echo "→ Swap (protects against running out of memory during builds)"
if ! swapon --show | grep -q .; then
  fallocate -l 4G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "→ Automatic security updates"
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null

echo "→ Daily backup at 02:30"
cron_line="30 2 * * * $repo_dir/deploy/scripts/backup.sh >> /var/log/subgen-backup.log 2>&1"
( crontab -l 2>/dev/null | grep -v 'deploy/scripts/backup.sh' || true; echo "$cron_line" ) | crontab -

echo "✓ Server ready. Log out and back in (for the docker group), then:"
echo "    ./deploy/scripts/init-env.sh <your domain>"
echo "    ./deploy/scripts/deploy.sh"
$oracle && echo "  Oracle: also allow TCP 80, 443 and UDP 443 in the VCN security list (see docs/deploy-oci.md)."
exit 0
