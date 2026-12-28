#!/usr/bin/env bash
# heavy-vm-setup.sh — makes a fresh Ubuntu machine ready for heavy's jobs. Sent and run by `heavy_vm.py up`, never by hand.
# Usage: heavy-vm-setup.sh BUCKET REGION IDLE_MIN TOOL@VERSION...
set -euo pipefail
store=$1 region=$2 idle=$3; shift 3
step() {  # NAME COMMAND...: quiet, but a failure names the step and shows the end of its output
  "${@:2}" > ~/heavy-bin/"$1.log" 2>&1 || { echo "$1 failed (exit $?): $(tail -n 8 ~/heavy-bin/"$1.log")"; exit 1; }
}
apt() { sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get -o DPkg::Lock::Timeout=120 -yq "$@"; }
packages() { apt update && apt install docker.io docker-buildx build-essential libatomic1 jq ripgrep unzip postgresql-client; }
mise() { curl -fsSL https://mise.run | sh; }

sudo systemctl stop unattended-upgrades apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || true
step packages packages & packages=$!
step aws-cli sudo snap install aws-cli --classic & aws=$!
step mise mise & mise=$!
wait $packages; wait $aws; wait $mise
step tools ~/.local/bin/mise use -g -y "$@"   # after the packages: node needs libatomic1 to start
sudo usermod -aG docker "$USER"
# first in the file: jobs run in a login shell without a terminal
# shellcheck disable=SC2016  # the login shell expands it
printf 'export PATH="$HOME/.local/share/mise/shims:$HOME/.local/bin:$PATH:/snap/bin"\n' | cat - ~/.profile > ~/.profile.new && mv ~/.profile.new ~/.profile
sudo systemd-run -q --unit heavy-watch --uid "$USER" -p Restart=always -p RestartSec=10 -E "PATH=/usr/bin:/bin:/snap/bin" -E "HOME=$HOME" \
  python3 ~/heavy-bin/heavy_vm.py _watch "$store" "$region" "$idle"
systemctl is-active -q heavy-watch
install -d -m 700 ~/.cache ~/.cache/heavy && touch ~/.cache/heavy/ready
