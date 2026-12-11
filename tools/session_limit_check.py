#!/usr/bin/python3
"""Tell PAM whether this account check can skip session-time enforcement."""

from __future__ import annotations

import os
import pwd
import sys
import syslog
from enum import IntEnum

import gi

gi.require_version("Gio", "2.0")
gi.require_version("Malcontent", "0")
from gi.repository import Gio, GLib, Malcontent

sys.path.append("/usr/lib/oh-no-parent-control/broker")
from oh_no_parent_control.desktops import login_manager, paired_session  # noqa: E402
from oh_no_parent_control.sddm_return import observe_greeter  # noqa: E402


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
# The PAM step that runs the helper.
AUTHENTICATE, ACCOUNT, ENTER = "authenticate", "account", "enter"


class AuthenticationOutcome(IntEnum):
    ALLOWED = 0
    DENIED = 1
    ERROR = 2
    # Not a paired login manager: the PAM module applies the limited-child rule.
    UNPAIRED = 3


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

    The gate refuses a limited child only under a manager that relies on it.
    Another manager's own hook has already decided the desktop.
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
    return 0 if manager is not None and not manager.gate_refuses else 1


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


def desktop_outcome(username: str, service: str, connection=None, now=None, *,
                    step: str = AUTHENTICATE) -> AuthenticationOutcome:
    """Classify a paired sign-in or unlock at one PAM step.

    GDM refuses an unlock only on an authentication failure, so that step
    waits for a change or recovery in progress and checks the time left. The
    account step follows a successful authentication. It enters a retained
    desktop at once. Before a fresh session it only checks the time. The
    session step calls the broker after the session type check. The desktop
    gate can still refuse the final selection. After the broker attempts app
    enforcement, the helper rechecks the retained session and usable time.
    """
    if login_manager(service) is None:
        return AuthenticationOutcome.UNPAIRED
    if not username:
        return AuthenticationOutcome.ERROR
    try:
        identity = pwd.getpwnam(username)
    except KeyError:
        return AuthenticationOutcome.ERROR
    if identity.pw_name != username or not 0 <= identity.pw_uid <= UINT32_MAX:
        return AuthenticationOutcome.ERROR
    # Root must remain a recovery path. The PAM profile separately skips the
    # kiosk account and administrators without consulting this helper.
    if identity.pw_uid == 0:
        return AuthenticationOutcome.ALLOWED

    try:
        if connection is None:
            connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        outcome, enabled, _ = _malcontent_outcome(identity.pw_uid, connection, now)
        if outcome != AuthenticationOutcome.ALLOWED or not enabled:
            return outcome
        retained = retained_session(identity.pw_uid, service, connection) if step == ACCOUNT else None
        if step == AUTHENTICATE:
            _broker(connection, "RecoverChildExtension", identity.pw_uid)
        elif step == ENTER or retained is not None:
            if not _broker(connection, "EnterDesktop", identity.pw_uid):
                return AuthenticationOutcome.DENIED
            if retained is not None and retained_session(identity.pw_uid, service, connection) != retained:
                return AuthenticationOutcome.ERROR  # A different session now.
        # The wait can outlast a grant or use up the daily allowance.
        return _time_outcome(identity.pw_uid, connection)
    except (GLib.Error, OSError, OverflowError, RuntimeError, TypeError, ValueError, KeyError, IndexError):
        return AuthenticationOutcome.ERROR


def _broker(connection, method: str, uid: int) -> bool:
    allowed, = connection.call_sync(
        BROKER_NAME, BROKER_PATH, BROKER_NAME, method, GLib.Variant("(u)", (uid,)),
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
        return AuthenticationOutcome.ERROR, False, 0
    if allowed:
        return AuthenticationOutcome.ALLOWED, enabled, remaining if extension_active else 0
    denied = enabled and remaining == 0
    return AuthenticationOutcome.DENIED if denied else AuthenticationOutcome.ERROR, enabled, 0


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
        return AuthenticationOutcome.ERROR
    return AuthenticationOutcome.ALLOWED if total > 0 else AuthenticationOutcome.DENIED


def _log_outcome(outcome: AuthenticationOutcome, *, step: str) -> None:
    labels = {
        AuthenticationOutcome.ALLOWED: "accepted",
        AuthenticationOutcome.DENIED: "denied-no-time",
        AuthenticationOutcome.ERROR: "denied-check-error",
    }
    syslog.syslog(
        syslog.LOG_INFO if outcome == AuthenticationOutcome.ALLOWED
        else syslog.LOG_WARNING,
        f"onpc.session-limit {STEP_LABELS[step]} outcome={labels[outcome]} target=[Child user]",
    )


STEPS = {"--authenticate": AUTHENTICATE, "--account": ACCOUNT, "--enter": ENTER}
STEP_LABELS = {AUTHENTICATE: "authentication", ACCOUNT: "account", ENTER: "entry"}


def main(arguments=None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if arguments == ["--observe-sddm-greeter"]:
        # An optional root pam_exec session hook after greeter registration.
        # Its failure prevents verified returns, while the greeter can start.
        if (os.environ.get("PAM_SERVICE"), os.environ.get("PAM_TYPE"), os.environ.get("PAM_USER")) != (
                "sddm-greeter", "open_session", "sddm"):
            return 1
        try:
            return 0 if observe_greeter(Gio.bus_get_sync(Gio.BusType.SYSTEM, None)) else 1
        except (GLib.Error, OSError, ValueError):
            return 1
    if len(arguments) == 1 and arguments[0] in STEPS:
        step = STEPS[arguments[0]]
        outcome = desktop_outcome(os.environ.get("PAM_USER", ""), os.environ.get("PAM_SERVICE", ""),
                                  step=step)
        if outcome != AuthenticationOutcome.UNPAIRED:
            _log_outcome(outcome, step=step)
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
