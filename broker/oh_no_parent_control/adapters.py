"""GIO adapters for Polkit, AccountsService, and caller identity."""

from __future__ import annotations

import json
from common.oh_no_parent_control_ui.diagnostic_events import get_logger, error_code
import math
import os
import pwd
import re
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from .core import (
    AccessDenied, AccountMissing, BackendFailure, GrantAccountChanged, NativeBridgeScheduleChanged,
    NativeGrantRefused, NativeTimerUnexpired, SessionOwnerChanged, SessionState, UserAccount, check_entry_effect,
)
from .desktops import desktop_pairing, login_manager
from .execution_policy import ExecutionPolicyError, native_confirmation_inputs
from .plasma_lock import PlasmaSessionMismatch, native_lock_active, owns_seat_device

DBUS_NAME = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"
DBUS_INTERFACE = "org.freedesktop.DBus"
BROKER_NAME = "com.puffyslippers.OhNoParentControl1"
ACCOUNTS_NAME = "org.freedesktop.Accounts"
ACCOUNTS_PATH = "/org/freedesktop/Accounts"
ACCOUNTS_INTERFACE = "org.freedesktop.Accounts"
ACCOUNTS_USER_INTERFACE = ACCOUNTS_INTERFACE + ".User"
# The display manager's saved desktop choice. Each has a Set<name> method.
SAVED_SESSION_PROPERTIES = ("Session", "XSession", "SessionType")
NONINTERACTIVE_SHELLS = frozenset({"", "/bin/false", "/usr/bin/false",
                                  "/sbin/nologin", "/usr/sbin/nologin",
                                  "/usr/libexec/oh-no-parent-control-nologin"})
# systemd reserves this inclusive range for transient display-manager identities:
# https://systemd.io/UIDS-GIDS/#special-systemd-uid-ranges
# They are not persistent accounts eligible for child or approver discovery.
GREETER_UIDS = range(60578, 60706)
PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"
SESSION_LIMITS_INTERFACE = "com.endlessm.ParentalControls.SessionLimits"
APP_FILTER_INTERFACE = "com.endlessm.ParentalControls.AppFilter"
TIMER_NAME = "org.freedesktop.MalcontentTimer1"
TIMER_PATH = "/org/freedesktop/MalcontentTimer1"
TIMER_PARENT_INTERFACE = "org.freedesktop.MalcontentTimer1.Parent"
LOGIN_NAME = "org.freedesktop.login1"
LOGIN_PATH = "/org/freedesktop/login1"
LOGIN_MANAGER_INTERFACE = "org.freedesktop.login1.Manager"
LOGIN_SESSION_INTERFACE = "org.freedesktop.login1.Session"
LOGIN_USER_INTERFACE = "org.freedesktop.login1.User"
LOGIN_SESSION_STATES = frozenset({"opening", "online", "active", "closing"})
LOGIN_SESSION_PATH = re.compile(r"/org/freedesktop/login1/session/[A-Za-z0-9_]+")
SYSTEMD_NAME = "org.freedesktop.systemd1"
SYSTEMD_PATH = "/org/freedesktop/systemd1"
SYSTEMD_MANAGER_INTERFACE = "org.freedesktop.systemd1.Manager"
SESSION_SCOPE_ID = re.compile(r"^[A-Za-z0-9]+$")
RUNTIME_MAX_USEC_INFINITY = (1 << 64) - 1
CALL_TIMEOUT_MS = 30_000
USAGE_HELPER = "/usr/libexec/oh-no-parent-control-query-usage"
MAX_USAGE_HELPER_OUTPUT_BYTES = 8 * 1024 * 1024
# Private exit statuses emitted by the fixed query helper. Keep the public
# backend-unavailable failure while retaining its reviewed cause in diagnostics.
USAGE_HELPER_ERROR_CATEGORIES = {
    75: "busy", 76: "no-reply", 77: "no-owner", 78: "service-unknown",
    79: "timeout", 80: "access-denied", 81: "invalid-argument",
    82: "failed", 83: "disconnected",
}
LOG = get_logger("adapters")


class TimerUsageError(RuntimeError):
    """A redacted failure from the identity-scoped usage query helper."""

    def __init__(self, category: str):
        super().__init__(f"timer usage query failed ({category})")
        self.category = category


def _accounts_icon_file(value) -> str:
    if not isinstance(value, str) or not value.startswith("/") or "\0" in value:
        return ""
    return value


def _call(connection, name, path, interface, method, parameters, reply_type,
          timeout=CALL_TIMEOUT_MS):
    return connection.call_sync(
        name, path, interface, method, parameters,
        GLib.VariantType.new(reply_type), Gio.DBusCallFlags.NONE, timeout, None,
    )


def name_has_owner(connection, name: str, *, timeout_ms=CALL_TIMEOUT_MS) -> bool:
    """Check ownership without activating a service or treating a failed read as absence."""
    return _call(connection, DBUS_NAME, DBUS_PATH, DBUS_INTERFACE,
                 "NameHasOwner", GLib.Variant("(s)", (name,)), "(b)", timeout_ms).unpack()[0]


def _bounded_deadline(timeout_seconds: float) -> float:
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise TimeoutError("no time remaining for backend call")
    return time.monotonic() + min(timeout_seconds, CALL_TIMEOUT_MS / 1000)


def _session_gone(error) -> bool:
    """Whether logind reports that it no longer has the session."""
    return Gio.dbus_error_get_remote_error(error) in {
        "org.freedesktop.DBus.Error.UnknownObject", "org.freedesktop.login1.NoSuchSession",
    }


def _read_login_display(read, user_path):
    display, = read(
        LOGIN_NAME, user_path, PROPERTIES_INTERFACE, "Get",
        GLib.Variant("(ss)", (LOGIN_USER_INTERFACE, "Display")), "(v)",
    )
    return display


def _resolve_login_session(read, sender, *, before_display=None):
    """Resolve the sender's PID or its user manager's primary display."""
    pid, = read(DBUS_NAME, DBUS_PATH, DBUS_INTERFACE, "GetConnectionUnixProcessID",
                GLib.Variant("(s)", (sender,)), "(u)")
    return _session_for_pid(read, pid, before_display=before_display)


