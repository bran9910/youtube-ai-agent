#!/bin/sh
# Install system dependencies for youtube-ai-agent
# Compatible with Ubuntu/Debian ARM64 and x86_64

set -e

info()  { printf '\033[0;34m[INFO]\033[0m  %s\n' "$1"; }
ok()    { printf '\033[0;32m[OK]\033[0m    %s\n' "$1"; }
warn()  { printf '\033[0;33m[WARN]\033[0m  %s\n' "$1"; }
error() { printf '\033[0;31m[ERROR]\033[0m %s\n' "$1" >&2; exit 1; }

# Check we are on a Debian-based system
if ! command -v apt-get > /dev/null 2>&1; then
  error "This script requires apt-get (Ubuntu/Debian). Adapt manually for other distros."
fi

info "Updating package lists..."
sudo apt-get update -qq

# Install system packages
info "Installing ffmpeg, curl, jq, python3-pip..."
sudo apt-get install -y -qq ffmpeg curl jq python3-pip python3-venv

ok "System packages installed."

# Install yt-dlp (latest release binary — more reliable than pip for ARM64)
info "Installing yt-dlp (latest release)..."
YT_DLP_BIN="/usr/local/bin/yt-dlp"
sudo curl -sSL "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp" -o "$YT_DLP_BIN"
sudo chmod +x "$YT_DLP_BIN"

# Verify yt-dlp
if yt-dlp --version > /dev/null 2>&1; then
  ok "yt-dlp $(yt-dlp --version) installed at $YT_DLP_BIN"
else
  warn "yt-dlp binary install failed, trying pip fallback..."
  pip3 install -q yt-dlp
  ok "yt-dlp installed via pip"
fi

# Verify ffmpeg
if ffmpeg -version > /dev/null 2>&1; then
  ok "ffmpeg $(ffmpeg -version 2>&1 | head -1 | cut -d' ' -f3) installed"
else
  error "ffmpeg installation failed. Install manually: sudo apt-get install ffmpeg"
fi

# Verify jq
if jq --version > /dev/null 2>&1; then
  ok "jq $(jq --version) installed"
fi

# Verify curl
if curl --version > /dev/null 2>&1; then
  ok "curl installed"
fi

info "All dependencies installed successfully."
info "Next step: run scripts/setup.sh"
