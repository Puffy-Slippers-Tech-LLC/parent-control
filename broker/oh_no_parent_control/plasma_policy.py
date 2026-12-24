"""Broker-owned system-bus rules for children using Plasma."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import threading
from time import monotonic, time_ns

from gi.repository import Gio, GLib

from .config import UINT32_MAX
from .desktops import desktop_pairing
from .extension_manager import ChildExtensionSessionLost
from .plasma_lock import PlasmaSessionMismatch, verified_compositor

POLICY_PATH = Path("/run/oh-no-parent-control-plasma/limits.conf")
POLICY_OWNER = 0
POLICY_LIMIT = 1024 * 1024
SELINUX_ENFORCE = Path("/sys/fs/selinux/enforce")
FEDORA_SELINUX_POLICY = Path("/usr/share/oh-no-parent-control/pam/onpc-ssh-accounts.cil")
# KWin loads system.kdeglobals before kdeglobals and kscreenlockerrc.
# KConfig tracks localized values separately. [] matches every locale.
LOCKER_NAME = "system.kdeglobals"
LOCKER_CONFIG = (b"# Managed by Oh No! Parent Control\n[Daemon]\n"
                 b"Lock[$i]=true\nRequirePassword[$i]=true\nLockGrace[$i]=0\n"
                 b"Lock[][$i]=true\nRequirePassword[][$i]=true\nLockGrace[][$i]=0\n")
RELOAD_TIMEOUT_MS = 3000
LOGIN_NAME = "org.freedesktop.login1"
BUS_NAME = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"
LOCKER_NAME_ON_BUS = "org.kde.screensaver"
LOCKER_STARTUP_SECONDS = 30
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


def policy_uids(content: bytes) -> set[int]:
    """Return the UIDs in canonical broker-written bus policy."""
    if len(content) > POLICY_LIMIT:
        raise RuntimeError("unrecognized Plasma policy file")
    uids = {int(uid) for uid in POLICY_USER.findall(content)}
    if any(uid > UINT32_MAX for uid in uids) or _render(uids) != content:
        raise RuntimeError("unrecognized Plasma policy file")
    return uids


def _verify_runtime_label(descriptor: int, name: str) -> None:
    # The RPM owns the labeling rule. An active but permissive SELinux
    # installation must also be safe when enforcement resumes.
    if not SELINUX_ENFORCE.exists() or not FEDORA_SELINUX_POLICY.exists():
        return
    try:
        context = os.getxattr(descriptor, "security.selinux").split(b":", 3)
    except OSError as error:
        raise RuntimeError(f"Plasma SELinux label could not be read for {name}") from error
    if len(context) < 3 or context[2] != b"system_dbusd_var_run_t":
        raise RuntimeError(f"unexpected Plasma SELinux label for {name}")


class PlasmaPolicy:
    """Publish canonical policy before waiting for activation on the system bus.

    The broker serializes all calls. The file records the requested state even
    across lost reload replies. A new instance confirms it again before use.
    """

    def __init__(self, connection, *, sessions=None, transport=None):
        self._connection = connection
        self._loaded = None
        self._sessions = sessions
        self._transport = transport
        self._configured_lockers = {}
        self._protected_before_login = {}

    @contextmanager
    def _directory(self):
        descriptor = os.open(POLICY_PATH.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            metadata = os.fstat(descriptor)
            if metadata.st_uid != POLICY_OWNER or stat.S_IMODE(metadata.st_mode) != 0o755:
                raise RuntimeError("unsafe Plasma policy directory")
            _verify_runtime_label(descriptor, POLICY_PATH.parent.name)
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
            _verify_runtime_label(stream.fileno(), POLICY_PATH.name)
            content = stream.read(POLICY_LIMIT + 1)
        return content, policy_uids(content)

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
                _verify_runtime_label(stream.fileno(), POLICY_PATH.name)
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
            BUS_NAME, BUS_PATH, BUS_NAME, "ReloadConfig", None,
            GLib.VariantType.new("()"), Gio.DBusCallFlags.NO_AUTO_START, RELOAD_TIMEOUT_MS, None,
        )

    @staticmethod
    def _locker_file(directory: int) -> int | None:
        try:
            descriptor = os.open(LOCKER_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                                 dir_fd=directory)
        except FileNotFoundError:
            return None
        try:
            metadata = os.fstat(descriptor)
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_uid != POLICY_OWNER
                    or stat.S_IMODE(metadata.st_mode) not in {0o600, 0o640}):
                raise RuntimeError("unrecognized Plasma locker policy file")
            _verify_runtime_label(descriptor, LOCKER_NAME)
            if os.read(descriptor, len(LOCKER_CONFIG) + 1) != LOCKER_CONFIG:
                raise RuntimeError("unrecognized Plasma locker policy file")
        except BaseException:
            os.close(descriptor)
            raise
        return descriptor

    @staticmethod
    def _locker_acl(descriptor: int, *command: str) -> str:
        result = subprocess.run(
            (*command, f"/proc/self/fd/{descriptor}"), pass_fds=(descriptor,), stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env={"LC_ALL": "C"}, encoding="ascii", check=True, timeout=3,
        )
        return result.stdout.strip()

    def _sync_locker_config(self, directory: int, uids: set[int], content: bytes | None) -> None:
        descriptor = self._locker_file(directory)
        created = descriptor is None
        if descriptor is None:
            if not uids:
                return
            descriptor = os.open(".", os.O_RDWR | os.O_TMPFILE | os.O_CLOEXEC, 0o600, dir_fd=directory)
        try:
            if created:
                _verify_runtime_label(descriptor, LOCKER_NAME)
                with os.fdopen(descriptor, "wb", closefd=False) as stream:
                    stream.write(LOCKER_CONFIG)
            entries = ["user::rw-", *(f"user:{uid}:r--" for uid in sorted(uids)), "group::---"]
            if uids:
                entries.append("mask::r--")
            entries.append("other::---")
            read_acl = ("/usr/bin/getfacl", "--omit-header", "--numeric")
            expected = "\n".join(entries)
            current = self._locker_acl(descriptor, *read_acl)
            changed = current != expected
            if changed:
                self._configured_lockers.clear()
                # Changing another child's access need not invalidate a login
                # that retained read access throughout the change.
                previous = set(current.splitlines())
                self._protected_before_login = {
                    uid: since for uid, since in self._protected_before_login.items()
                    if uid in uids and f"user:{uid}:r--" in previous
                }
                self._locker_acl(descriptor, "/usr/bin/setfacl", "--set", ",".join(entries))
                if self._locker_acl(descriptor, *read_acl) != expected:
                    raise RuntimeError("Plasma locker policy access could not be verified")
            # KConfig caches even unreadable globals by path and millisecond
            # mtime. ACL changes only affect ctime. Invalidate the cache before
            # reload, including a retry interrupted just after setfacl.
            if changed or content != self._loaded:
                if not created:
                    info = os.fstat(descriptor)
                    mtime = max(time_ns(), info.st_mtime_ns + 1_000_000)
                    os.utime(descriptor, ns=(info.st_atime_ns, mtime))
                os.fsync(descriptor)
            if created:
                # Publish the prepared inode with its only name. Following
                # the procfs link works without CAP_DAC_READ_SEARCH.
                os.link(f"/proc/self/fd/{descriptor}", LOCKER_NAME, dst_dir_fd=directory, follow_symlinks=True)
                os.fsync(directory)
        finally:
            os.close(descriptor)

    def _configure_live_locker(self, uid: int, enabled: bool) -> None:
        if self._sessions is None:
            return
        sessions = [session for session in self._sessions.for_user(uid, timeout_seconds=3)
                    if not session.remote and session.state in {"online", "active"} and
                    (pairing := desktop_pairing(session.service, session.desktop, session.kind)) is not None
                    and pairing.protects_logind]
        previous = self._configured_lockers.pop(uid, None)
        if not sessions:
            if enabled:
                # Fresh SDDM entry installs both protections before pam_systemd
                # registers the desktop. KWin reads the protected file at startup.
                self._protected_before_login.setdefault(uid, monotonic())
            return
        session, = sessions
        configured = (session.path, session.started_monotonic, enabled)
        if configured != previous:
            try:
                self._reload_locker(session, enabled)
            except (ChildExtensionSessionLost, PlasmaSessionMismatch, ProcessLookupError,
                    FileNotFoundError, GLib.Error) as error:
                missing = isinstance(error, ChildExtensionSessionLost)
                if isinstance(error, GLib.Error):
                    domain = Gio.dbus_error_quark()
                    missing = error.matches(domain, Gio.DBusError.NAME_HAS_NO_OWNER)
                    if not (missing or error.matches(domain, Gio.DBusError.SERVICE_UNKNOWN)
                            or error.matches(domain, Gio.DBusError.NO_REPLY)
                            or error.matches(domain, Gio.DBusError.UNKNOWN_OBJECT)
                            or Gio.DBusError.get_remote_error(error) == f"{LOGIN_NAME}.NoSuchSession"):
                        raise
                # A pending reload stays uncached for the next policy pass.
                protected = self._protected_before_login.get(uid)
                started = session.started_monotonic / 1_000_000
                if (missing and enabled and not session.locked and protected is not None and protected < started
                        and 0 <= monotonic() - started < LOCKER_STARTUP_SECONDS):
                    return
                # Losing the bus owner, process or session object does not
                # prove logout. Check the desktop independently with logind.
                current = self._sessions.find(session.path, timeout_seconds=3)
                if current is not None and current.state != "closing":
                    raise
                return
        self._configured_lockers[uid] = configured

    def _reload_locker(self, session, enabled: bool) -> None:
        uid = session.uid
        endpoint = self._transport.session_bus_endpoint(uid)
        if endpoint is None:
            raise ChildExtensionSessionLost("Plasma session bus is unavailable for locker configuration")
        with self._transport.live_child_bus(endpoint, 3, cancelled=threading.Event()) as (bus, remaining):
            def call(destination, path, interface, method, parameters, signature):
                return bus.call_sync(destination, path, interface, method, parameters,
                                     GLib.VariantType.new(signature), Gio.DBusCallFlags.NO_AUTO_START,
                                     max(1, int(remaining() * 1000)), None).unpack()

            owner, = call(BUS_NAME, BUS_PATH, BUS_NAME, "GetNameOwner",
                          GLib.Variant("(s)", (LOCKER_NAME_ON_BUS,)), "(s)")
            self._protected_before_login.pop(uid, None)
            if not Gio.dbus_is_unique_name(owner):
                raise RuntimeError("invalid Plasma locker bus owner")
            pid, = call(BUS_NAME, BUS_PATH, BUS_NAME, "GetConnectionUnixProcessID",
                        GLib.Variant("(s)", (owner,)), "(u)")
            with verified_compositor(pid, uid, POLICY_PATH.parent if enabled else None):
                verified = self._sessions.verify_plasma_compositor(session, pid, timeout_seconds=remaining())
                call(owner, "/ScreenSaver", LOCKER_NAME_ON_BUS, "configure", None, "()")
            if enabled and verified.locked:
                # End any grace period established under the old policy.
                self._sessions.lock(verified.session_id, timeout_seconds=remaining())

    def _ensure_loaded(self, content: bytes | None) -> None:
        if content != self._loaded:
            # If the reply is lost, neither the old nor the new rules are confirmed.
            self._loaded = _UNCONFIRMED
            self._reload()
            self._loaded = content

    def owned_uids(self) -> set[int]:
        with self._directory() as directory:
            content, uids = self._read(directory)
            self._sync_locker_config(directory, uids, content)
            self._ensure_loaded(content)
            return uids

    def remove(self) -> None:
        """Retire the owned rules and confirm the bus has stopped enforcing them."""
        with self._directory() as directory:
            content, _uids = self._read(directory)
            locker = self._locker_file(directory)
            if locker is not None:
                os.close(locker)
                os.unlink(LOCKER_NAME, dir_fd=directory)
            if content is not None:
                os.unlink(POLICY_PATH.name, dir_fd=directory)
            os.fsync(directory)
            # A previous attempt may already have removed the file without
            # confirming that the bus reloaded.
            self._loaded = _UNCONFIRMED
            self._ensure_loaded(None)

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
            self._sync_locker_config(directory, uids, content)
            if content != previous:
                self._publish(directory, previous, content)
            self._ensure_loaded(content)
        self._configure_live_locker(uid, enabled)
