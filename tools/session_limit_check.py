#!/usr/bin/python3
"""Tell PAM whether this account check can skip session-time enforcement."""

from __future__ import annotations

import os
import pwd
import signal
import stat
import sys
import syslog
import time
from ctypes import CDLL, c_int, c_ulong, get_errno
from enum import IntEnum
from os import fstat
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
gi.require_version("Malcontent", "0")
from gi.repository import Gio, GLib, Malcontent

sys.path.extend(("/usr/lib/oh-no-parent-control", "/usr/lib/oh-no-parent-control/broker"))
from common.oh_no_parent_control_ui.diagnostic_events import check_failure  # noqa: E402
from oh_no_parent_control.desktops import (  # noqa: E402
    AUTOMATIC_SIGN_IN_SERVICES, SESSION_TYPE, LoginManager, login_manager, paired_session,
)
from oh_no_parent_control.greeter_return import (  # noqa: E402
    helper_attempt, observe_greeter, verified_return, verify_fresh_start,
)


ACCOUNTS_NAME = "org.freedesktop.Accounts"
ACCOUNTS_PATH = "/org/freedesktop/Accounts"
ACCOUNTS_INTERFACE = "org.freedesktop.Accounts"
PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"
SESSION_LIMITS_INTERFACE = "com.endlessm.ParentalControls.SessionLimits"
CALL_TIMEOUT_MS = 3_000
# The broker's existing usage helper has a 30-second deadline.
TIME_STATUS_TIMEOUT_MS = 35_000
EXTENSION_RECOVERY_TIMEOUT_MS = 120_000
BROKER_NAME = "com.puffyslippers.OhNoParentControl1"
BROKER_PATH = "/com/puffyslippers/OhNoParentControl1"
UINT32_MAX = (1 << 32) - 1
SYSTEMD_NAME = "org.freedesktop.systemd1"
SYSTEMD_PATH = "/org/freedesktop/systemd1"
SYSTEMD_SERVICE_INTERFACE = "org.freedesktop.systemd1.Service"
SYSTEMD_UNIT_INTERFACE = "org.freedesktop.systemd1.Unit"
STDIO_BRIDGE = "/usr/bin/systemd-stdio-bridge"
LOGIN_NAME = "org.freedesktop.login1"
LOGIN_PATH = "/org/freedesktop/login1"
LOGIN_SESSION_INTERFACE = "org.freedesktop.login1.Session"
LOGIN_USER_INTERFACE = "org.freedesktop.login1.User"
WAYLAND_SESSION_DIRS = (Path("/usr/local/share/wayland-sessions"), Path("/usr/share/wayland-sessions"))
PR_SET_PDEATHSIG = 1
# The PAM step that runs the helper.
AUTHENTICATE, ACCOUNT, ENTER = "authenticate", "account", "enter"


class AuthenticationOutcome(IntEnum):
    ALLOWED = 0
    ERROR = 2
    # Not a paired login manager: the PAM module applies the limited-child rule.
    UNPAIRED = 3
    # Tell native PAM to keep the fresh proof on this account's PAM handle.
    FRESH_ALLOWED = 4
    # The account is limited and this route cannot admit it.
    REFUSED = 5
    # Confirmed exhaustion. Exit 1 also covers Python startup failures.
    DENIED = 6


def _call(connection, path: str, interface: str, method: str,
          parameters: GLib.Variant, reply_type: str, *, destination=ACCOUNTS_NAME):
    return connection.call_sync(
        destination,
        path,
        interface,
        method,
        parameters,
        GLib.VariantType.new(reply_type),
        Gio.DBusCallFlags.NONE,
        CALL_TIMEOUT_MS,
        None,
    )