def _session_for_pid(read, pid, *, before_display=None):
    parameters = GLib.Variant("(u)", (pid,))
    try:
        path, = read(LOGIN_NAME, LOGIN_PATH, LOGIN_MANAGER_INTERFACE,
                     "GetSessionByPID", parameters, "(o)")
        return path, None
    except GLib.Error as error:
        if Gio.dbus_error_get_remote_error(error) != "org.freedesktop.login1.NoSessionForPID":
            raise

    # User services such as the kiosk and GNOME session apps can run outside
    # a session scope. The process's user manager identifies its display.
    try:
        user_path, = read(LOGIN_NAME, LOGIN_PATH, LOGIN_MANAGER_INTERFACE,
                          "GetUserByPID", parameters, "(o)")
    except GLib.Error as error:
        if Gio.dbus_error_get_remote_error(error) == "org.freedesktop.login1.NoUserForPID":
            return None, None
        raise

    if before_display is not None:
        before_display(user_path)
    display = _read_login_display(read, user_path)
    session_id, path = display
    return (path if session_id else None), display


class LogindSessions:
    def __init__(self, connection, name=LOGIN_NAME):
        self.connection = connection
        self._name = name

    def _call(self, deadline, name, path, interface, method, parameters, reply_type):
        timeout_ms = int((deadline - time.monotonic()) * 1000)
        if timeout_ms <= 0:
            raise TimeoutError("logind operation timed out")
        reply = _call(self.connection, self._name if name == LOGIN_NAME else name, path, interface, method,
                      parameters, reply_type, timeout=timeout_ms)
        if time.monotonic() >= deadline:
            raise TimeoutError("logind operation timed out")
        return reply

    def _owner(self, timeout_seconds):
        return self._owner_before(_bounded_deadline(timeout_seconds))

    def _owner_before(self, deadline):
        owner, = self._call(
            deadline, DBUS_NAME, DBUS_PATH, DBUS_INTERFACE,
            "GetNameOwner", GLib.Variant("(s)", (LOGIN_NAME,)), "(s)",
        ).unpack()
        return owner

    def pin(self, *, timeout_seconds):
        return LogindSessions(self.connection, self._owner(timeout_seconds))

    def verify_owner(self, *, timeout_seconds):
        if self._owner(timeout_seconds) != self._name:
            raise SessionOwnerChanged("logind owner changed")

    def resolve(self, sender: str, *, timeout_seconds: float = 5.0) -> SessionState | None:
        deadline = _bounded_deadline(timeout_seconds)

        def read(*args):
            return self._call(deadline, *args).unpack()

        path, display = _resolve_login_session(read, sender)
        if path is None:
            return None
        session = self._get(path, deadline)
        if display is not None and session.session_id != display[0]:
            raise RuntimeError("logind display session changed")
        return session

    def get(self, path: str, *, timeout_seconds: float) -> SessionState:
        return self._get(path, _bounded_deadline(timeout_seconds))

    def find(self, path: str, *, timeout_seconds: float) -> SessionState | None:
        return self._find(path, _bounded_deadline(timeout_seconds))

    def _find(self, path, deadline):
        try:
            return self._get(path, deadline)
        except GLib.Error as error:
            if _session_gone(error):
                return None
            raise

    def _signed_out(self, path, deadline):
        """Whether a listed login is closing or has ended since the listing."""
        try:
            session, _seat = self._read_session(path, deadline)
        except GLib.Error as error:
            if _session_gone(error):
                return True
            raise
        return session.state == "closing"

    def locker_session(self, uid: int, pid: int, *, timeout_seconds: float) -> SessionState:
        """Bind the direct PAM peer to a currently locked Plasma desktop."""
        if type(uid) is not int or not 0 < uid < 2**32 or type(pid) is not int or not 1 < pid < 2**31:
            raise ValueError("invalid Plasma locker peer")
        deadline = _bounded_deadline(timeout_seconds)

        def read(*args):
            return self._call(deadline, *args).unpack()

        path, display = _session_for_pid(read, pid)
        if path is None:
            raise RuntimeError("Plasma locker has no desktop session")
        session = self._get(path, deadline, locker_pid=pid)
        if (session.uid != uid or session.state != "active" or not session.active or not session.locked
                or (display is not None and session.session_id != display[0])):
            raise RuntimeError("Plasma locker session could not be verified")
        return session

    def _get(self, path, deadline, *, locker_pid=None):
        session, seat = self._read_session(path, deadline)
        pairing = desktop_pairing(session.service, session.desktop, session.kind)
        plasma = pairing is not None and pairing.protects_logind
        if not plasma and locker_pid is None:
            return session
        locked = False
        if plasma and seat and not session.remote and session.state in {"active", "online"}:
            try:
                locked = native_lock_active(
                    session.uid, deadline,
                    lambda pid: self._plasma_compositor_matches(session, seat, pid, deadline),
                    locker_pid=locker_pid,
                )
            except (GLib.Error, OSError):
                # Missing positive evidence means the session continues to
                # count as unlocked and cannot confirm an expiry lock.
                pass
        return replace(session, locked=locked)

    def _plasma_compositor_matches(self, session, seat, pid, deadline):
        owner = self._owner_before(deadline)
        if self._name not in {LOGIN_NAME, owner}:
            return False
        observed = LogindSessions(self.connection, owner)

        def read(*args):
            return observed._call(deadline, *args).unpack()

        path, display = _session_for_pid(read, pid)
        if path != session.path or (display is not None and display[0] != session.session_id):
            return False
        if display is not None:
            # Plasma's systemd user service can run outside the login scope.
            # In that case require exactly one login of this UID on the seat
            # before accepting the user manager's display association. A
            # signed-out login can stay listed as closing while a leftover
            # process exits. Ignore it, as counting and policy reload do.
            entries, = read(LOGIN_NAME, LOGIN_PATH, LOGIN_MANAGER_INTERFACE,
                            "ListSessions", None, "(a(susso))")
            logins = [(sid, listed_path) for sid, uid, _, listed_seat, listed_path in entries
                      if uid == session.uid and listed_seat == seat]
            selected = (session.session_id, session.path)
            if selected not in logins:
                return False
            logins.remove(selected)
            if not all(observed._signed_out(listed_path, deadline) for _sid, listed_path in logins):
                return False
        logind_pid, = read(DBUS_NAME, DBUS_PATH, DBUS_INTERFACE, "GetConnectionUnixProcessID",
                            GLib.Variant("(s)", (owner,)), "(u)")
        if not owns_seat_device(pid, logind_pid, seat, deadline):
            return False
        current, current_seat = observed._read_session(session.path, deadline)
        return (current_seat == seat and self._owner_before(deadline) == owner
                and replace(current, locked=session.locked, idle=session.idle,
                            idle_since_monotonic=session.idle_since_monotonic) == session)

    def verify_plasma_compositor(self, session, pid, *, timeout_seconds) -> SessionState:
        deadline = _bounded_deadline(timeout_seconds)
        candidate, seat = self._read_session(session.path, deadline)
        candidate_seat = seat
        original_foreground = session.state, session.active
        for allow_original in (True, False):
            foreground = candidate.state, candidate.active
            switched = {original_foreground, foreground} == {
                ("active", True), ("online", False),
            }
            if (not seat or candidate_seat != seat
                    or not (switched or (allow_original and foreground == original_foreground))):
                break
            if replace(candidate, active=session.active, state=session.state, locked=session.locked,
                       idle=session.idle, idle_since_monotonic=session.idle_since_monotonic) != session:
                break

            # The reload caller pins KWin. Confirm the same desktop and
            # foreground state after observing its native lock.
            locked = native_lock_active(candidate.uid, deadline, lambda peer_pid: peer_pid == pid)
            if self._plasma_compositor_matches(candidate, seat, pid, deadline):
                return replace(candidate, locked=locked)
            if switched:
                break
            candidate, candidate_seat = self._read_session(session.path, deadline)
        raise PlasmaSessionMismatch("Plasma locker does not belong to the selected desktop")

    def _read_session(self, path, deadline):
        if type(path) is not str or not LOGIN_SESSION_PATH.fullmatch(path):
            raise ValueError("invalid logind session path")
        observed_at_epoch = time.time()
        properties = self._call(
            deadline, LOGIN_NAME, path, PROPERTIES_INTERFACE, "GetAll",
            GLib.Variant("(s)", (LOGIN_SESSION_INTERFACE,)), "(a{sv})",
        ).get_child_value(0)

        required = object()

        def get(name, signature, default=required):
            value = properties.lookup_value(name, GLib.VariantType.new(signature))
            if value is None:
                if default is not required:
                    return default
                raise RuntimeError("invalid logind session properties")
            return value.unpack()

        session_id = get("Id", "s")
        uid, _user_path = get("User", "(uo)")
        state = get("State", "s")
        kind = get("Type", "s")
        started_monotonic = get("TimestampMonotonic", "t")
        if (not SESSION_SCOPE_ID.fullmatch(session_id) or state not in LOGIN_SESSION_STATES
                or not kind or not started_monotonic):
            raise RuntimeError("invalid logind session properties")
        session = SessionState(
            path=path, session_id=session_id, uid=uid,
            remote=get("Remote", "b"), active=get("Active", "b"), locked=get("LockedHint", "b"),
            state=state, kind=kind, started_monotonic=started_monotonic,
            # Greeter, lock-screen and manager sessions sign nobody in.
            service=get("Service", "s", "") if get("Class", "s", "") == "user" else "",
            desktop=get("Desktop", "s", ""),
            idle=get("IdleHint", "b", None),
            idle_since_monotonic=get("IdleSinceHintMonotonic", "t", 0),
            observed_at_epoch=observed_at_epoch,
        )
        seat, _seat_path = get("Seat", "(so)", ("", "/"))
        return session, seat

    def for_user(self, uid: int | None, *, timeout_seconds: float,
                 skip_vanished: bool = False) -> tuple[SessionState, ...]:
        """Return the user's sessions, or every session for None.

        Every caller acts on one complete listing. A sign-out that finishes
        while it is read restarts the listing once. Only a best-effort watch
        may skip the session that ended instead.
        """
        return self._list_sessions(uid, _bounded_deadline(timeout_seconds), skip_vanished)

    def _list_sessions(self, uid, deadline, skip_vanished, *, retried=False):
        entries, = self._call(deadline, LOGIN_NAME, LOGIN_PATH, LOGIN_MANAGER_INTERFACE,
                              "ListSessions", None, "(a(susso))").unpack()
        sessions = []
        seen_ids = set()
        for session_id, listed_uid, _user, _seat, path in entries:
            if uid is not None and listed_uid != uid:
                continue
            session = self._get(path, deadline) if retried else self._find(path, deadline)
            if session is None:
                if not skip_vanished:
                    # Discard the prefix. The second listing is strict and has
                    # only the time left from the first one.
                    LOG.info("adapters.session-listing-retry")
                    return self._list_sessions(uid, deadline, False, retried=True)
                continue
            if session.uid != listed_uid or session.session_id != session_id or session_id in seen_ids:
                raise RuntimeError("logind session listing changed")
            sessions.append(session)
            seen_ids.add(session_id)
        return tuple(sessions)

    def lock(self, session_id: str, *, timeout_seconds: float) -> None:
        if type(session_id) is not str or not SESSION_SCOPE_ID.fullmatch(session_id):
            raise ValueError("invalid logind session ID")
        self._call(_bounded_deadline(timeout_seconds), LOGIN_NAME, LOGIN_PATH,
                   LOGIN_MANAGER_INTERFACE, "LockSession", GLib.Variant("(s)", (session_id,)), "()")

    def set_idle_hint(self, path: str, idle: bool, *, timeout_seconds: float) -> None:
        """Set the session's idle hint, which root may do for any session."""
        if type(path) is not str or not LOGIN_SESSION_PATH.fullmatch(path) or type(idle) is not bool:
            raise ValueError("invalid logind idle hint")
        self._call(_bounded_deadline(timeout_seconds), LOGIN_NAME, path,
                   LOGIN_SESSION_INTERFACE, "SetIdleHint", GLib.Variant("(b)", (idle,)), "()")

    def _preparing(self, name, deadline):
        value, = self._call(deadline, LOGIN_NAME, LOGIN_PATH, PROPERTIES_INTERFACE, "Get",
                            GLib.Variant("(ss)", (LOGIN_MANAGER_INTERFACE, name)), "(v)").unpack()
        if type(value) is not bool:
            raise RuntimeError("invalid logind sleep state")
        return value

    def preparing_for_shutdown(self, *, timeout_seconds: float) -> bool:
        return self._preparing("PreparingForShutdown", _bounded_deadline(timeout_seconds))

    def preparing_for_sleep_or_shutdown(self, *, timeout_seconds: float) -> bool:
        """Return whether the computer is about to sleep or shut down, until it has resumed."""
        deadline = _bounded_deadline(timeout_seconds)
        return self._preparing("PreparingForSleep", deadline) or self._preparing("PreparingForShutdown", deadline)

    def delay_sleep_and_shutdown(self, *, timeout_seconds: float):
        """Delay sleep and shutdown until the returned file is closed, or for logind's maximum delay."""
        deadline = _bounded_deadline(timeout_seconds)
        reply, descriptors = self.connection.call_with_unix_fd_list_sync(
            self._name, LOGIN_PATH, LOGIN_MANAGER_INTERFACE, "Inhibit",
            GLib.Variant("(ssss)", ("shutdown:sleep", "Oh No Parent Control", "Saving screen time", "delay")),
            GLib.VariantType.new("(h)"), Gio.DBusCallFlags.NONE,
            max(1, int((deadline - time.monotonic()) * 1000)), None, None,
        )
        index, = reply.unpack()
        # The list keeps its own copy, which closes with the list.
        return open(descriptors.get(index), "rb", buffering=0)

    def send_session_action(self, session: SessionState, method: str) -> None:
        if not self._name.startswith(":") or not LOGIN_SESSION_PATH.fullmatch(session.path):
            raise ValueError("invalid pinned session")
        if method not in {"Lock", "Terminate", "Kill"}:
            raise ValueError("invalid session action")
        parameters = None
        if method == "Terminate":
            # logind's own Terminate also sends SIGHUP, which SDDM takes for a
            # failed sign-in, leaving a black screen.
            method, parameters = "Kill", GLib.Variant("(si)", ("leader", signal.SIGTERM))
        elif method == "Kill":
            parameters = GLib.Variant("(si)", ("all", signal.SIGKILL))
        # Independent calls leave the common deadline and completion checks
        # with the broker. A session that vanishes cannot delay other targets.
        self.connection.call(
            self._name, session.path, LOGIN_SESSION_INTERFACE, method, parameters,
            GLib.VariantType.new("()"), Gio.DBusCallFlags.NO_AUTO_START,
            CALL_TIMEOUT_MS, None, None,
        )


