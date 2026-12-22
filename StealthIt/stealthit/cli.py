"""StealthIt CLI: add/torrent commands for the command line.

Usage:
    python -m stealthit.cli make <path> -o out.torrent [ -t tracker ]
    python -m stealthit.cli add <magnet-or-torrent> [--daemon URL] [--save DIR]
    python -m stealthit.cli status [--daemon URL]
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request

DEFAULT_DAEMON = "http://127.0.0.1:8080"


def _post(url: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def cmd_make(args) -> int:
    import libtorrent as lt

    fs = lt.file_storage()
    lt.add_files(fs, args.path)
    t = lt.create_torrent(fs, 16 * 1024)
    if args.tracker:
        t.add_tracker(args.tracker)
    lt.set_piece_hashes(t, os.path.dirname(os.path.abspath(args.path)) or ".")
    data = lt.bencode(t.generate())
    out = args.output or (os.path.basename(args.path.rstrip("/\\")) + ".torrent")
    with open(out, "wb") as f:
        f.write(data)
    print("created", out, "(%d bytes)" % len(data))
    return 0


def cmd_add(args) -> int:
    res = _post(args.daemon + "/api/add", {"uri": args.uri, "save_path": args.save})
    print(json.dumps(res))
    return 0


def cmd_status(args) -> int:
    data = _get(args.daemon + "/api/status")
    for t in data.get("torrents", []):
        print(
            "%-12s %5.1f%%  %8.1f KB/s  %s"
            % (
                t.get("state", "?"),
                (t.get("progress") or 0) * 100,
                (t.get("download_rate") or 0) / 1024,
                t.get("name", "?"),
            )
        )
    s = data.get("session", {})
    print(
        "DHT nodes: %d, down: %.1f KB/s, up: %.1f KB/s"
        % (
            s.get("dht_nodes", 0),
            (s.get("download_rate") or 0) / 1024,
            (s.get("upload_rate") or 0) / 1024,
        )
    )
    return 0


import os  # noqa: E402  (used by cmd_make)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="stealthit")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_make = sub.add_parser("make", help="create a .torrent from a file/folder")
    p_make.add_argument("path")
    p_make.add_argument("-o", "--output", default=None)
    p_make.add_argument("-t", "--tracker", default=None)
    p_make.set_defaults(func=cmd_make)

    p_add = sub.add_parser("add", help="add a magnet/torrent to the daemon")
    p_add.add_argument("uri")
    p_add.add_argument("--daemon", default=DEFAULT_DAEMON)
    p_add.add_argument("--save", default=None)
    p_add.set_defaults(func=cmd_add)

    p_st = sub.add_parser("status", help="show daemon status")
    p_st.add_argument("--daemon", default=DEFAULT_DAEMON)
    p_st.set_defaults(func=cmd_status)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
