#!/usr/bin/env bash
# One-time setup of the app host (Ubuntu 24.04 on EC2 t3.micro).
# Run as the ubuntu user from the cloned repository:
#   cd ~/food-pantry-referral && bash deploy/app/setup_app_host.sh
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_DIR"

sudo apt-get update -y
sudo apt-get install -y python3-venv python3-pip nginx postgresql-client

python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo "Created .env from .env.example. Fill in DATABASE_URL, VLLM_BASE_URL, and VLLM_API_KEY, then rerun."
  exit 1
fi

.venv/bin/python -m pantry.cli init-db
.venv/bin/python -m pantry.cli seed-directory

sudo cp deploy/systemd/pantry.service /etc/systemd/system/pantry.service
sudo systemctl daemon-reload
sudo systemctl enable --now pantry

sudo cp deploy/nginx/pantry.conf /etc/nginx/sites-available/pantry
sudo ln -sf /etc/nginx/sites-available/pantry /etc/nginx/sites-enabled/pantry
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx

echo "App is running behind Nginx on port 80."
echo "Next, create the admin once:  .venv/bin/python -m pantry.cli create-admin"