class CallerCredentials:
    def __init__(self, connection):
        self.connection = connection

    def uid(self, sender: str) -> int:
        reply = _call(
            self.connection, DBUS_NAME, DBUS_PATH, DBUS_INTERFACE,
            "GetConnectionUnixUser", GLib.Variant("(s)", (sender,)), "(u)",
        )
        return reply.unpack()[0]

    def alive(self, sender: str) -> bool:
        try:
            return name_has_owner(self.connection, sender)
        except GLib.Error as error:
            LOG.warning("adapters.001", error_type=error_code(error))
            return False


class AccountsService:
    def __init__(self, connection, execution_policy=None, preferences=None, *, snap_policy=None):
        self.connection = connection
        self._execution_policy = execution_policy
        self._snap_policy = snap_policy
        self._preferences = preferences
        self._execution_policy_lock = threading.RLock()
        self._grant_mutation_account: ContextVar[tuple[int, str] | None] = ContextVar(
            "grant_mutation_account", default=None,
        )
        self._grant_extension_guard: ContextVar[tuple[int | None, tuple[int, int] | None, bool, bool]] = ContextVar(
            "grant_extension_guard", default=(None, None, False, False),
        )

    @contextmanager
    def bind_grant_mutations(self, uid: int, username: str, *, publication_deadline: int | None = None,
                             expected_extension: tuple[int, int] | None = None,
                             require_active_extension: bool = False, require_enabled_limits: bool = False):
        token = self._grant_mutation_account.set((uid, username))
        guard_token = self._grant_extension_guard.set((
            publication_deadline, expected_extension, require_active_extension, require_enabled_limits,
        ))
        try:
            yield
        finally:
            self._grant_extension_guard.reset(guard_token)
            self._grant_mutation_account.reset(token)

    def _call(self, path, interface, method, parameters, reply_type, *,
              deadline=None, wall_deadline=None, timeout=CALL_TIMEOUT_MS):
        if deadline is not None:
            timeout = min(timeout, int((deadline - time.monotonic()) * 1000))
        if wall_deadline is not None:
            timeout = min(timeout, int((wall_deadline - time.time()) * 1000))
        if timeout <= 0:
            raise TimeoutError("AccountsService operation timed out")
        reply = _call(self.connection, ACCOUNTS_NAME, path, interface, method,
                      parameters, reply_type, timeout=timeout)
        if ((deadline is not None and time.monotonic() >= deadline) or
                (wall_deadline is not None and time.time() >= wall_deadline)):
            raise TimeoutError("AccountsService operation timed out")
        return reply

    def _user_path(self, uid: int, *, deadline: float | None = None) -> str:
        try:
            reply = self._call(
                ACCOUNTS_PATH, ACCOUNTS_INTERFACE,
                "FindUserById", GLib.Variant("(x)", (uid,)), "(o)",
                deadline=deadline,
            )
        except GLib.Error as error:
            # FindUserById documents this reply specifically for an absent
            # UID. A failure reading properties on the object is different.
            if Gio.dbus_error_get_remote_error(error) == "org.freedesktop.Accounts.Error.Failed":
                raise AccountMissing("account does not exist") from error
            raise
        path = reply.unpack()[0]
        if path != f"/org/freedesktop/Accounts/User{uid}":
            LOG.error("adapters.account-object-mismatch", stage="find-user")
            self._log_account_object_context(uid, path, deadline=deadline)
            raise RuntimeError("AccountsService returned an unexpected user object")
        return path

    def _log_account_object_context(self, requested_uid: int, path: str, *,
                                    deadline: float | None = None) -> None:
        """Observe rejected identity metadata without changing its rejection.

        The additional read has a one-second budget and cannot replace the
        original failure. Only equality results, shape and a fixed role survive.
        """
        shape = "uid-path" if re.fullmatch(r"/org/freedesktop/Accounts/User[0-9]+", path) else "other"
        requested_match = object_match = role = "unknown"
        try:
            properties = self._call(
                path, PROPERTIES_INTERFACE,
                "GetAll", GLib.Variant("(s)", (ACCOUNTS_INTERFACE + ".User",)),
                "(a{sv})", deadline=deadline, timeout=1000,
            ).unpack()[0]
            observed_uid = properties.get("Uid")
            if type(observed_uid) is int and 0 <= observed_uid <= (1 << 32) - 1:
                requested_match = "match" if observed_uid == requested_uid else "mismatch"
                object_match = "match" if path == f"/org/freedesktop/Accounts/User{observed_uid}" else "mismatch"
            name = properties.get("UserName")
            if type(name) is str:
                role = "display-manager-greeter" if name == "gdm-greeter" else "other"
        except Exception:
            # Read failure says nothing about the rejected object's identity.
            pass
        LOG.error("adapters.account-object-context", object_shape=shape,
                  requested_uid_match=requested_match, object_uid_match=object_match,
                  account_role=role)

    def _get(self, uid: int, interface: str, prop: str, *, deadline: float | None = None,
             value_type: str | None = None):
        path = self._grant_checked_user_path(uid, deadline=deadline)
        return self._get_at_path(path, interface, prop, deadline=deadline, value_type=value_type)

    def _get_at_path(self, path: str, interface: str, prop: str, *,
                     deadline: float | None = None, wall_deadline: float | None = None,
                     value_type: str | None = None):
        reply = self._call(
            path, PROPERTIES_INTERFACE, "Get", GLib.Variant("(ss)", (interface, prop)), "(v)",
            deadline=deadline, wall_deadline=wall_deadline,
        )
        if value_type is not None and reply.get_child_value(0).get_variant().get_type_string() != value_type:
            raise BackendFailure("AccountsService returned an invalid property type")
        return reply.unpack()[0]

    def _grant_checked_user_path(self, uid: int, *, deadline: float | None = None) -> str:
        try:
            return self._user_path(uid, deadline=deadline)
        except AccountMissing as error:
            bound_account = self._grant_mutation_account.get()
            if bound_account is not None and uid == bound_account[0]:
                raise GrantAccountChanged("saved-time account changed") from error
            raise

    def _account_from_path(self, path: str, *, expected_grant_account: tuple[int, str] | None = None,
                           deadline: float | None = None,
                           wall_deadline: float | None = None) -> UserAccount:
        reply = self._call(
            path, PROPERTIES_INTERFACE,
            "GetAll", GLib.Variant("(s)", (ACCOUNTS_INTERFACE + ".User",)), "(a{sv})",
            deadline=deadline, wall_deadline=wall_deadline,
        )
        properties = reply.get_child_value(0)

        def get(name, signature):
            value = properties.lookup_value(name, GLib.VariantType.new(signature))
            if value is None:
                raise RuntimeError("AccountsService returned incomplete or invalid account properties")
            return value.unpack()

        uid = get("Uid", "t")
        username = get("UserName", "s")
        account_type = get("AccountType", "i")
        is_system = get("SystemAccount", "b")
        is_local = get("LocalAccount", "b")
        if uid > (1 << 32) - 1 or not username or account_type not in (0, 1):
            raise RuntimeError("AccountsService returned incomplete or invalid account properties")
        expected_path = f"/org/freedesktop/Accounts/User{uid}"
        if path != expected_path:
            LOG.error("adapters.account-object-mismatch", stage="get-all")
            raise RuntimeError("AccountsService returned an unexpected user object")
        if expected_grant_account is not None and (
                (uid, username) != expected_grant_account or account_type != 0 or is_system or not is_local):
            raise GrantAccountChanged("saved-time account changed")
        properties = properties.unpack()
        real_name = " ".join(properties.get("RealName", "").split())[:120]
        label = real_name or username or str(uid)
        return UserAccount(
            uid=uid,
            username=username,
            label=label,
            is_admin=account_type != 0,
            is_system=is_system,
            is_local=is_local,
            is_locked=properties.get("Locked", True),
            icon_file=_accounts_icon_file(properties.get("IconFile", "")),
            is_interactive=properties.get("Shell", "") not in NONINTERACTIVE_SHELLS,
            desktop_language=properties.get("Language", ""),
        )

    def list_users(self, *, strict: bool = False) -> tuple[UserAccount, ...]:
        # ListCachedUsers is explicitly non-exhaustive. Enumerate current NSS
        # identities so a newly created local account appears before first
        # login, then use AccountsService as the authority for account type.
        try:
            entries = pwd.getpwall()
        except Exception as error:
            LOG.error("adapters.account-enumeration-failed", stage="nss",
                      candidate="other", error_type=error_code(error))
            raise
        uids = sorted({entry.pw_uid for entry in entries
                       if 1000 <= entry.pw_uid <= (1 << 32) - 1 and
                       getattr(entry, "pw_shell", "") not in NONINTERACTIVE_SHELLS})
        # Greeter UIDs change between sessions, while AccountsService may retain
        # an older object for the same service-account name. Exclude these NSS
        # candidates before lookup; do not relax identity checks or swallow
        # failures for ordinary accounts used by discovery and policy sync.
        if any(uid in GREETER_UIDS for uid in uids):
            LOG.info("adapters.greeter-candidates-excluded")
            uids = [uid for uid in uids if uid not in GREETER_UIDS]
        # Compare a reviewed, fixed service-account name transiently. Emit only
        # its role; never retain NSS names, IDs, labels, homes or shells.
        greeter_uids = {entry.pw_uid for entry in entries
                        if getattr(entry, "pw_name", "") == "gdm-greeter"}
        users = []
        for uid in uids:
            try:
                users.append(self.get_user(uid))
            except (AccountMissing, GLib.Error) as error:
                # The account may have been deleted during enumeration.
                LOG.warning("adapters.account-enumeration-skipped",
                            candidate="display-manager-greeter" if uid in greeter_uids else "other",
                            error_type=error_code(error))
                if strict:
                    raise
                continue
            except Exception as error:
                LOG.error("adapters.account-enumeration-failed", stage="account-lookup",
                          candidate="display-manager-greeter" if uid in greeter_uids else "other",
                          error_type=error_code(error))
                raise
        return tuple(users)

    def get_user(self, uid: int) -> UserAccount:
        bound_account = self._grant_mutation_account.get()
        if bound_account is not None and uid == bound_account[0]:
            return self._account_from_path(
                self._grant_checked_user_path(uid), expected_grant_account=bound_account,
            )
        return self._account_from_path(self._user_path(uid))

    def diagnostic_user_roles(self, *, excluded_uid, deadline, limit):
        from common.oh_no_parent_control_ui.system_info import local_account_roles
        return local_account_roles(self.connection, excluded_uid=excluded_uid,
                                   deadline=deadline, limit=limit)

    def clear_session_runtime_max(self, uid: int) -> tuple[str, ...]:
        """Remove pam_malcontent's systemd kill timer from this user's logins.

        In-session expiry is a screen lock. A later login is still denied by
        PAM when remaining time is zero. Clearing RuntimeMaxUSec prevents a
        login-time snapshot from tearing down a live session after a grant.
        """
        if type(uid) is not int or not 0 < uid <= (1 << 32) - 1:
            return ()
        try:
            reply = _call(
                self.connection, LOGIN_NAME, LOGIN_PATH, LOGIN_MANAGER_INTERFACE,
                "ListSessions", None, "a(susso)",
            )
        except GLib.Error:
            return ()
        cleared = []
        for session_id, session_uid, _user, _seat, path in reply.unpack()[0]:
            if session_uid != uid or not SESSION_SCOPE_ID.fullmatch(session_id):
                continue
            try:
                properties = _call(
                    self.connection, LOGIN_NAME, path, PROPERTIES_INTERFACE,
                    "GetAll", GLib.Variant("(s)", (LOGIN_SESSION_INTERFACE,)),
                    "(a{sv})",
                ).unpack()[0]
            except GLib.Error:
                continue
            service = properties.get("Service")
            if (properties.get("Class") != "user" or
                    properties.get("Type") not in {"wayland", "x11"} or
                    not isinstance(service, str) or login_manager(service) is None):
                continue
            unit = f"session-{session_id}.scope"
            try:
                _call(
                    self.connection, SYSTEMD_NAME, SYSTEMD_PATH,
                    SYSTEMD_MANAGER_INTERFACE, "SetUnitProperties",
                    GLib.Variant("(sba(sv))", (
                        unit, True,
                        [("RuntimeMaxUSec", GLib.Variant("t", RUNTIME_MAX_USEC_INFINITY))],
                    )),
                    "()",
                )
            except GLib.Error:
                continue
            cleared.append(unit)
        return tuple(cleared)

    def _set(self, uid: int, interface: str, prop: str, value: GLib.Variant, *,
             deadline: float | None = None, wall_deadline: float | None = None,
             expected: GLib.Variant | None = None, timer_active: bool | None = None,
             expected_schedule: tuple[int, int] | None = None) -> bool:
        bound_account = self._grant_mutation_account.get()
        if bound_account is not None and uid != bound_account[0]:
            raise AccessDenied("redemption account changed")
        publication_deadline, expected_extension, require_active_extension, require_enabled_limits = (
            self._grant_extension_guard.get() if (interface, prop) == (SESSION_LIMITS_INTERFACE, "ActiveExtension")
            else (None, None, False, False)
        )
        parameters = GLib.Variant("(ssv)", (interface, prop, value))
        properties = None

        def observe(name, signature):
            if properties is None:
                return self._get_at_path(path, interface, name, deadline=deadline, wall_deadline=wall_deadline,
                                         value_type=signature)
            item = properties.lookup_value(name, GLib.VariantType.new(signature))
            if item is None:
                raise BackendFailure("AccountsService returned an invalid property type")
            return item.unpack()

        try:
            path = self._grant_checked_user_path(uid, deadline=deadline)
            if bound_account is not None:
                # The same native object path can now represent a replacement account.
                self._account_from_path(path, expected_grant_account=bound_account,
                                        deadline=deadline, wall_deadline=wall_deadline)
            # When one write depends on two native properties, read them
            # together after binding the account and immediately before Set.
            if ((expected_extension is not None and require_enabled_limits)
                    or (expected is not None and (timer_active is not None or expected_schedule is not None))):
                properties = self._call(
                    path, PROPERTIES_INTERFACE, "GetAll", GLib.Variant("(s)", (interface,)), "(a{sv})",
                    deadline=deadline, wall_deadline=wall_deadline,
                ).get_child_value(0)
            if expected_extension is not None and observe(prop, "(tu)") != expected_extension:
                raise NativeGrantRefused("the native grant changed before the write")
            if require_enabled_limits and observe("LimitType", "u") == 0:
                raise NativeGrantRefused("native limits were disabled before the grant write")
            if expected is not None and observe(prop, expected.get_type_string()) != expected.unpack():
                return False
            if expected_schedule is not None and observe("DailySchedule", "(uu)") != expected_schedule:
                raise NativeBridgeScheduleChanged("native schedule changed before enabling the time bridge")
            if timer_active is not None:
                issued, duration = observe("ActiveExtension", "(tu)")
        except (GrantAccountChanged, NativeGrantRefused):
            raise
        except Exception as error:
            if (publication_deadline is not None or expected_extension is not None or require_enabled_limits or
                    timer_active is True or expected_schedule is not None):
                raise NativeGrantRefused("the account or grant could not be verified before the native write") from error
            raise
        # The entry check may wait on D-Bus. Evaluate time bounds after it.
        check_entry_effect()
        if timer_active is not None:
            now = time.time()
            if timer_active and not issued <= now < issued + duration:
                raise NativeGrantRefused("the native timer is no longer active")
            if not timer_active and duration and now < issued + duration:
                raise NativeTimerUnexpired("native limits cannot be disabled while a timer is scheduled or running")
        if (expected_extension is not None and require_active_extension and
                not expected_extension[0] <= time.time() < sum(expected_extension)):
            raise NativeGrantRefused("the source grant is no longer active")
        if publication_deadline is not None and time.time() >= publication_deadline:
            raise NativeGrantRefused("the destination expired before the native grant write")
        if expected is not None and expected.equal(value):
            return True
        self._call(
            path, PROPERTIES_INTERFACE,
            "Set", parameters, "()",
            deadline=deadline, wall_deadline=wall_deadline,
        )
        return True

    def get_filter(self, target_uid: int) -> tuple[bool, tuple[str, ...]]:
        allowlist, targets = self._get(target_uid, APP_FILTER_INTERFACE, "AppFilter")
        return bool(allowlist), tuple(targets)

    def set_filter(self, target_uid: int, value: tuple[bool, tuple[str, ...]], *,
                   expected: tuple[bool, tuple[str, ...]] | None = None) -> bool | None:
        previous = GLib.Variant("(bas)", expected) if expected is not None else None
        if self._set(target_uid, APP_FILTER_INTERFACE, "AppFilter",
                     GLib.Variant("(bas)", value), expected=previous) is False:
            return False
        self.sync_execution_policy()
        return True if expected is not None else None

    def sync_execution_policy(self) -> None:
        """Make native execution rules match every current app blocklist."""
        self._sync_execution_policy()

    @property
    def snap_policy_enabled(self) -> bool:
        return self._snap_policy is not None

    def owns_snap_policy(self, uid: int) -> bool:
        with self._execution_policy_lock:
            return self._snap_policy.owns(uid)

    def sync_snap_policy(self, uid: int, strict: tuple[str, ...], active: tuple[str, ...],
                         soft_end: int, *, required: bool) -> None:
        with self._execution_policy_lock:
            bound = self._grant_mutation_account.get()
            username = bound[1] if bound is not None and bound[0] == uid else None
            self._snap_policy.sync(uid, strict, active, soft_end, required=required, expected_username=username)

    def prune_snap_policy(self, uids: set[int]) -> None:
        with self._execution_policy_lock:
            self._snap_policy.prune(uids)

    def confirm_blocked(self, target_uid: int, targets: tuple[str, ...],
                        patterns: tuple[str, ...]) -> None:
        """Wait until execution rules refuse the child these blocked files."""
        if self._execution_policy is None:
            if any(native_confirmation_inputs(targets, patterns)):
                raise ExecutionPolicyError("native execution policy is unavailable")
        else:
            self._execution_policy.confirm_blocked(target_uid, targets, patterns)
        if self._snap_policy is not None:
            with self._execution_policy_lock:
                self._snap_policy.confirm_blocked(target_uid, targets)

    def validate_filter(self, target_uid: int, value: tuple[bool, tuple[str, ...]]) -> None:
        """Render the candidate aggregate without changing account or rule state."""
        self._sync_execution_policy(candidate=(target_uid, value), validate_only=True)

    def get_policy_warnings(self, target_uid: int) -> tuple[str, ...]:
        """Map omitted rules to saved app IDs; callers must authorize the target."""
        with self._execution_policy_lock:
            issues = [issue for backend in (self._execution_policy, self._snap_policy)
                      if backend is not None for issue in backend.rule_issues
                      if issue[0] == target_uid]
            if not issues:
                return ()
            apps = self._preferences.load(target_uid)["apps"] if self._preferences else {}
            affected = set()
            for _uid, kind, rule in issues:
                matches = {app_id for app_id, entry in apps.items()
                           if rule in entry["patterns" if kind == "pattern" else "targets"]}
                affected.update(matches or {""})
            return tuple(sorted(affected))

    def _sync_execution_policy(self, *, candidate=None, validate_only=False) -> None:
        if self._execution_policy is None:
            return
        with self._execution_policy_lock:
            LOG.info("adapters.002")
            filters = {}
            patterns = {}
            for user in self.list_users():
                allowlist, targets = (candidate[1] if candidate is not None and
                                      user.uid == candidate[0] else self.get_filter(user.uid))
                filters[user.uid] = () if allowlist else targets
                if self._preferences is None or allowlist:
                    continue
                try:
                    preferences = self._preferences.load(user.uid)
                    active = []
                    live = set(targets)
                    for entry in preferences["apps"].values():
                        if entry["state"] == "permanent" or (
                                entry["state"] == "conditional" and
                                any(target in live for target in entry["targets"])):
                            active.extend(entry["patterns"])
                    patterns[user.uid] = tuple(sorted(set(active)))
                except Exception as error:
                    raise RuntimeError("could not load wildcard policy") from error
            LOG.info(
                "adapters.003",
                account_count=len(filters),
                pattern_account_count=len(patterns),
            )
            if validate_only:
                self._execution_policy.validate(filters, patterns)
            elif patterns:
                self._execution_policy.reconcile(filters, patterns)
            else:
                self._execution_policy.reconcile(filters)

    def get_extension(self, target_uid: int, *,
                      deadline: float | None = None) -> tuple[int, int]:
        grant_time, duration = self._get(
            target_uid, SESSION_LIMITS_INTERFACE, "ActiveExtension", deadline=deadline, value_type="(tu)",
        )
        return grant_time, duration

    def set_extension(self, target_uid: int, value: tuple[int, int], *,
                      deadline: float | None = None, wall_deadline: float | None = None) -> None:
        try:
            self._set(target_uid, SESSION_LIMITS_INTERFACE, "ActiveExtension",
                      GLib.Variant("(tu)", value), deadline=deadline, wall_deadline=wall_deadline)
        except GLib.Error as error:
            if Gio.dbus_error_get_remote_error(error) in {
                "org.freedesktop.DBus.Error.AccessDenied", "org.freedesktop.DBus.Error.InvalidArgs",
                "org.freedesktop.DBus.Error.PropertyReadOnly", "org.freedesktop.Accounts.Error.PermissionDenied",
            }:
                raise NativeGrantRefused("the native service refused the grant write") from error
            raise

    def get_limit_type(self, uid: int) -> int:
        return self._get(uid, SESSION_LIMITS_INTERFACE, "LimitType", value_type="u")

    def set_limit_type(self, uid: int, value: int, *, expected: int | None = None,
                       require_inactive_extension: bool = False, require_active_extension: bool = False,
                       expected_schedule: tuple[int, int] | None = None) -> bool:
        if require_active_extension and require_inactive_extension:
            raise ValueError("native limit writes require one timer state")
        timer_active = require_active_extension if require_active_extension or require_inactive_extension else None
        return self._set(uid, SESSION_LIMITS_INTERFACE, "LimitType", GLib.Variant("u", value),
                         expected=GLib.Variant("u", expected) if expected is not None else None,
                         timer_active=timer_active, expected_schedule=expected_schedule)

    def get_daily_limit(self, uid: int) -> int:
        return self._get(uid, SESSION_LIMITS_INTERFACE, "DailyLimit", value_type="u")

    def set_daily_limit(self, uid: int, value: int, *, expected: int | None = None) -> bool:
        return self._set(uid, SESSION_LIMITS_INTERFACE, "DailyLimit", GLib.Variant("u", value),
                         expected=GLib.Variant("u", expected) if expected is not None else None)

    def get_daily_schedule(self, uid: int) -> tuple[int, int]:
        start, end = self._get(uid, SESSION_LIMITS_INTERFACE, "DailySchedule", value_type="(uu)")
        return start, end

    def set_daily_schedule(self, uid: int, value: tuple[int, int], *, expected: tuple[int, int] | None = None) -> bool:
        return self._set(uid, SESSION_LIMITS_INTERFACE, "DailySchedule", GLib.Variant("(uu)", value),
                         expected=GLib.Variant("(uu)", expected) if expected is not None else None)

    def get_saved_session(self, uid: int) -> dict[str, str]:
        path = self._user_path(uid)
        return {name: self._get_at_path(path, ACCOUNTS_USER_INTERFACE, name, value_type="s")
                for name in SAVED_SESSION_PROPERTIES}

    def set_saved_session(self, uid: int, name: str, value: str) -> None:
        # These properties are read-only; AccountsService changes them only
        # through their setter methods, which polkit allows for root.
        if name not in SAVED_SESSION_PROPERTIES:
            raise ValueError("unknown saved-session property")
        self._call(self._user_path(uid), ACCOUNTS_USER_INTERFACE, "Set" + name,
                   GLib.Variant("(s)", (value,)), "()")


