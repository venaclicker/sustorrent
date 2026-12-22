"""StealthIt daemon: engine + HTTP API in one process.

Usage:
    python -m stealthit.daemon [--port 8080] [--bt-port 6881] [--state DIR]
                               [--token SECRET] [--host 127.0.0.1]
"""
from __future__ import annotations

import argparse
import os
import signal
import sys

from .engine import TorrentEngine
from .server import serve_forever


def default_state_dir() -> str:
    if os.environ.get("STEALTHIT_STATE"):
        return os.environ["STEALTHIT_STATE"]
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "StealthIt")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="stealthit-daemon")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--bt-port", type=int, default=6881)
    ap.add_argument("--state", default=default_state_dir())
    ap.add_argument("--token", default=None, help="require Authorization: Bearer <token>")
    args = ap.parse_args(argv)

    engine = TorrentEngine(args.state, listen_port=args.bt_port)
    engine.start()
    print(
        "StealthIt daemon: http://%s:%d (BT port %d, state %s)"
        % (args.host, args.port, args.bt_port, args.state),
        flush=True,
    )

    stop = {"flag": False}

    def _sig(signum, frame):
        stop["flag"] = True

    try:
        signal.signal(signal.SIGINT, _sig)
        signal.signal(signal.SIGTERM, _sig)
    except (ValueError, OSError):
        pass

    import threading

    http_thread = threading.Thread(
        target=serve_forever,
        args=(engine, args.host, args.port, args.token),
        daemon=True,
    )
    http_thread.start()
    try:
        while not stop["flag"] and http_thread.is_alive():
            import time

            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        print("StealthIt daemon stopped.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
