"""E2E test: two libtorrent sessions in one process, seed <-> leech.

Creates a payload, a .torrent, seeds from session A, downloads in session
B both via .torrent and via magnet, verifies byte-for-byte equality.
libtorrent 2.x quirk: default add flags include `paused`; the engine must
clear it or torrents never start.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import libtorrent as lt


def make_session(port: int) -> lt.session:
    params = lt.session_params()
    params.listen_interfaces = "0.0.0.0:%d" % port
    params.settings["enable_dht"] = False
    params.settings["enable_lsd"] = False
    params.settings["enable_upnp"] = False
    params.settings["enable_natpmp"] = False
    return lt.session(params)


def wait_for(cond, timeout=90, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return
        time.sleep(0.5)
    raise TimeoutError("timed out waiting for " + what)


def main() -> int:
    root = tempfile.mkdtemp(prefix="stealthit-e2e-")
    payload_dir = os.path.join(root, "payload")
    seed_dir = os.path.join(root, "seed")
    leech_dir = os.path.join(root, "leech")
    leech_magnet_dir = os.path.join(root, "leech_magnet")
    for d in (payload_dir, seed_dir, leech_dir, leech_magnet_dir):
        os.makedirs(d)

    payload = os.urandom(3 * 1024 * 1024 + 12345)
    with open(os.path.join(payload_dir, "data.bin"), "wb") as f:
        f.write(payload)
    with open(os.path.join(payload_dir, "readme.txt"), "wb") as f:
        f.write(b"StealthIt e2e payload\n" * 100)

    fs = lt.file_storage()
    lt.add_files(fs, payload_dir)
    t = lt.create_torrent(fs, 16 * 1024)
    lt.set_piece_hashes(t, os.path.dirname(payload_dir))
    torrent_file = os.path.join(root, "test.torrent")
    with open(torrent_file, "wb") as f:
        f.write(lt.bencode(t.generate()))
    info_hash = str(lt.torrent_info(torrent_file).info_hash())
    print("info_hash:", info_hash)

    seed_ses = make_session(6887)
    leech_ses = make_session(6888)

    sp = lt.add_torrent_params()
    sp.ti = lt.torrent_info(torrent_file)
    sp.save_path = seed_dir
    sp.flags = lt.torrent_flags.auto_managed
    seed_ses.add_torrent(sp)

    # --- .torrent-based download
    lp = lt.add_torrent_params()
    lp.ti = lt.torrent_info(torrent_file)
    lp.save_path = leech_dir
    lp.flags = lt.torrent_flags.auto_managed
    leech = leech_ses.add_torrent(lp)
    leech.connect_peer(("127.0.0.1", 6887))
    wait_for(lambda: leech.status().is_seeding, what="leech to finish")

    for name in ("data.bin", "readme.txt"):
        got = open(os.path.join(leech_dir, "payload", name), "rb").read()
        want = open(os.path.join(payload_dir, name), "rb").read()
        assert hashlib.sha256(got).digest() == hashlib.sha256(want).digest(), name
    print("torrent-file transfer OK (%d bytes)" % len(payload))

    # --- magnet-based download (metadata exchange)
    mp = lt.add_torrent_params()
    mp.url = magnet = lt.make_magnet_uri(seed_ses.get_torrents()[0])
    mp.save_path = leech_magnet_dir
    mp.flags = lt.torrent_flags.auto_managed
    mleech = leech_ses.add_torrent(mp)
    mleech.connect_peer(("127.0.0.1", 6887))
    wait_for(lambda: mleech.status().is_seeding, what="magnet leech to finish")
    got = open(os.path.join(leech_magnet_dir, "payload", "data.bin"), "rb").read()
    assert got == payload, "magnet payload mismatch"
    print("magnet transfer OK")

    seed_ses.close()
    leech_ses.close()
    shutil.rmtree(root, ignore_errors=True)
    print("E2E OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