class TimerUsage:
    def __init__(self, connection):
        self.connection = connection

    def query_usage(self, uid: int, *, timeout_seconds: float | None = None
                    ) -> tuple[tuple[int, int], ...]:
        # The broker has authorized the target before reaching this adapter.
        # Malcontent rejects root, but permits an account to query its own
        # records. Open the helper's fresh bus connection as that exact child.
        LOG.info("adapters.004")
        deadline = None
        if timeout_seconds is not None:
            try:
                deadline = _bounded_deadline(timeout_seconds)
            except TimeoutError as error:
                raise TimerUsageError("timeout") from error
        try:
            identity = pwd.getpwuid(uid)
        except KeyError as error:
            raise TimerUsageError("child-unavailable") from error
        return self._query_usage_with_identity(uid, uid, identity.pw_gid, deadline=deadline)

    def query_usage_as(
            self, uid: int,
            approver: UserAccount) -> tuple[tuple[int, int], ...]:
        """Query through a new bus connection owned by the authenticated approver."""
        LOG.info("adapters.005")
        try:
            identity = pwd.getpwuid(approver.uid)
        except KeyError as error:
            raise TimerUsageError("approver-unavailable") from error
        if identity.pw_name != approver.username:
            raise TimerUsageError("approver-identity-changed")
        return self._query_usage_with_identity(uid, approver.uid, identity.pw_gid)

    def record_usage(self, uid: int, start: int, end: int) -> None:
        """Record a finished stretch of the child's use, in epoch seconds.

        Malcontent charges RecordUsage to the calling account, so the helper
        opens its fresh bus connection as that exact child.
        """
        if not all(type(value) is int for value in (start, end)) or not 0 <= start < end <= (1 << 64) - 1:
            raise ValueError("invalid usage interval")
        try:
            identity = pwd.getpwuid(uid)
        except KeyError as error:
            raise TimerUsageError("child-unavailable") from error
        self._run_helper(["--record", str(start), str(end)], uid, identity.pw_gid, recording=True)

    def _query_usage_with_identity(
            self, uid: int, reader_uid: int,
            reader_gid: int, *, deadline: float | None = None) -> tuple[tuple[int, int], ...]:
        encoded = self._run_helper([str(uid)], reader_uid, reader_gid, deadline=deadline)
        try:
            raw = json.loads(encoded.decode("utf-8", errors="strict"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise TimerUsageError("invalid-helper-reply") from error
        if not isinstance(raw, list):
            raise TimerUsageError("invalid-helper-reply")

        intervals = []
        for interval in raw:
            if (not isinstance(interval, list) or len(interval) != 2 or
                    any(type(value) is not int or not 0 <= value <= (1 << 64) - 1
                        for value in interval)):
                raise TimerUsageError("invalid-helper-reply")
            intervals.append(tuple(interval))
        LOG.info("adapters.010", interval_count=len(intervals))
        return tuple(intervals)

    def _run_helper(self, arguments, reader_uid, reader_gid, *, deadline=None, recording=False) -> bytes:
        LOG.info("adapters.006")
        try:
            with tempfile.TemporaryFile() as output:
                timeout = CALL_TIMEOUT_MS / 1000 if deadline is None else deadline - time.monotonic()
                if timeout <= 0:
                    raise TimerUsageError("timeout")
                result = subprocess.run(
                    [USAGE_HELPER, *arguments],
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    timeout=timeout,
                    check=False,
                    shell=False,
                    close_fds=True,
                    cwd="/",
                    env={"LANG": "C.UTF-8"},
                    user=reader_uid,
                    group=reader_gid,
                    extra_groups=(),
                    umask=0o077,
                )
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimerUsageError("timeout")
                if result.returncode != 0:
                    timer_category = USAGE_HELPER_ERROR_CATEGORIES.get(result.returncode)
                    if timer_category is not None and recording:
                        LOG.warning("adapters.usage-record-failed", category=timer_category)
                    elif timer_category is not None:
                        LOG.warning("adapters.usage-query-failed", category=timer_category)
                    category = "backend-unavailable" if timer_category is not None else {
                        64: "invalid-request",
                        69: "backend-unavailable",
                        70: "invalid-backend-reply",
                    }.get(result.returncode, "helper-failed")
                    LOG.warning("adapters.007", category=category, returncode=result.returncode)
                    raise TimerUsageError(category)
                output.flush()
                if os.fstat(output.fileno()).st_size > MAX_USAGE_HELPER_OUTPUT_BYTES:
                    raise TimerUsageError("reply-too-large")
                output.seek(0)
                return output.read(MAX_USAGE_HELPER_OUTPUT_BYTES + 1)
        except subprocess.TimeoutExpired as error:
            LOG.warning("adapters.008")
            raise TimerUsageError("timeout") from error
        except OSError as error:
            LOG.warning("adapters.009", error_type=error_code(error))
            raise TimerUsageError("helper-unavailable") from error
