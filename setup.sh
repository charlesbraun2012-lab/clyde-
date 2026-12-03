#!/usr/bin/env bash
# One-time setup for Linux / macOS
set -e
cd "$(dirname "$0")"
if ! command -v ollama >/dev/null 2>&1; then
  if [[ "$OSTYPE" == darwin* ]]; then
    echo "Install Ollama from https://ollama.com/download, open it once, then run ./setup.sh again."; exit 1
  fi
  echo "Installing Ollama (free local AI runner)..."
  curl -fsSL https://ollama.com/install.sh | sh
fi
MODEL=$(python3 -c "import json;print(json.load(open('config.json'))['model'])")
echo "Downloading the model $MODEL (one time, ~2 GB)..."
ollama pull "$MODEL"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt
# Voice mode (optional, all offline): mic + speech libraries
.venv/bin/pip install -r requirements-voice.txt || echo "(voice packages didn't install; voice mode will be off)"
if command -v apt-get >/dev/null 2>&1; then
  echo "Installing the microphone library and a speaking voice (needs your password)..."
  sudo apt-get install -y libportaudio2 espeak-ng || true
fi
chmod +x clyde.sh
echo; echo "All set. Start Clyde with:  ./clyde.sh"
