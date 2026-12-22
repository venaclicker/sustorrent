"""Torrent engine for StealthIt.

A thin wrapper around a libtorrent session: add/remove/pause torrents,
collect status, and stream alerts. Pure Python, no UI, no admin rights.
"""
from __future__ import annotations

import os
import threading
import time

import libtorrent as lt

from .lt_compat import (
    apply_listen_interfaces,
    apply_post_session_settings,
    enable_dht,
    make_session_params,
    set_alert_mask,
)
from .state import StateStore

DEFAULT_LISTEN_PORT = 6881
STATE_FILENAME = "session_state.bin"
PENDING_MAGNETS_FILE = "pending_magnets.json"


class TorrentInfo:
    """Serializable snapshot of one torrent's state."""

    __slots__ = (
        "name", "info_hash", "magnet", "save_path", "state", "paused",
        "progress", "total_wanted", "total_done", "download_rate",
        "upload_rate", "num_peers", "num_seeds", "eta", "ratio",
        "files", "error", "added_time", "size",
    )

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__slots__}


def _torrent_state_str(status) -> str:
    try:
        s = str(status.state)
        # str() of the enum in 2.x looks like "downloading"; in 1.x it is
        # "torrent_status.downloading" - normalize both.
        if "." in s:
            s = s.rsplit(".", 1)[-1]
        return s
    except Exception:
        return "unknown"


def _magnet_of(handle) -> str:
    try:
        return lt.make_magnet_uri(handle)
    except Exception:
        return ""


