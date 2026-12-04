#!/bin/bash
set -e

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  Java Sensei"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Python check
if ! command -v python3 &>/dev/null; then
  echo "✗ Python 3 not found. Install it from https://python.org"
  exit 1
fi

# Load .env if it exists
if [ -f .env ]; then
  export $(cat .env | grep -v '^#' | xargs)
fi

# API key check
if [ -z "$GROQ_API_KEY" ]; then
  echo ""
  echo "✗ GROQ_API_KEY is not set."
  echo "  Get a key at: https://console.groq.com"
  echo "  Then run:     export GROQ_API_KEY=gsk_..."
  echo ""
  exit 1
fi

cd "$(dirname "$0")"

echo "→ Installing/updating dependencies…"
pip install -r requirements.txt -q --break-system-packages 2>/dev/null \
  || pip install -r requirements.txt -q

echo ""
echo "  App running at → http://localhost:5000"
echo "  Press Ctrl+C to stop."
echo ""

python3 app.py