def is_systemd_user_bus_bridge(username: str, service: str, connection=None) -> bool:
    """Recognize systemd's administrative user-bus transport, never a login.

    systemctl --user --machine=UID@ uses a transient system service with
    PAMName=login. Its account check must work even after the child's time is
    exhausted. Bind pam_exec's live parent to the system manager's MainPID and
    exact command; PAM environment, process names and unit names prove nothing.
    This does not skip the rest of PAM or the independent kiosk admission gate.
    """
    if (service != "login" or not username or username == "oh-no-parent-control"
            or os.getuid() != 0 or os.geteuid() != 0):
        return False
    parent = os.getppid()
    if parent <= 1:
        return False
    try:
        identity = pwd.getpwnam(username)
        if identity.pw_name != username or not 0 < identity.pw_uid <= UINT32_MAX:
            return False
        if connection is None:
            connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        path = _call(
            connection, SYSTEMD_PATH, SYSTEMD_NAME + ".Manager", "GetUnitByPID",
            GLib.Variant("(u)", (parent,)), "(o)", destination=SYSTEMD_NAME,
        ).unpack()[0]
        unit = _call(
            connection, path, PROPERTIES_INTERFACE, "GetAll",
            GLib.Variant("(s)", (SYSTEMD_UNIT_INTERFACE,)), "(a{sv})",
            destination=SYSTEMD_NAME,
        ).unpack()[0]
        properties = _call(
            connection, path, PROPERTIES_INTERFACE, "GetAll",
            GLib.Variant("(s)", (SYSTEMD_SERVICE_INTERFACE,)), "(a{sv})",
            destination=SYSTEMD_NAME,
        ).unpack()[0]
        commands = properties["ExecStart"]
        return (
            unit["Transient"] is True
            and properties["MainPID"] == parent
            and properties["User"] in (username, str(identity.pw_uid))
            and properties["PAMName"] == "login"
            and len(commands) == 1
            # The native -M.host transport preserves the executable basename
            # in ExecStart. Accept only that exact name or its fixed path.
            and commands[0][0] in (STDIO_BRIDGE, "systemd-stdio-bridge")
            and commands[0][1] in (
                [STDIO_BRIDGE, "--user", "--quiet"],
                ["systemd-stdio-bridge", "--user", "--quiet"],
            )
            and os.getppid() == parent
        )
    except (GLib.Error, OSError, RuntimeError, TypeError, ValueError, KeyError, IndexError):
        return False


def is_confirmed_unrestricted(username: str, connection=None) -> bool:
    """Return true only when AccountsService confirms LimitType is NONE."""
    return limit_type(username, connection) == 0


def limit_type(username: str, connection=None) -> int | None:
    """Return the account's Malcontent LimitType, or None when unconfirmed."""
    if not username:
        return None
    try:
        identity = pwd.getpwnam(username)
    except KeyError:
        return None
    if identity.pw_name != username or not 0 < identity.pw_uid <= UINT32_MAX:
        return None

    try:
        if connection is None:
            connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        expected_path = f"/org/freedesktop/Accounts/User{identity.pw_uid}"
        lookup = _call(
            connection,
            ACCOUNTS_PATH,
            ACCOUNTS_INTERFACE,
            "FindUserById",
            GLib.Variant("(x)", (identity.pw_uid,)),
            "(o)",
        )
        if lookup.unpack()[0] != expected_path:
            return None
        reply = _call(
            connection,
            expected_path,
            PROPERTIES_INTERFACE,
            "Get",
            GLib.Variant("(ss)", (SESSION_LIMITS_INTERFACE, "LimitType")),
            "(v)",
        )
        value = reply.unpack()[0]
    except (GLib.Error, OSError, RuntimeError, TypeError, ValueError):
        return None

    return value if type(value) is int else None


