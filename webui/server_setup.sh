#!/usr/bin/env bash
# One-time setup of the web UI on a free cloud VM (Ubuntu 22.04 or 24.04, ARM or x86).
# Installs Docker, uv and cloudflared, builds every task image once, then starts two services
# that come back by themselves after a reboot: the web UI and a Cloudflare tunnel.
#   curl -fsSL https://raw.githubusercontent.com/himanshujha199/cornflake-innodata/main/webui/server_setup.sh | bash
set -euo pipefail
REPO_URL=https://github.com/himanshujha199/cornflake-innodata.git
REPO_DIR="$HOME/cornflake-innodata"
ME="$(id -un)"

echo "== 1/6 system packages and Docker"
sudo apt-get update -y
sudo apt-get install -y ca-certificates curl git
command -v docker >/dev/null || curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$ME"
sudo systemctl enable --now docker

echo "== 2/6 swap (only on small machines)"
if [ "$(free -m | awk '/Mem:/ {print $2}')" -lt 4000 ] && ! swapon --show | grep -q .; then
  sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "== 3/6 uv and the code"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
[ -d "$REPO_DIR/.git" ] || git clone "$REPO_URL" "$REPO_DIR"
cd "$REPO_DIR" && git pull --ff-only && uv sync

echo "== 4/6 warm-up: build every task image once (10 to 20 minutes)"
sg docker -c "cd '$REPO_DIR' && TASKFACTORY_LLM_BACKEND=replay TASKFACTORY_SOLVER=off \
  '$HOME/.local/bin/uv' run factory harbor tasks/click/* reusability-demo/marshmallow/* --agent oracle"

echo "== 5/6 cloudflared"
if ! command -v cloudflared >/dev/null; then
  arch="$(dpkg --print-architecture)"
  curl -fsSL -o /tmp/cloudflared.deb \
    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${arch}.deb"
  sudo dpkg -i /tmp/cloudflared.deb
fi

echo "== 6/6 services"
sudo tee /etc/systemd/system/taskfactory-webui.service >/dev/null <<UNIT
[Unit]
Description=Coding Task Factory web UI
After=docker.service network-online.target
Requires=docker.service
[Service]
User=$ME
WorkingDirectory=$REPO_DIR
Environment=PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$REPO_DIR/webui/start.sh
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
sudo tee /etc/systemd/system/taskfactory-tunnel.service >/dev/null <<UNIT
[Unit]
Description=Cloudflare quick tunnel to the web UI
After=taskfactory-webui.service network-online.target
[Service]
ExecStart=/usr/bin/cloudflared tunnel --no-autoupdate --url http://localhost:8501
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
chmod +x "$REPO_DIR/webui/start.sh"
sudo systemctl daemon-reload
sudo systemctl enable --now taskfactory-webui taskfactory-tunnel
sleep 15
echo
echo "Public link:"
sudo journalctl -u taskfactory-tunnel --no-pager | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1
echo "Show it again later with:"
echo "  sudo journalctl -u taskfactory-tunnel | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1"
