#!/usr/bin/env bash
# heavy-vm-setup.sh — makes a fresh Ubuntu machine ready for heavy's jobs. Sent and run by `heavy_vm.py up`, never by hand.
# Usage: heavy-vm-setup.sh BUCKET REGION IDLE_MIN TOOL@VERSION...
set -euo pipefail
store=$1 region=$2 idle=$3; shift 3
export DEBIAN_FRONTEND=noninteractive
sudo systemctl stop unattended-upgrades apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || true
sudo apt-get -o DPkg::Lock::Timeout=120 update -qq
sudo apt-get -o DPkg::Lock::Timeout=120 install -yqq docker.io docker-buildx build-essential jq ripgrep unzip postgresql-client >/dev/null & apt=$!
sudo snap install aws-cli --classic >/dev/null & snap=$!
curl -fsSL https://mise.run | MISE_QUIET=1 sh >/dev/null 2>&1
~/.local/bin/mise use -g -y -q "$@" & tools=$!
wait $apt; wait $snap; wait $tools
sudo usermod -aG docker "$USER"
# first in the file: jobs run in a login shell without a terminal
# shellcheck disable=SC2016  # the login shell expands it
printf 'export PATH="$HOME/.local/share/mise/shims:$HOME/.local/bin:$PATH:/snap/bin"\n' | cat - ~/.profile > ~/.profile.new && mv ~/.profile.new ~/.profile
sudo systemd-run -q --unit heavy-watch --uid "$USER" -p Restart=always -p RestartSec=10 -E "PATH=/usr/bin:/bin:/snap/bin" -E "HOME=$HOME" \
  python3 ~/heavy-bin/heavy_vm.py _watch "$store" "$region" "$idle"
systemctl is-active -q heavy-watch
install -d -m 700 ~/.cache ~/.cache/heavy && touch ~/.cache/heavy/ready