def own_session_service(connection=None) -> str | None:
    """logind's Service of the caller's own session, or None when unverified."""
    try:
        if connection is None:
            connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        # PID 0 asks logind for the session of the calling peer itself.
        path, = _call(connection, LOGIN_PATH, LOGIN_NAME + ".Manager", "GetSessionByPID",
                      GLib.Variant("(u)", (0,)), "(o)", destination=LOGIN_NAME).unpack()
        service, = _call(connection, path, PROPERTIES_INTERFACE, "Get",
                         GLib.Variant("(ss)", (LOGIN_SESSION_INTERFACE, "Service")), "(v)",
                         destination=LOGIN_NAME).unpack()
    except (GLib.Error, OSError, RuntimeError, TypeError, ValueError):
        return None
    return service if type(service) is str else None


def session_gate_status(username: str, connection=None) -> int:
    """0 starts the desktop, 1 refuses a limited child, 2 is unconfirmed.

    A manager relying on this gate refuses the selected desktop. For a
    manager that checks the selection itself, also require its allowed OS.
    """
    value = limit_type(username, connection)
    if value is None:
        return 2
    if value == 0:
        return 0
    service = own_session_service(connection)
    if service is None:
        return 2
    manager = login_manager(service)
    if manager is None or manager.gate_refuses or not manager.admits_limited_desktop():
        return 1
    return 0


def retained_session(uid: int, service: str, connection) -> tuple[str, int] | None:
    """The child's live local desktop from this login manager, with its start time.

    A login manager returns the child to such a desktop instead of opening a
    second one, so an unlock or return reaches no session step.
    """
    try:
        user, = _call(connection, LOGIN_PATH, LOGIN_NAME + ".Manager", "GetUser",
                      GLib.Variant("(u)", (uid,)), "(o)", destination=LOGIN_NAME).unpack()
    except GLib.Error as error:
        if Gio.DBusError.get_remote_error(error) == LOGIN_NAME + ".NoSuchUser":
            return None
        raise
    sessions, = _call(connection, user, PROPERTIES_INTERFACE, "Get",
                      GLib.Variant("(ss)", (LOGIN_USER_INTERFACE, "Sessions")), "(v)",
                      destination=LOGIN_NAME).unpack()
    manager = login_manager(service)
    for session_id, path in sessions:
        session, = _call(connection, path, PROPERTIES_INTERFACE, "GetAll",
                         GLib.Variant("(s)", (LOGIN_SESSION_INTERFACE,)), "(a{sv})",
                         destination=LOGIN_NAME).unpack()
        if (session["User"][0] == uid and session["Class"] == "user" and session["Remote"] is False
                and session["State"] != "closing" and login_manager(session["Service"]) is manager
                and paired_session(session["Service"], session["Desktop"], session["Type"])):
            return session_id, session["Timestamp"]
    return None


def _wayland_command(manager: LoginManager, selection: str, command: bytes) -> bool:
    """Match the native selection and full command to the effective Wayland entry."""
    desktop = os.path.basename(selection).removesuffix(".desktop") if manager.entry_is_path else selection
    if desktop not in manager.desktops:
        return False
    for directory in WAYLAND_SESSION_DIRS:
        path = directory / f"{desktop}.desktop"
        try:
            for parent in reversed((directory, *directory.parents)):
                info = parent.lstat()
                if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISDIR(info.st_mode):
                    raise ValueError("untrusted Wayland session directory")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue  # The distribution entry may have no gated copy yet.
        with os.fdopen(fd, encoding="utf-8") as stream:
            info = fstat(stream.fileno())
            if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode):
                raise ValueError("untrusted Wayland session entry")
            # The first file shadows later entries with the same ID. Compare
            # the supplied path verbatim, without normalizing links or "..".
            if manager.entry_is_path and selection != str(path):
                return False
            entry = GLib.KeyFile()
            contents = stream.read()
            entry.load_from_data(contents, len(contents.encode("utf-8")), GLib.KeyFileFlags.NONE)
            keys = entry.get_keys("Desktop Entry")
            if isinstance(keys, tuple):
                keys, _ = keys
            return keys.count("Exec") == 1 and os.fsencode(entry.get_string("Desktop Entry", "Exec")) == command
    return False


