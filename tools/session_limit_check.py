#!/usr/bin/python3
"""Tell PAM whether this account check can skip session-time enforcement."""

from __future__ import annotations

import os
import pwd
import stat
import sys
import syslog
import time
from enum import IntEnum
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
gi.require_version("Malcontent", "0")
from gi.repository import Gio, GLib, Malcontent

sys.path.extend(("/usr/lib/oh-no-parent-control", "/usr/lib/oh-no-parent-control/broker"))
from common.oh_no_parent_control_ui.diagnostic_events import check_failure  # noqa: E402
from oh_no_parent_control.desktops import (  # noqa: E402
    AUTOMATIC_SIGN_IN_SERVICES, SDDM, SESSION_TYPE, login_manager, paired_session,
)
from oh_no_parent_control.sddm_return import (  # noqa: E402
    HELPER as SDDM_HELPER, observe_greeter, sddm_launch_command, verified_return, verify_fresh_start,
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
SDDM_WAYLAND_DIRS = (Path("/usr/local/share/wayland-sessions"), Path("/usr/share/wayland-sessions"))
# The PAM step that runs the helper.
AUTHENTICATE, ACCOUNT, ENTER = "authenticate", "account", "enter"


class AuthenticationOutcome(IntEnum):
    ALLOWED = 0
    DENIED = 1
    ERROR = 2
    # Not a paired login manager: the PAM module applies the limited-child rule.
    UNPAIRED = 3
    # Tell native PAM to keep the fresh proof on this account's PAM handle.
    FRESH_ALLOWED = 4
    # The account is limited and this route cannot admit it.
    REFUSED = 5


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


def _sddm_attempt(username: str) -> bytes | None:
    """Bind the PAM check to the root SDDM helper and its launch mode."""
    if os.getuid() != 0 or os.geteuid() != 0:
        raise ValueError("SDDM PAM check requires root")
    parent = os.getppid()
    process = Path(f"/proc/{parent}")
    if parent <= 1 or not (process / "exe").samefile(SDDM_HELPER):
        raise ValueError("unverified SDDM helper process")

    command = sddm_launch_command(process, username)
    if os.getppid() != parent:
        raise ValueError("unverified SDDM helper parent")
    return command


def _sddm_wayland_command(desktop: str, command: bytes) -> bool:
    """Match the helper's command to a trusted stock entry or its gated copy."""
    for directory in SDDM_WAYLAND_DIRS:
        try:
            for parent in reversed((directory, *directory.parents)):
                info = parent.lstat()
                if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISDIR(info.st_mode):
                    raise ValueError("untrusted SDDM session directory")
            fd = os.open(directory / f"{desktop}.desktop", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue  # The distribution entry may have no gated copy yet.
        with os.fdopen(fd, encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode):
                raise ValueError("untrusted SDDM session entry")
            entry = GLib.KeyFile()
            contents = stream.read()
            entry.load_from_data(contents, len(contents.encode("utf-8")), GLib.KeyFileFlags.NONE)
            # The first entry shadows later files with the same desktop id.
            return os.fsencode(entry.get_string("Desktop Entry", "Exec")) == command
    return False


def _has_sddm_session(uid: int, username: str, service: str, connection) -> bool:
    """A live SDDM session makes a carried-over launch command ambiguous.

    SDDM never returns to a closing session, as after signing out.
    """
    sessions, = _call(connection, LOGIN_PATH, LOGIN_NAME + ".Manager", "ListSessions",
                      GLib.Variant("()", ()), "(a(susso))", destination=LOGIN_NAME).unpack()
    for _session_id, listed_uid, name, _seat, path in sessions:
        if name != username and listed_uid != uid:
            continue
        session, = _call(connection, path, PROPERTIES_INTERFACE, "GetAll",
                         GLib.Variant("(s)", (LOGIN_SESSION_INTERFACE,)), "(a{sv})",
                         destination=LOGIN_NAME).unpack()
        observed_service = session["Service"]
        if type(observed_service) is not str or not observed_service:
            raise ValueError("unverified SDDM session service")
        if observed_service == service and session["State"] != "closing":
            return True
    return False


def _sddm_outcome(uid: int, username: str, service: str, connection, step: str,
                  command: bytes | None, desktop: str, kind: str) -> AuthenticationOutcome:
    if not SDDM.admits_limited_desktop():
        return AuthenticationOutcome.REFUSED
    if command is None:
        if step != ACCOUNT:
            raise ValueError("SDDM return outside the account step")
        retained = verified_return(connection, uid, username, service)
        if retained is None or (retained.uid, retained.service) != (uid, service):
            raise ValueError("unverified SDDM return")
        session_id, timestamp = retained.session_id, retained.started_monotonic
    else:
        if step == ACCOUNT:
            if not verify_fresh_start(connection, uid, username, service):
                raise ValueError("unverified SDDM sign-in")
            outcome = _time_outcome(uid, connection)
            return AuthenticationOutcome.FRESH_ALLOWED if outcome == AuthenticationOutcome.ALLOWED else outcome
        # SDDM sets the entry's id and type from the system session in the
        # session PAM environment. The native module forwards only those two
        # values, before a session environment module can change them.
        if (desktop not in SDDM.desktops or kind != SESSION_TYPE
                or not _sddm_wayland_command(desktop, command)
                or _has_sddm_session(uid, username, service, connection)):
            raise ValueError("unverified SDDM desktop")
        session_id, timestamp = "", 0

    # The broker revalidates the bound session and usable time at handoff
    # under the same transaction as grant activation and app reconciliation.
    if _broker(connection, "EnterDesktopForService", uid, entry=(service, session_id, timestamp)):
        return AuthenticationOutcome.ALLOWED
    return AuthenticationOutcome.DENIED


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
    if not automatic_sign_in and login_manager(service) is None:
        return AuthenticationOutcome.UNPAIRED
    try:
        identity = pwd.getpwnam(username)
        if identity.pw_name != username or not 0 <= identity.pw_uid <= UINT32_MAX:
            raise ValueError("unverified account")
        if SDDM.signs_in(service) and step in (ACCOUNT, ENTER) and pam_uid != str(identity.pw_uid):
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
        if SDDM.signs_in(service):
            attempt = _sddm_attempt(username)
            if step == AUTHENTICATE:
                _broker(connection, "RecoverChildGrants", identity.pw_uid)
                return _time_outcome(identity.pw_uid, connection)
            return _sddm_outcome(identity.pw_uid, username, service, connection, step, attempt, desktop, kind)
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


def _broker(connection, method: str, uid: int, *, entry: tuple[str, str, int] | None = None) -> bool:
    if entry is None:
        target = GLib.Variant("(u)", (uid,))
    else:
        # Start the deadline before GDBus starts its wait. Boot time also
        # expires an attempt that was still blocked when the machine slept.
        deadline = time.clock_gettime_ns(time.CLOCK_BOOTTIME) + EXTENSION_RECOVERY_TIMEOUT_MS * 1_000_000
        target = GLib.Variant("(usstt)", (uid, *entry, deadline))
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
    if arguments == ["--observe-sddm-greeter"]:
        # An optional root pam_exec session hook after greeter registration.
        # Its failure refuses limited children at this greeter, which can
        # still start.
        if (os.environ.get("PAM_SERVICE"), os.environ.get("PAM_TYPE"), os.environ.get("PAM_USER")) != (
                "sddm-greeter", "open_session", "sddm"):
            return 1
        try:
            return 0 if observe_greeter(Gio.bus_get_sync(Gio.BusType.SYSTEM, None)) else 1
        except (GLib.Error, OSError, ValueError):
            return 1
    if len(arguments) == 1 and arguments[0] in STEPS:
        step = STEPS[arguments[0]]
        service = os.environ.get("PAM_SERVICE", "")
        selection = ({"desktop": os.environ.get("DESKTOP_SESSION", ""),
                      "kind": os.environ.get("XDG_SESSION_TYPE", "")}
                     if step == ENTER and SDDM.signs_in(service) else {})
        if step in (ACCOUNT, ENTER) and SDDM.signs_in(service):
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