class TorrentEngine:
    """Owns the libtorrent session and all torrent handles."""

    def __init__(self, state_dir: str, listen_port: int = DEFAULT_LISTEN_PORT) -> None:
        self.state_dir = state_dir
        self.listen_port = listen_port
        self.store = StateStore(state_dir)
        self._lock = threading.RLock()
        self._handles: dict = {}
        self._added_time: dict = {}
        self._stop = False
        self._session = None
        self._thread: threading.Thread | None = None
        self._pending_magnets = self.store.read_json(PENDING_MAGNETS_FILE) or []

    # ------------------------------------------------------------------ life

    def start(self) -> None:
        """Bring up the session, restore state, start the alert pump."""
        with self._lock:
            if self._session is not None:
                return
            params = make_session_params(self.store.read_bytes(STATE_FILENAME))
            apply_listen_interfaces(params, self.listen_port)
            enable_dht(params, True)
            set_alert_mask(params)
            # Local peer discovery + no admin needed for any of this.
            try:
                params.settings["active_seeds"] = 8
            except Exception:
                pass
            self._session = lt.session(params)
            apply_post_session_settings(self._session)
            for magnet in list(self._pending_magnets):
                try:
                    self._add_magnet_internal(magnet)
                except Exception:
                    pass
            self._stop = False
            self._thread = threading.Thread(
                target=self._pump_alerts, name="stealthit-alerts", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        """Save state and shut the session down cleanly."""
        with self._lock:
            if self._session is None:
                return
            self._stop = True
            session, self._session = self._session, None
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None
        try:
            state = session.save_state()
            self.store.write_bytes(STATE_FILENAME, state)
        except Exception:
            pass
        try:
            self.store.write_json(PENDING_MAGNETS_FILE, self._pending_magnets)
        except Exception:
            pass
        try:
            session.pause()
            session.close()
        except Exception:
            pass

    # ----------------------------------------------------------------- add

    def add_torrent(self, uri: str, save_path: str | None = None) -> dict:
        """Add by .torrent file path, magnet URI, or info-hash hex."""
        with self._lock:
            return self._add_magnet_internal(uri, save_path)

    def _add_magnet_internal(self, uri: str, save_path: str | None = None) -> dict:
        if save_path is None:
            save_path = os.path.join(self.state_dir, "downloads")
        os.makedirs(save_path, exist_ok=True)
        params = lt.add_torrent_params()
        if os.path.isfile(uri):
            params.ti = lt.torrent_info(uri)
        else:
            # Accept magnet URIs, bare info-hashes and .torrent bytes
            # that were pasted rather than saved to disk.
            if uri.strip().startswith("magnet:"):
                params.url = uri.strip()
            else:
                params.url = "magnet:?xt=urn:btih:" + uri.strip()
        params.save_path = save_path
        handle = self._session.add_torrent(params)
        ih = str(handle.info_hash()) if handle.is_valid() else ""
        self._handles[ih] = handle
        self._added_time[ih] = time.time()
        if params.ti is None and ih not in self._pending_magnets:
            self._pending_magnets.append(uri if uri.startswith("magnet:") else "")
        return {"info_hash": ih}

    def add_torrent_bytes(self, data: bytes, save_path: str | None = None) -> dict:
        """Add a .torrent file supplied as raw bytes."""
        with self._lock:
            if save_path is None:
                save_path = os.path.join(self.state_dir, "downloads")
            os.makedirs(save_path, exist_ok=True)
            ti = lt.torrent_info(data)
            params = lt.add_torrent_params()
            params.ti = ti
            params.save_path = save_path
            handle = self._session.add_torrent(params)
            ih = str(handle.info_hash())
            self._handles[ih] = handle
            self._added_time[ih] = time.time()
            return {"info_hash": ih}

    def _resolve_handle(self, key: str):
        """Find a handle by info-hash (with or without the magnet prefix)."""
        h = self._handles.get(key)
        if h is not None:
            return h
        for ih, cand in self._handles.items():
            if key.lower() in ih.lower():
                return cand
        return None

    # ------------------------------------------------------------ control

    def pause(self, key: str) -> None:
        with self._lock:
            h = self._resolve_handle(key)
            if h:
                h.pause()

    def resume(self, key: str) -> None:
        with self._lock:
            h = self._resolve_handle(key)
            if h:
                h.resume()

    def remove(self, key: str, delete_files: bool = False) -> None:
        with self._lock:
            h = self._resolve_handle(key)
            if not h:
                return
            ih = self._key_of(h)
            opts = lt.session.delete_files if delete_files else 0
            try:
                self._session.remove_torrent(h, opts)
            except Exception:
                self._session.remove_torrent(h)
            self._handles.pop(ih, None)
            self._added_time.pop(ih, None)
            magnet = _magnet_of(h)
            if magnet in self._pending_magnets:
                self._pending_magnets.remove(magnet)

    def _key_of(self, handle) -> str:
        for ih, cand in self._handles.items():
            if cand is handle or str(cand.info_hash()) == str(handle.info_hash()):
                return ih
        return str(handle.info_hash())

    # -------------------------------------------------------------- status

    def status(self) -> list[dict]:
        """Snapshot of every torrent for the API layer."""
        with self._lock:
            handles = list(self._handles.values())
        out = []
        for h in handles:
            if not h.is_valid():
                continue
            try:
                st = h.status()
            except Exception:
                continue
            info = TorrentInfo()
            info.name = st.name or "(fetching metadata)"
            try:
                info.info_hash = str(st.info_hashes.v1) if hasattr(st, "info_hashes") else str(st.info_hash)
            except Exception:
                info.info_hash = ""
            info.magnet = _magnet_of(h)
            info.save_path = st.save_path
            info.state = _torrent_state_str(st)
            info.paused = bool(st.paused)
            info.progress = float(st.progress)
            info.total_wanted = int(st.total_wanted)
            info.total_done = int(st.total_done)
            info.download_rate = float(st.download_rate)
            info.upload_rate = float(st.upload_rate)
            info.num_peers = int(st.num_peers)
            info.num_seeds = int(st.num_seeds)
            info.error = str(st.errc.message()) if st.errc.value() else ""
            info.added_time = self._added_time.get(info.info_hash, 0)
            info.size = info.total_wanted
            # ETA
            if st.download_rate > 1024 and st.total_wanted > st.total_done:
                remaining = st.total_wanted - st.total_done
                info.eta = int(remaining / st.download_rate)
            else:
                info.eta = -1
            # Ratio
            try:
                all_time = st.all_time_download
                info.ratio = (float(st.all_time_upload) / all_time) if all_time > 0 else 0.0
            except Exception:
                info.ratio = 0.0
            # Files
            files = []
            try:
                ti = h.torrent_file()
                if ti is not None:
                    fs = ti.files()
                    for i in range(fs.num_files()):
                        files.append({
                            "path": fs.file_path(i),
                            "size": fs.file_size(i),
                            "progress": float(h.file_progress()[i]) if h.file_progress() else 0,
                        })
            except Exception:
                pass
            info.files = files
            out.append(info.to_dict())
        return out

    def stats(self) -> dict:
        """Global session counters."""
        with self._lock:
            if self._session is None:
                return {"dht_nodes": 0, "download_rate": 0, "upload_rate": 0}
            st = self._session.status()
            return {
                "dht_nodes": int(st.dht_nodes),
                "download_rate": float(st.download_rate),
                "upload_rate": float(st.upload_rate),
                "listen_port": int(st.listen_port),
            }

    # --------------------------------------------------------------- pump

    def _pump_alerts(self) -> None:
        """Background loop: drain alerts, persist state periodically."""
        last_save = 0.0
        while not self._stop:
            session = self._session
            if session is None:
                break
            try:
                for alert in session.pop_alerts():
                    self._on_alert(alert)
            except Exception:
                pass
            now = time.time()
            if now - last_save > 30:
                last_save = now
                try:
                    session.save_state()
                    self.store.write_bytes(STATE_FILENAME, session.save_state())
                except Exception:
                    pass
                try:
                    self.store.write_json(PENDING_MAGNETS_FILE, self._pending_magnets)
                except Exception:
                    pass
            time.sleep(0.5)

    def _on_alert(self, alert) -> None:
        try:
            if isinstance(alert, lt.metadata_received_alert):
                h = alert.handle
                if h.is_valid():
                    ih = str(h.info_hash())
                    magnet = _magnet_of(h)
                    if magnet in self._pending_magnets:
                        self._pending_magnets.remove(magnet)
        except Exception:
            pass