def _plasma_outcome(manager: LoginManager, uid: int, username: str, service: str, connection,
                    step: str, command: bytes | None, helper_started: int,
                    desktop: str, kind: str) -> AuthenticationOutcome:
    if command is None:
        if step != ACCOUNT:
            raise ValueError("Plasma return outside the account step")
        retained = verified_return(connection, uid, username, service)
        if retained is None or (retained.uid, retained.service) != (uid, service):
            raise ValueError("unverified Plasma return")
        session_id, timestamp = retained.session_id, retained.started_monotonic
    else:
        # The native session hook copies the selected entry and session type
        # before user environment modules run. Recheck the greeter evidence
        # in case the observation changed after account validation.
        if step == ENTER and (kind != SESSION_TYPE or not _wayland_command(manager, desktop, command)):
            raise ValueError("unverified Plasma desktop")
        if not verify_fresh_start(connection, uid, username, service):
            raise ValueError("unverified Plasma sign-in")
        if step == ACCOUNT:
            outcome = _time_outcome(uid, connection)
            return AuthenticationOutcome.FRESH_ALLOWED if outcome == AuthenticationOutcome.ALLOWED else outcome
        session_id, timestamp = "", 0

    # The broker revalidates the bound session and usable time at handoff
    # under the same transaction as grant activation and app reconciliation.
    if _broker(connection, "EnterDesktopForService", uid, entry=(service, session_id, timestamp, helper_started)):
        return AuthenticationOutcome.ALLOWED
    return AuthenticationOutcome.DENIED


def _bind_pam_caller() -> None:
    # The native module supplies the PID it captured before fork. A SELinux
    # exec transition can clear the signal set by the child before exec.
    parent = os.getppid()
    if parent <= 1 or os.environ.get("ONPC_PAM_PID") != str(parent):
        raise ValueError("unverified PAM caller")
    prctl = CDLL(None, use_errno=True).prctl
    prctl.argtypes = (c_int, c_ulong, c_ulong, c_ulong, c_ulong)
    if prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
        raise OSError(get_errno(), "cannot bind PAM caller lifetime")
    if os.getppid() != parent:
        raise ValueError("PAM caller exited before the helper was ready")


def desktop_outcome(username: str, service: str, connection=None, now=None, *,
                    step: str = AUTHENTICATE, desktop: str = "", kind: str = "",
                    pam_uid: str | None = None) -> AuthenticationOutcome:
    """Classify a paired sign-in or unlock at one PAM step.

    GDM refuses an unlock only on an authentication failure, so that step
    waits for a change or recovery in progress and checks the time left. The
    account step follows a successful authentication. It enters a retained
    desktop at once. Before a fresh session it only checks the time. The
    session step calls the broker after the session type check. The desktop
    gate can still refuse the final selection. After the broker attempts app
    enforcement, the helper rechecks the retained session and usable time.
    """
    automatic_sign_in = service in AUTOMATIC_SIGN_IN_SERVICES
    manager = login_manager(service)
    if not automatic_sign_in and manager is None:
        return AuthenticationOutcome.UNPAIRED
    plasma = manager is not None and manager.helper is not None
    try:
        if plasma:
            _bind_pam_caller()
        identity = pwd.getpwnam(username)
        if identity.pw_name != username or not 0 <= identity.pw_uid <= UINT32_MAX:
            raise ValueError("unverified account")
        if plasma and step in (ACCOUNT, ENTER) and pam_uid != str(identity.pw_uid):
            # Account verifies native PAM's UID. Entry must still resolve the
            # name to that same UID, even if its new account has no limits.
            raise ValueError("account changed")
        # Root must remain a recovery path. The PAM profile separately skips
        # the kiosk account and administrators without consulting this helper.
        if identity.pw_uid == 0:
            return AuthenticationOutcome.ALLOWED
        if connection is None:
            connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        outcome, enabled, _ = _malcontent_outcome(identity.pw_uid, connection, now)
        if automatic_sign_in and enabled:
            return AuthenticationOutcome.REFUSED
        if outcome != AuthenticationOutcome.ALLOWED or not enabled:
            return outcome
        if plasma:
            if not manager.admits_limited_desktop():
                return AuthenticationOutcome.REFUSED
            command, helper_started = helper_attempt(manager, username)
            if step == AUTHENTICATE:
                _broker(connection, "RecoverChildGrants", identity.pw_uid)
                return _time_outcome(identity.pw_uid, connection)
            return _plasma_outcome(manager, identity.pw_uid, username, service, connection,
                                   step, command, helper_started, desktop, kind)
        retained = retained_session(identity.pw_uid, service, connection) if step == ACCOUNT else None
        if step == AUTHENTICATE:
            _broker(connection, "RecoverChildExtension", identity.pw_uid)
        elif step == ENTER or retained is not None:
            if not _broker(connection, "EnterDesktop", identity.pw_uid):
                return AuthenticationOutcome.DENIED
            if retained is not None and retained_session(identity.pw_uid, service, connection) != retained:
                raise ValueError("retained session changed")
        # The wait can outlast a grant or use up the daily allowance.
        return _time_outcome(identity.pw_uid, connection)
    except Exception as error:  # Any failure refuses. Name its cause, never "no time".
        syslog.syslog(syslog.LOG_WARNING, f"onpc.session-limit check service={service} {check_failure(error)}")
        return AuthenticationOutcome.ERROR


