#!/usr/bin/env bash

cd "$(dirname "$0")"

echo "Checking dependencies..."
python3 -m pip install -q flask requests

echo "=========================================="
echo "    Launching Somfy myLink Web UI"
echo "=========================================="
echo ""

# Find any existing Flask server and kill it
ps aux | grep "[p]ython3 somfy_web.py" | awk '{print $2}' | xargs kill -9 2>/dev/null

# Start the server
python3 somfy_web.py
