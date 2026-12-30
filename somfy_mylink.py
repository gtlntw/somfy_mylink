#!/usr/bin/env python3
"""
Somfy myLink Local Control Script
===================================
Controls Somfy myLink shades on your local network — no cloud, no app needed.

Configuration:
  Copy config.example.json to config.json and fill in your myLink settings,
  or set environment variables (which take precedence over config.json):
    SOMFY_CONFIG_PATH    (optional path to config JSON)
    SOMFY_MYLINK_IP      (myLink hub LAN IP address)
    SOMFY_MYLINK_PORT    (default: 44100)
    SOMFY_SYSTEM_ID      (myLink System ID / auth string)
    SOMFY_DEVICE_ID      (myLink Device ID prefix for shade channels)
    SOMFY_MAX_CHANNELS   (default: 16)

Usage:
  python3 somfy_mylink.py                     # interactive menu
  python3 somfy_mylink.py --list              # list shades + scenes
  python3 somfy_mylink.py --up   "Living Room"
  python3 somfy_mylink.py --down "Office"
  python3 somfy_mylink.py --stop "Bedroom"
  python3 somfy_mylink.py --up-all
  python3 somfy_mylink.py --down-all
  python3 somfy_mylink.py --scene "Morning"
"""

import os
import socket
import json
import sys
import argparse
import concurrent.futures
from pathlib import Path

# ─── CONFIGURATION ────────────────────────────────────────────────────────────
def load_config() -> dict:
    """Load local JSON configuration if present."""
    config_path = Path(
        os.environ.get("SOMFY_CONFIG_PATH", Path(__file__).resolve().parent / "config.json")
    )
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    return {}


_CONFIG       = load_config()
_MYLINK_CFG   = _CONFIG.get("mylink", {})

MYLINK_IP     = os.environ.get("SOMFY_MYLINK_IP") or _MYLINK_CFG.get("ip", "")
MYLINK_PORT   = int(os.environ.get("SOMFY_MYLINK_PORT") or _MYLINK_CFG.get("port", 44100))
SYSTEM_ID     = os.environ.get("SOMFY_SYSTEM_ID") or _MYLINK_CFG.get("system_id", "")
DEVICE_ID     = os.environ.get("SOMFY_DEVICE_ID") or _MYLINK_CFG.get("device_id", "")
MAX_CHANNELS  = int(os.environ.get("SOMFY_MAX_CHANNELS") or _MYLINK_CFG.get("max_channels", 16))
# ──────────────────────────────────────────────────────────────────────────────

CMD_UP   = 0   # Raise / Open
CMD_DOWN = 1   # Lower / Close
CMD_STOP = 2   # Stop (my position)


def _require_config(require_device_id: bool = False) -> None:
    """Raise a clear error if required myLink configuration is missing."""
    missing = []
    if not MYLINK_IP:
        missing.append("SOMFY_MYLINK_IP / config.json mylink.ip")
    if not SYSTEM_ID:
        missing.append("SOMFY_SYSTEM_ID / config.json mylink.system_id")
    if require_device_id and not DEVICE_ID:
        missing.append("SOMFY_DEVICE_ID / config.json mylink.device_id")
    if missing:
        raise RuntimeError(
            "Missing Somfy myLink configuration: "
            + ", ".join(missing)
            + ". Copy config.example.json to config.json or set environment variables."
        )


# ─── LOW-LEVEL COMMS ──────────────────────────────────────────────────────────

def send(method: str, params: dict, req_id: int = 1) -> dict:
    """Send a JSON-RPC command and return the parsed response."""
    _require_config(require_device_id=False)
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": req_id,
        "method": method,
        "params": {"auth": SYSTEM_ID, **params}
    }) + "\r\n"
    s = socket.socket()
    s.settimeout(5)
    try:
        s.connect((MYLINK_IP, MYLINK_PORT))
        s.sendall(payload.encode())
        return json.loads(s.recv(65536).decode().strip())
    finally:
        s.close()