def _broker(connection, method: str, uid: int, *, entry: tuple[str, str, int, int] | None = None) -> bool:
    if entry is None:
        target = GLib.Variant("(u)", (uid,))
    else:
        # Start the deadline before GDBus starts its wait. Boot time also
        # expires an attempt that was still blocked when the machine slept.
        deadline = time.clock_gettime_ns(time.CLOCK_BOOTTIME) + EXTENSION_RECOVERY_TIMEOUT_MS * 1_000_000
        target = GLib.Variant("(ussttt)", (uid, *entry, deadline))
    allowed, = connection.call_sync(
        BROKER_NAME, BROKER_PATH, BROKER_NAME, method, target,
        GLib.VariantType.new("(b)"), Gio.DBusCallFlags.NONE, EXTENSION_RECOVERY_TIMEOUT_MS, None,
    ).unpack()
    return allowed


def _malcontent_outcome(uid, connection, now=None):
    """Return Malcontent's outcome, whether limits apply, and a live grant's seconds."""
    limits = Malcontent.Manager.new(connection).get_session_limits(
        uid, Malcontent.ManagerGetValueFlags.NONE, None,
    )
    if now is None:
        now = GLib.DateTime.new_now_local()
    allowed, remaining, enabled, extension_active = limits.check_time_remaining(now, 0)
    if not (type(allowed) is bool and type(remaining) is int and type(enabled) is bool and
            type(extension_active) is bool and remaining >= 0):
        raise ValueError("invalid Malcontent limits")
    if allowed:
        return AuthenticationOutcome.ALLOWED, enabled, remaining if extension_active else 0
    if not enabled or remaining:
        raise ValueError("contradictory Malcontent limits")
    return AuthenticationOutcome.DENIED, enabled, 0


def _time_outcome(uid, connection):
    outcome, enabled, grant = _malcontent_outcome(uid, connection)
    if outcome != AuthenticationOutcome.ALLOWED or not enabled or grant:
        return outcome
    # Malcontent's check takes today's use as an argument. Zero checks the
    # configured allowance, so ask the broker what is left of it.
    daily, grant, additional, total = connection.call_sync(
        BROKER_NAME, BROKER_PATH, BROKER_NAME, "GetTimeStatus",
        GLib.Variant("(uu)", (uid, 0)),
        GLib.VariantType.new("(uuuu)"), Gio.DBusCallFlags.NONE,
        TIME_STATUS_TIMEOUT_MS, None,
    ).unpack()
    if additional != 0 or total != max(daily, grant):
        raise ValueError("invalid time status")
    return AuthenticationOutcome.ALLOWED if total > 0 else AuthenticationOutcome.DENIED


