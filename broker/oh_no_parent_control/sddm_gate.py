"""Preserve SDDM's session choices when the Wayland gate adds or removes entries."""

from __future__ import annotations

import os
import stat
import syslog
from collections.abc import Collection
from pathlib import Path

from .desktops import LoginManager, SDDM

GNOME_KIOSK_EXAMPLES = frozenset({"gnome-kiosk-script-wayland", "org.gnome.Kiosk.SearchApp.Session"})
STATE = Path("/var/lib/sddm/state.conf")
MAX_STATE = 64 * 1024
VENDOR_WAYLAND_SESSIONS = Path("/usr/share/wayland-sessions")


def hidden_sessions(manager: LoginManager, available: Collection[str]) -> frozenset[str]:
    # When Plasma moves to a gated copy, the remembered absolute path stops
    # matching. The GNOME Kiosk examples sort ahead of Plasma in the fallback.
    if manager.unit == SDDM.unit and not manager.desktops.isdisjoint(available):
        return GNOME_KIOSK_EXAMPLES
    return frozenset()


def remember_originals(removing: set[Path], *, write) -> None:
    """Point SDDM's remembered session to its original before removing the copy.

    An inactive or uninstalled SDDM can still have state for a later sign-in.
    Leave unreadable or unusual state files alone.
    """
    if not removing:
        return
    try:
        fd = os.open(STATE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            data = stream.read(MAX_STATE + 1) if stat.S_ISREG(info.st_mode) else b""
        if len(data) > MAX_STATE:
            raise OSError("oversized SDDM state")
        text = data.decode("utf-8", "surrogateescape")
        lines, section = text.split("\n"), None
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("["):
                section = stripped
                continue
            key, equals, value = stripped.partition("=")
            if section == "[Last]" and equals and key.strip() == "Session":
                remembered = Path(value.strip())
                if remembered in removing:
                    # SDDM searches its own Wayland directories independently of GDM.
                    original = VENDOR_WAYLAND_SESSIONS / remembered.name
                    if original.is_file():
                        lines[index] = f"Session={original}"
    except FileNotFoundError:
        return
    except OSError:
        syslog.syslog(syslog.LOG_WARNING, "onpc.session-gate sync outcome=sddm-state-unchanged")
        return

    updated = "\n".join(lines)
    if updated != text:
        write(STATE, updated, mode=info.st_mode & 0o777, owner=(info.st_uid, info.st_gid))