# ─── SHADE CONTROL ────────────────────────────────────────────────────────────

def shade_up(target_id: str)   -> dict: return send("mylink.move.up", {"targetID": target_id})
def shade_down(target_id: str) -> dict: return send("mylink.move.down", {"targetID": target_id})
def shade_stop(target_id: str) -> dict: return send("mylink.move.stop", {"targetID": target_id})


# ─── CHANNEL / SCENE DISCOVERY ────────────────────────────────────────────────

def get_shades() -> list[dict]:
    """Return all configured shades as [{'name', 'targetID', 'channel', 'type'}]."""
    _require_config(require_device_id=True)
    import time
    results = []
    for i in range(1, MAX_CHANNELS + 1):
        tid = f"{DEVICE_ID}.{i}"
        
        # Retry loop for dropped connections
        for attempt in range(3):
            try:
                resp = send("mylink.status.info", {"targetID": tid}, req_id=i)
                result = resp.get("result")
                if isinstance(result, dict):
                    results.append({
                        "channel": i, 
                        "name": result.get("name", "").strip(),
                        "targetID": tid, 
                        "type": result.get("type")
                    })
                break # Success, move to next channel
            except Exception as e:
                time.sleep(0.5) # Wait longer on failure
                if attempt == 2:
                    print(f"Warning: Failed to fetch channel {i} after 3 attempts: {e}")
        
        time.sleep(0.25)  # Prevent flooding the myLink which drops connections
    return results


def get_scenes() -> list[dict]:
    """Return all configured scenes as [{'name', 'sceneID'}]."""
    resp = send("mylink.scene.list", {})
    return resp.get("result", [])


def run_scene(scene_id: int) -> dict:
    return send("mylink.scene.run", {"sceneID": scene_id})


# ─── HELPERS ──────────────────────────────────────────────────────────────────

def direction_icon(d: int) -> str:
    return {CMD_UP: "↑", CMD_DOWN: "↓", CMD_STOP: "■"}.get(d, "?")


def find_shade(shades: list[dict], name: str) -> list[dict]:
    return [s for s in shades if name.lower() in s["name"].lower()]


def print_result(shade_name: str, direction: int, resp: dict):
    ok = "error" not in resp
    icon = direction_icon(direction)
    status = "✅" if ok else f"❌ {resp.get('error', {}).get('message', '')}"
    print(f"  {icon} {shade_name}: {status}")


# ─── INTERACTIVE MENU ─────────────────────────────────────────────────────────

