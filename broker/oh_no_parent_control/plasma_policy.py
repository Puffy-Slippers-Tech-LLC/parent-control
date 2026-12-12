"""Broker-owned system-bus rules for children using Plasma."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import stat

from gi.repository import Gio, GLib

from .config import UINT32_MAX

POLICY_PATH = Path("/run/oh-no-parent-control-plasma/limits.conf")
POLICY_OWNER = 0
POLICY_LIMIT = 1024 * 1024
RELOAD_TIMEOUT_MS = 3000
LOGIN_NAME = "org.freedesktop.login1"
BUS_NAME = "org.freedesktop.DBus"
POLICY_USER = re.compile(rb'  <policy user="([1-9][0-9]{3,9})">\n')
DENIED_METHODS = {"Session": ("Unlock", "SetIdleHint"), "Manager": ("UnlockSession", "UnlockSessions")}
_UNCONFIRMED = object()


def _render(uids: set[int]) -> bytes:
    lines = ["<busconfig>"]
    for uid in sorted(uids):
        lines.append(f'  <policy user="{uid}">')
        for interface, methods in DENIED_METHODS.items():
            for method in methods:
                lines.append(f'    <deny send_type="method_call" send_destination="{LOGIN_NAME}" '
                             f'send_interface="{LOGIN_NAME}.{interface}" send_member="{method}"/>')
        lines.append("  </policy>")
    return ("\n".join(lines) + "\n</busconfig>\n").encode("ascii")


class PlasmaPolicy:
    """Publish canonical policy before waiting for activation on the system bus.

    The broker serializes all calls. The file records the requested state even
    across lost reload replies. A new instance confirms it again before use.
    """

    def __init__(self, connection):
        self._connection = connection
        self._loaded = None

    @contextmanager
    def _directory(self):
        descriptor = os.open(POLICY_PATH.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            metadata = os.fstat(descriptor)
            if metadata.st_uid != POLICY_OWNER or stat.S_IMODE(metadata.st_mode) != 0o755:
                raise RuntimeError("unsafe Plasma policy directory")
            yield descriptor
        finally:
            os.close(descriptor)

    @staticmethod
    def _read(directory: int) -> tuple[bytes | None, set[int]]:
        try:
            descriptor = os.open(POLICY_PATH.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                                 dir_fd=directory)
        except FileNotFoundError:
            return None, set()
        with os.fdopen(descriptor, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_uid != POLICY_OWNER
                    or stat.S_IMODE(metadata.st_mode) != 0o644 or metadata.st_size > POLICY_LIMIT):
                raise RuntimeError("unsafe Plasma policy file")
            content = stream.read(POLICY_LIMIT + 1)
        uids = {int(uid) for uid in POLICY_USER.findall(content)}
        if len(content) > POLICY_LIMIT or any(uid > UINT32_MAX for uid in uids) or _render(uids) != content:
            raise RuntimeError("unrecognized Plasma policy file")
        return content, uids

    @staticmethod
    def _publish(directory: int, previous: bytes | None, content: bytes) -> None:
        if len(content) > POLICY_LIMIT:
            raise RuntimeError("Plasma policy exceeds its size limit")
        temporary = f".limits-{secrets.token_hex(12)}"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=directory)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fchmod(stream.fileno(), 0o644)
                os.fsync(stream.fileno())
            if PlasmaPolicy._read(directory)[0] != previous:
                raise RuntimeError("Plasma policy changed before replacement")
            os.replace(temporary, POLICY_PATH.name, src_dir_fd=directory, dst_dir_fd=directory)
            temporary = None
            os.fsync(directory)
            if PlasmaPolicy._read(directory)[0] != content:
                raise RuntimeError("Plasma policy replacement could not be verified")
        finally:
            if temporary is not None:
                os.unlink(temporary, dir_fd=directory)

    def _reload(self) -> None:
        self._connection.call_sync(
            BUS_NAME, "/org/freedesktop/DBus", BUS_NAME, "ReloadConfig", None,
            GLib.VariantType.new("()"), Gio.DBusCallFlags.NO_AUTO_START, RELOAD_TIMEOUT_MS, None,
        )

    def _ensure_loaded(self, content: bytes | None) -> None:
        if content != self._loaded:
            # If the reply is lost, neither the old nor the new rules are confirmed.
            self._loaded = _UNCONFIRMED
            self._reload()
            self._loaded = content

    def owned_uids(self) -> set[int]:
        with self._directory() as directory:
            content, uids = self._read(directory)
            self._ensure_loaded(content)
            return uids

    def set_enabled(self, uid: int, enabled: bool) -> None:
        if type(uid) is not int or not 1000 <= uid <= UINT32_MAX or type(enabled) is not bool:
            raise ValueError("invalid Plasma policy change")
        with self._directory() as directory:
            previous, uids = self._read(directory)
            if enabled:
                uids.add(uid)
            else:
                uids.discard(uid)
            content = _render(uids) if previous is not None or enabled else None
            if content != previous:
                self._publish(directory, previous, content)
            self._ensure_loaded(content)
