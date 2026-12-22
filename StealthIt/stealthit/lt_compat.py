"""Compatibility helpers across libtorrent Python API versions.

libtorrent renamed set_pos to set_file_priority-related accessors and
moved session_params in 2.x; this module hides the differences.
"""
from __future__ import annotations

import libtorrent as lt


def make_session_params(state: bytes | None = None) -> lt.session_params:
    """Build session_params carrying saved state (or fresh defaults)."""
    if state:
        params = lt.session_params(state)
    else:
        params = lt.session_params()
    return params


def apply_listen_interfaces(params: lt.session_params, port: int) -> None:
    """Configure BitTorrent listen sockets on the given port."""
    interfaces = [
        "0.0.0.0:%d" % port,
        "[::]:%d" % port,
    ]
    try:
        params.listen_interfaces = ",".join(interfaces)
    except Exception:
        # Older builds expose set_listen_interfaces on the session instead.
        pass


def enable_dht(params: lt.session_params, enabled: bool = True) -> None:
    """Turn DHT on or off at the settings-pack level.

    In libtorrent 2.x Python bindings, session_params.settings is a dict.
    """
    try:
        params.settings["enable_dht"] = enabled
        params.settings["dht_announce_interval"] = 15 * 60
    except Exception:
        pass


def set_alert_mask(params: lt.session_params) -> None:
    """Subscribe to the alerts the daemon needs."""
    mask = (
        lt.alert.category_t.status_notification
        | lt.alert.category_t.storage_notification
        | lt.alert.category_t.error_notification
        | lt.alert.category_t.progress_notification
    )
    try:
        params.alert_mask = int(mask)
    except Exception:
        pass


def apply_post_session_settings(ses: lt.session) -> None:
    """Settings that must be applied after the session exists."""
    settings = {
        "enable_dht": True,
        "enable_lsd": True,
        "enable_upnp": True,
        "enable_natpmp": True,
        "alert_queue_size": 5000,
        "active_downloads": 8,
        "active_seeds": 8,
        "active_limit": 16,
        "connections_limit": 300,
        "user_agent": "StealthIt/1.0",
    }
    try:
        ses.apply_settings(settings)
    except Exception:
        pass