def interactive_menu():
    print(f"\n{'═'*54}")
    print(f"  🪟  Somfy myLink Controller  |  {MYLINK_IP}")
    print(f"{'═'*54}")

    print("\n  Loading shades & scenes...", end="", flush=True)
    shades = get_shades()
    scenes = get_scenes()
    print(f" done.\n")

    print(f"  Shades ({len(shades)}):")
    for s in shades:
        print(f"    [{s['channel']}] {s['name']}")

    print(f"\n  Scenes ({len(scenes)}):")
    for i, sc in enumerate(scenes):
        print(f"    [S{i+1}] {sc['name']}")

    print(f"\n{'─'*54}")
    print("  Commands:")
    print("    <n>u / <n>d / <n>s  — shade up/down/stop  (e.g. 1u, 2d)")
    print("    S<n>                — run scene            (e.g. S3)")
    print("    au / ad             — all shades up/down")
    print("    q                   — quit")
    print(f"{'─'*54}\n")

    while True:
        try:
            raw = input("Command: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n👋 Bye!")
            break

        if raw == "q":
            print("👋 Bye!")
            break

        # All shades up/down
        if raw == "au":
            for sh in shades:
                print_result(sh["name"], CMD_UP, shade_up(sh["targetID"]))
            continue
        if raw == "ad":
            for sh in shades:
                print_result(sh["name"], CMD_DOWN, shade_down(sh["targetID"]))
            continue

        # Scene: S1, S2, ...
        if raw.startswith("s") and raw[1:].isdigit():
            idx = int(raw[1:]) - 1
            if 0 <= idx < len(scenes):
                sc = scenes[idx]
                resp = run_scene(sc["sceneID"])
                ok = "error" not in resp
                print(f"  🎬 {sc['name']}: {'✅' if ok else '❌'}")
            else:
                print(f"  ⚠️  No scene S{idx+1}. Pick S1–S{len(scenes)}")
            continue

        # Shade: 1u, 2d, 3s
        if len(raw) >= 2 and raw[:-1].isdigit():
            idx = int(raw[:-1]) - 1
            cmd_char = raw[-1]
            matched = [sh for sh in shades if sh["channel"] == idx + 1]
            if not matched:
                print(f"  ⚠️  No shade #{idx+1}")
                continue
            direction = {"u": CMD_UP, "d": CMD_DOWN, "s": CMD_STOP}.get(cmd_char)
            if direction is None:
                print("  ⚠️  Use u (up), d (down), or s (stop)")
                continue
            fn = {CMD_UP: shade_up, CMD_DOWN: shade_down, CMD_STOP: shade_stop}[direction]
            print_result(matched[0]["name"], direction, fn(matched[0]["targetID"]))
            continue

        print("  ⚠️  Unknown command. Try '1u', '2d', 'S1', 'au', or 'q'")


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Somfy myLink Local Controller")
    parser.add_argument("--list",     action="store_true", help="List shades and scenes")
    parser.add_argument("--up",       metavar="NAME",      help="Raise shade(s) matching NAME")
    parser.add_argument("--down",     metavar="NAME",      help="Lower shade(s) matching NAME")
    parser.add_argument("--stop",     metavar="NAME",      help="Stop shade(s) matching NAME")
    parser.add_argument("--up-all",   action="store_true", help="Raise all shades")
    parser.add_argument("--down-all", action="store_true", help="Lower all shades")
    parser.add_argument("--scene",    metavar="NAME",      help="Run a scene by name")
    args = parser.parse_args()

    if args.list:
        shades = get_shades()
        scenes = get_scenes()
        print("\nShades:")
        for s in shades:
            print(f"  [{s['channel']}] {s['name']:30s}  {s['targetID']}")
        print("\nScenes:")
        for sc in scenes:
            print(f"  {sc['name']:30s}  sceneID={sc['sceneID']}")
        return

    if args.up_all or args.down_all:
        shades = get_shades()
        direction = CMD_UP if args.up_all else CMD_DOWN
        fn = shade_up if args.up_all else shade_down
        for sh in shades:
            print_result(sh["name"], direction, fn(sh["targetID"]))
        return

    if args.up or args.down or args.stop:
        name = args.up or args.down or args.stop
        direction = CMD_UP if args.up else (CMD_DOWN if args.down else CMD_STOP)
        fn = {CMD_UP: shade_up, CMD_DOWN: shade_down, CMD_STOP: shade_stop}[direction]
        shades = get_shades()
        matched = find_shade(shades, name)
        if not matched:
            print(f"❌ No shade matching '{name}'")
            sys.exit(1)
        for sh in matched:
            print_result(sh["name"], direction, fn(sh["targetID"]))
        return

    if args.scene:
        scenes = get_scenes()
        matched = [sc for sc in scenes if args.scene.lower() in sc["name"].lower()]
        if not matched:
            print(f"❌ No scene matching '{args.scene}'")
            sys.exit(1)
        for sc in matched:
            resp = run_scene(sc["sceneID"])
            ok = "error" not in resp
            print(f"  🎬 {sc['name']}: {'✅' if ok else '❌'}")
        return

    # Default: interactive
    interactive_menu()


if __name__ == "__main__":
    main()