def _log_outcome(outcome: AuthenticationOutcome, *, step: str, service: str) -> None:
    labels = {
        AuthenticationOutcome.ALLOWED: "accepted",
        AuthenticationOutcome.FRESH_ALLOWED: "accepted",
        AuthenticationOutcome.DENIED: "denied-no-time",
        AuthenticationOutcome.ERROR: "denied-check-error",
        AuthenticationOutcome.REFUSED: "denied-unsupported-route",
    }
    syslog.syslog(
        syslog.LOG_INFO if outcome in (AuthenticationOutcome.ALLOWED, AuthenticationOutcome.FRESH_ALLOWED)
        else syslog.LOG_WARNING,
        f"onpc.session-limit {STEP_LABELS[step]} outcome={labels[outcome]} service={service} target=[Child user]",
    )


STEPS = {"--authenticate": AUTHENTICATE, "--account": ACCOUNT, "--enter": ENTER}
STEP_LABELS = {AUTHENTICATE: "authentication", ACCOUNT: "account", ENTER: "entry"}


def main(arguments=None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if arguments == ["--observe-greeter"]:
        # An optional root pam_exec session hook after greeter registration.
        # Its failure refuses limited children at this greeter, which can
        # still start.
        if os.environ.get("PAM_TYPE") != "open_session":
            syslog.syslog(syslog.LOG_WARNING,
                          "onpc.pam diagnostic stage=greeter-observation reason=unexpected-pam-type")
            return 1
        service = os.environ.get("PAM_SERVICE", "")
        user = os.environ.get("PAM_USER", "")
        try:
            if observe_greeter(Gio.bus_get_sync(Gio.BusType.SYSTEM, None), service, user):
                return 0
        except (GLib.Error, OSError, ValueError) as error:
            syslog.syslog(syslog.LOG_WARNING, "onpc.pam diagnostic stage=greeter-observation "
                          f"reason=check-error {check_failure(error)}")
            return 1
        syslog.syslog(syslog.LOG_WARNING, "onpc.pam diagnostic stage=greeter-observation reason=unconfirmed")
        return 1
    if len(arguments) == 1 and arguments[0] in STEPS:
        step = STEPS[arguments[0]]
        service = os.environ.get("PAM_SERVICE", "")
        manager = login_manager(service)
        plasma = manager is not None and manager.helper is not None
        selection = ({"desktop": os.environ.get("DESKTOP_SESSION", ""),
                      "kind": os.environ.get("XDG_SESSION_TYPE", "")}
                     if step == ENTER and plasma else {})
        if step in (ACCOUNT, ENTER) and plasma:
            selection["pam_uid"] = os.environ.get("ONPC_PAM_UID")
        outcome = desktop_outcome(os.environ.get("PAM_USER", ""), service, step=step, **selection)
        if outcome != AuthenticationOutcome.UNPAIRED:
            _log_outcome(outcome, step=step, service=service)
        return int(outcome)
    if arguments == ["--session-gate"]:
        # The session gate runs as the signing-in account.
        return session_gate_status(os.environ.get("PAM_USER", ""))
    if arguments:
        return 1
    # A successful helper result skips only the two product time modules.
    # All other restricted or indeterminate checks retain pam_malcontent.
    username = os.environ.get("PAM_USER", "")
    if is_systemd_user_bus_bridge(username, os.environ.get("PAM_SERVICE", "")):
        return 0
    return 0 if is_confirmed_unrestricted(username) else 1


if __name__ == "__main__":
    raise SystemExit(main())
