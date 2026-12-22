"""Portable launcher for StealthIt (no admin rights needed).

Expects to run from the portable bundle root where:
  - runtime/python/  holds embedded Python (with our site-packages),
  - stealthit/ package sits next to this script (or on PYTHONPATH).
Starts the daemon and opens the web UI in the default browser.
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser


def free_port(start: int, tries: int = 20) -> int:
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return start


def main() -> int:
    ap = argparse.ArgumentParser(prog="StealthIt")
    ap.add_argument("--port", type=int, default=8080, help="web UI port")
    ap.add_argument("--bt-port", type=int, default=6881, help="BitTorrent port")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    root = os.path.dirname(os.path.abspath(__file__))
    state = os.environ.get("STEALTHIT_STATE") or os.path.join(root, "state")
    os.makedirs(state, exist_ok=True)
    os.environ["STEALTHIT_STATE"] = state

    sys.path.insert(0, root)

    port = free_port(args.port)
    url = "http://127.0.0.1:%d" % port

    from stealthit.daemon import main as daemon_main

    if not args.no_browser:
        threading.Thread(
            target=lambda: (time.sleep(1.5), webbrowser.open(url)),
            daemon=True,
        ).start()

    return daemon_main([
        "--host", "127.0.0.1",
        "--port", str(port),
        "--bt-port", str(args.bt_port),
        "--state", state,
    ])


if __name__ == "__main__":
    raise SystemExit(main())
