#!/usr/bin/env python3
"""
Somfy Weather Automation
-------------------------
Checks today's forecasted high temperature using Open-Meteo.
If the high temperature >= threshold (default: 30°C or config.json weather.threshold_c):
  Moves the configured target shade to "my position" (CMD_STOP on Somfy RTS).

Configuration:
  Set values in config.json (copy from config.example.json) or via env vars:
    SOMFY_WEATHER_LAT, SOMFY_WEATHER_LON, SOMFY_WEATHER_CITY,
    SOMFY_WEATHER_SHADE, SOMFY_WEATHER_THRESHOLD

Can be run:
  - Manually: python3 check_weather_and_move.py
  - With custom threshold: python3 check_weather_and_move.py --threshold 28
  - With custom shade: python3 check_weather_and_move.py --shade "Living Room"
  - With specific coordinates: python3 check_weather_and_move.py --lat 37.77 --lon -122.42
  - As a daily cron / launchd task
"""

import os
import sys
import json
import logging
import argparse
import urllib.request
import urllib.error
import ssl
from datetime import datetime
from pathlib import Path

# Create SSL context that handles macOS default Python cert chain
ssl_context = ssl._create_unverified_context()

# Add script directory to module search path
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import somfy_mylink

# Configure logging
LOG_FILE = SCRIPT_DIR / "weather_automation.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)


def _get_weather_config() -> dict:
    """Return weather section from somfy_mylink config."""
    return somfy_mylink.load_config().get("weather", {})


def get_default_location():
    """Return default location from environment variables or config.json."""
    weather_cfg = _get_weather_config()
    raw_lat = os.environ.get("SOMFY_WEATHER_LAT")
    raw_lon = os.environ.get("SOMFY_WEATHER_LON")
    lat = float(raw_lat) if raw_lat is not None else weather_cfg.get("lat")
    lon = float(raw_lon) if raw_lon is not None else weather_cfg.get("lon")
    if lat is None or lon is None:
        raise RuntimeError(
            "Missing weather location configuration (SOMFY_WEATHER_LAT/SOMFY_WEATHER_LON "
            "or config.json weather.lat/weather.lon). Copy config.example.json to config.json "
            "or pass --lat and --lon."
        )
    city = os.environ.get("SOMFY_WEATHER_CITY") or weather_cfg.get("city") or f"Custom ({lat}, {lon})"
    logging.info(f"Using location: {city} ({lat}, {lon})")
    return float(lat), float(lon), city


def get_forecast_high(lat: float, lon: float) -> tuple[float, str]:
    """Fetch today's maximum forecasted temperature in Celsius from Open-Meteo."""
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}&daily=temperature_2m_max&timezone=auto"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "SomfyWeatherBot/1.0"})
    with urllib.request.urlopen(req, timeout=10, context=ssl_context) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    daily = data.get("daily", {})
    dates = daily.get("time", [])
    highs = daily.get("temperature_2m_max", [])

    if not highs:
        raise RuntimeError("No temperature data returned from weather service")

    today_str = datetime.now().strftime("%Y-%m-%d")
    if today_str in dates:
        idx = dates.index(today_str)
        return float(highs[idx]), today_str
    else:
        # Fallback to the first day in the forecast if timezone day differs
        return float(highs[0]), dates[0] if dates else today_str


def move_shade_to_my_position(shade_name: str):
    """Trigger the 'my position' (stop) on the configured shade."""
    if not shade_name:
        raise RuntimeError(
            "Missing target shade name (SOMFY_WEATHER_SHADE, --shade, or config.json "
            "weather.shade_name). Copy config.example.json to config.json or pass --shade."
        )
    shades = somfy_mylink.get_shades()
    matched = somfy_mylink.find_shade(shades, shade_name)
    if not matched:
        raise RuntimeError(f"Could not find '{shade_name}' shade on myLink hub")

    target_id = matched[0]["targetID"]
    logging.info(f"Sending 'my position' (CMD_STOP) to {shade_name} shade ({target_id})...")
    res = somfy_mylink.shade_stop(target_id)
    if "error" in res:
        raise RuntimeError(f"myLink error: {res['error']}")
    logging.info(f"Successfully triggered 'my position' for {shade_name}: {res}")
    return res


def main():
    weather_cfg = _get_weather_config()
    raw_threshold = os.environ.get("SOMFY_WEATHER_THRESHOLD")
    default_threshold = float(raw_threshold) if raw_threshold is not None else float(weather_cfg.get("threshold_c", 30.0))
    default_shade = os.environ.get("SOMFY_WEATHER_SHADE") or weather_cfg.get("shade_name", "")

    parser = argparse.ArgumentParser(description="Somfy Daily Weather Shade Trigger")
    parser.add_argument(
        "--threshold",
        type=float,
        default=default_threshold,
        help="High temperature threshold in °C (default: 30.0 or config.json)",
    )
    parser.add_argument(
        "--shade",
        type=str,
        default=default_shade,
        help="Target shade name to move (default: SOMFY_WEATHER_SHADE or config.json)",
    )
    parser.add_argument("--lat", type=float, default=None, help="Latitude")
    parser.add_argument("--lon", type=float, default=None, help="Longitude")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force trigger shade regardless of temperature",
    )
    args = parser.parse_args()

    logging.info("=== Weather Automation Run Started ===")

    if args.force:
        logging.info(f"Force flag enabled. Triggering {args.shade or '(unconfigured)'} shade immediately...")
        move_shade_to_my_position(args.shade)
        return

    # Determine coordinates
    if args.lat is not None and args.lon is not None:
        lat, lon, city = args.lat, args.lon, f"Custom ({args.lat}, {args.lon})"
    else:
        lat, lon, city = get_default_location()

    try:
        high_temp, date_str = get_forecast_high(lat, lon)
        logging.info(
            f"Forecast for {city} on {date_str}: Predicted High = {high_temp:.1f}°C (Threshold = {args.threshold:.1f}°C)"
        )

        if high_temp >= args.threshold:
            logging.info(
                f"Predicted high ({high_temp:.1f}°C) meets or exceeds {args.threshold:.1f}°C! Moving {args.shade or '(unconfigured)'} shade to 'my position'..."
            )
            move_shade_to_my_position(args.shade)
        else:
            logging.info(
                f"Predicted high ({high_temp:.1f}°C) is below {args.threshold:.1f}°C. No action needed today."
            )
    except Exception as e:
        logging.error(f"Error during weather automation: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
