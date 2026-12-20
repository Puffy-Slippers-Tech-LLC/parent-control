import errno
import os
import re
import signal
import stat
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

import gi
import gi.repository
from gi.repository import Gio, GLib

from oh_no_parent_control import desktops, greeter_return
from tools import plasma_locker_check


# These unit checks supply session-limit results themselves. Do not require the
# installed product's Malcontent typelib just to import the helper on the host.
malcontent = SimpleNamespace(
    Manager=SimpleNamespace(new=mock.Mock(side_effect=AssertionError(
        "Each time-policy test must supply its own Malcontent manager"))),
    ManagerGetValueFlags=SimpleNamespace(NONE=0),
)
require_version = gi.require_version
with mock.patch.object(gi, "require_version", side_effect=lambda name, version:
                       None if name == "Malcontent" else require_version(name, version)), \
        mock.patch.dict(gi.repository.__dict__, Malcontent=malcontent):
    from tools import session_limit_check


@pytest.fixture(autouse=True)
def journal(monkeypatch):
    log = mock.Mock()
    monkeypatch.setattr(session_limit_check.syslog, "syslog", log)
    return log


class Reply:
    def __init__(self, value):
        self.value = value

    def unpack(self):
        return self.value


@pytest.fixture
def locker_entry(monkeypatch):
    session = SimpleNamespace(uid=1002, service="sddm", session_id="3", started_monotonic=140)
    authority = mock.Mock()
    authority.locker_session.side_effect = (session, session)
    connection = mock.Mock()
    transport = SimpleNamespace(read=mock.Mock(return_value=b"P"), write=mock.Mock())
    monkeypatch.setattr(plasma_locker_check, "os", transport)
    monkeypatch.setattr(plasma_locker_check, "time",
                        SimpleNamespace(CLOCK_BOOTTIME=42, clock_gettime_ns=lambda _clock: 10_000))
    monkeypatch.setattr(plasma_locker_check.Gio, "bus_get_sync", lambda *_args: connection)
    monkeypatch.setattr(plasma_locker_check, "LogindSessions", lambda _bus: authority)
    return session, authority, connection, transport


@pytest.mark.parametrize("allowed,expected", [(True, b"A"), (False, b"D")])
def test_locker_entry_relays_only_the_verified_session_and_broker_result(locker_entry, allowed, expected):
    _, authority, connection, transport = locker_entry
    connection.call_sync.return_value = GLib.Variant("(b)", (allowed,))
    assert plasma_locker_check.verify_attempt(1002, 4321) == 0
    assert authority.locker_session.call_args_list == [mock.call(1002, 4321, timeout_seconds=5.0)] * 2
    args = connection.call_sync.call_args.args
    assert args[:4] == (plasma_locker_check.BROKER_NAME, plasma_locker_check.BROKER_PATH,
                        plasma_locker_check.BROKER_NAME, "EnterLockedDesktop")
    assert args[4].get_type_string() == "(usstut)"
    assert args[4].unpack() == (1002, "sddm", "3", 140, 4321, 120_000_010_000)
    assert transport.write.call_args_list == [mock.call(1, b"R"), mock.call(1, expected)]


def test_locker_entry_refuses_a_session_change_during_native_authentication(locker_entry):
    session, authority, connection, transport = locker_entry
    replacement = SimpleNamespace(**vars(session))
    replacement.session_id = "4"
    authority.locker_session.side_effect = (session, replacement)
    with pytest.raises(ValueError, match="session changed"):
        plasma_locker_check.verify_attempt(1002, 4321)
    connection.call_sync.assert_not_called()
    transport.write.assert_called_once_with(1, b"R")


def test_locker_entry_does_not_report_broker_errors_as_exhaustion(locker_entry):
    _, _, connection, transport = locker_entry
    connection.call_sync.side_effect = GLib.Error("authority unavailable")
    with pytest.raises(GLib.Error):
        plasma_locker_check.verify_attempt(1002, 4321)
    transport.write.assert_called_once_with(1, b"R")


@pytest.fixture
def bridge(monkeypatch):
    """Only doubles: no system bus, PAM session, account or process is changed."""
    monkeypatch.setattr(session_limit_check.os, "getuid", lambda: 0)
    monkeypatch.setattr(session_limit_check.os, "geteuid", lambda: 0)
    parent = mock.Mock(return_value=4321)
    monkeypatch.setattr(session_limit_check.os, "getppid", parent)
    monkeypatch.setattr(session_limit_check.pwd, "getpwnam", lambda user:
                        SimpleNamespace(pw_name="child", pw_uid=1002))
    unit = {"Transient": True}
    properties = {
        "MainPID": 4321, "User": "1002", "PAMName": "login",
        "ExecStart": [("systemd-stdio-bridge",
                       ["systemd-stdio-bridge", "--user", "--quiet"],
                       False, 0, 0, 0, 0, 4321, 0, 0)],
    }
    path = "/org/freedesktop/systemd1/unit/run_2dbridge_2eservice"

    def call(destination, object_path, interface, method, parameters, reply_type,
             flags, timeout, cancellable):
        assert destination == session_limit_check.SYSTEMD_NAME
        assert timeout == 3000 and cancellable is None
        if method == "GetUnitByPID":
            assert object_path == session_limit_check.SYSTEMD_PATH
            assert interface == destination + ".Manager"
            assert parameters.unpack() == (4321,)
            return GLib.Variant("(o)", (path,))
        assert method == "GetAll" and object_path == path
        assert interface == session_limit_check.PROPERTIES_INTERFACE
        if parameters.unpack() == (session_limit_check.SYSTEMD_UNIT_INTERFACE,):
            return Reply((unit,))
        assert parameters.unpack() == (session_limit_check.SYSTEMD_SERVICE_INTERFACE,)
        return Reply((properties,))

    connection = SimpleNamespace(call_sync=mock.Mock(side_effect=call))
    monkeypatch.setattr(session_limit_check.Gio, "bus_get_sync", lambda *args: connection)
    return SimpleNamespace(unit=unit, properties=properties, parent=parent,
                           connection=connection)


@pytest.mark.parametrize("user", ["child", "1002"])
@pytest.mark.parametrize("executable", ["/usr/bin/systemd-stdio-bridge", "systemd-stdio-bridge"])
@pytest.mark.parametrize("argv0", ["/usr/bin/systemd-stdio-bridge", "systemd-stdio-bridge"])
def test_exhausted_child_keeps_systemd_administrative_bus_access(
        bridge, monkeypatch, user, executable, argv0):
    bridge.properties["User"] = user
    command = bridge.properties["ExecStart"][0]
    bridge.properties["ExecStart"] = [
        (executable, [argv0, "--user", "--quiet"], *command[2:]),
    ]
    monkeypatch.setenv("PAM_USER", "child")
    monkeypatch.setenv("PAM_SERVICE", "login")
    policy = mock.Mock(return_value=False)  # Child remains restricted with no time.
    monkeypatch.setattr(session_limit_check, "is_confirmed_unrestricted", policy)
    assert session_limit_check.main([]) == 0
    policy.assert_not_called()


@pytest.mark.parametrize("executable", ["/usr/bin/systemd-stdio-bridge", "systemd-stdio-bridge"])
def test_bridge_accepts_systemd_property_wire_types(bridge, executable):
    command = bridge.properties["ExecStart"][0]
    bridge.properties["ExecStart"] = [
        (executable, [executable, "--user", "--quiet"], *command[2:]),
    ]
    call = bridge.connection.call_sync.side_effect
    signatures = {"Transient": "b", "MainPID": "u", "User": "s", "PAMName": "s",
                  "ExecStart": "a(sasbttttuii)"}

    def wire_reply(*args):
        reply = call(*args)
        if args[3] == "GetAll":
            values = {key: GLib.Variant(signatures[key], value)
                      for key, value in reply.unpack()[0].items()}
            return GLib.Variant("(a{sv})", (values,))
        return reply

    bridge.connection.call_sync.side_effect = wire_reply
    assert session_limit_check.is_systemd_user_bus_bridge("child", "login")


@pytest.mark.parametrize("executable", [
    "./systemd-stdio-bridge", "subdir/systemd-stdio-bridge",
    "/usr/local/bin/systemd-stdio-bridge", "systemd-stdio-bridge-extra", "",
])
def test_other_executable_paths_do_not_gain_the_basename_exception(bridge, executable):
    command = bridge.properties["ExecStart"][0]
    bridge.properties["ExecStart"] = [(executable, *command[1:])]
    assert not session_limit_check.is_systemd_user_bus_bridge("child", "login")


@pytest.mark.parametrize("key,value", [
    ("MainPID", 4322), ("MainPID", 0), ("User", "other-child"),
    ("PAMName", "sshd"), ("ExecStart", []),
    ("ExecStart", [("/bin/sh", ["/bin/sh", "-c", "systemd-stdio-bridge --user --quiet"])]),
    ("ExecStart", [("/tmp/systemd-stdio-bridge", ["systemd-stdio-bridge", "--user", "--quiet"])]),
    ("ExecStart", [("/usr/bin/systemd-stdio-bridge", ["systemd-stdio-bridge", "--system", "--quiet"])]),
    ("ExecStart", [("/usr/bin/systemd-stdio-bridge", ["systemd-stdio-bridge", "--user", "--quiet", "extra"])]),
    ("ExecStart", [()]), ("ExecStart", None),
])
def test_other_commands_and_parent_identities_keep_time_enforcement(bridge, monkeypatch, key, value):
    bridge.properties[key] = value
    monkeypatch.setenv("PAM_USER", "child")
    monkeypatch.setenv("PAM_SERVICE", "login")
    monkeypatch.setattr(session_limit_check, "is_confirmed_unrestricted", lambda user: False)
    assert session_limit_check.main([]) == 1


@pytest.mark.parametrize("key", ["MainPID", "User", "PAMName", "ExecStart"])
def test_missing_systemd_properties_do_not_exempt_a_session(bridge, key):
    del bridge.properties[key]
    assert not session_limit_check.is_systemd_user_bus_bridge("child", "login")


@pytest.mark.parametrize("transient", [False, None, "true"])
def test_only_transient_system_services_qualify(bridge, transient):
    bridge.unit["Transient"] = transient
    assert not session_limit_check.is_systemd_user_bus_bridge("child", "login")


@pytest.mark.parametrize("service", ["gdm-password", "sshd", "sudo", "systemd-user", ""])
def test_other_pam_services_never_receive_the_bridge_exception(bridge, service):
    assert not session_limit_check.is_systemd_user_bus_bridge("child", service)
    bridge.connection.call_sync.assert_not_called()


@pytest.mark.parametrize("credential", ["getuid", "geteuid"])
def test_unprivileged_helpers_cannot_request_the_exception(bridge, monkeypatch, credential):
    monkeypatch.setattr(session_limit_check.os, credential, lambda: 1002)
    assert not session_limit_check.is_systemd_user_bus_bridge("child", "login")
    bridge.connection.call_sync.assert_not_called()


@pytest.mark.parametrize("user", ["", "unknown-child", "oh-no-parent-control"])
def test_unverified_or_kiosk_identity_is_not_exempted(bridge, user):
    assert not session_limit_check.is_systemd_user_bus_bridge(user, "login")
    bridge.connection.call_sync.assert_not_called()


@pytest.mark.parametrize("step", [0, 1, 2])
def test_system_manager_query_failure_keeps_time_enforcement(bridge, step):
    call = bridge.connection.call_sync.side_effect
    calls = 0

    def fail(*args):
        nonlocal calls
        calls += 1
        if calls == step + 1:
            raise GLib.Error("system manager unavailable")
        return call(*args)

    bridge.connection.call_sync.side_effect = fail
    assert not session_limit_check.is_systemd_user_bus_bridge("child", "login")


@pytest.mark.parametrize("parents", [[1], [4321, 1]])
def test_orphaned_helper_cannot_use_a_previous_parent_unit(bridge, parents):
    bridge.parent.side_effect = parents
    assert not session_limit_check.is_systemd_user_bus_bridge("child", "login")


def desktop(session_id="3", service="gdm-password", desktop="ubuntu", started=1_000, **changes):
    """logind's view of one of the child's sessions."""
    return {"Id": session_id, "User": (1002, "/org/freedesktop/login1/user/_1002"), "Class": "user",
            "Remote": False, "State": "online", "Service": service, "Desktop": desktop,
            "Type": "wayland", "Timestamp": started, **changes}


AUTHENTICATE, ACCOUNT, ENTER = (session_limit_check.AUTHENTICATE, session_limit_check.ACCOUNT,
                                session_limit_check.ENTER)


@pytest.fixture
def gdm(monkeypatch):
    """A child, Malcontent's answers, logind's sessions and the broker's replies by method name."""
    monkeypatch.setattr(session_limit_check.pwd, "getpwnam",
                        lambda name: SimpleNamespace(pw_name=name, pw_uid=1002))
    # sessions: one list of the child's sessions per logind lookup; the last one repeats.
    state = SimpleNamespace(malcontent=[(True, 120, True, False)], time=(45, 0, 0, 45),
                            recovery=True, entry=True, bound_service="sddm", bound_session=("", 0),
                            helper_started=250_000_000,
                            sessions=[[]], calls=[])

    def check_time_remaining(_now, used):
        assert used == 0
        return state.malcontent.pop(0) if len(state.malcontent) > 1 else state.malcontent[0]

    manager = mock.Mock()
    manager.get_session_limits.return_value.check_time_remaining = check_time_remaining
    monkeypatch.setattr(session_limit_check.Malcontent.Manager, "new", lambda bus: manager)

    def logind(path, method, parameters):
        if method == "GetUser":
            current = state.sessions.pop(0) if len(state.sessions) > 1 else state.sessions[0]
            if isinstance(current, Exception):
                raise current
            state.current = {f"/session/{session['Id']}": session for session in current}
            assert (path, parameters.unpack()) == (session_limit_check.LOGIN_PATH, (1002,))
            if not current:
                raise Gio.DBusError.new_for_dbus_error("org.freedesktop.login1.NoSuchUser", "no sessions")
            return GLib.Variant("(o)", ("/org/freedesktop/login1/user/_1002",))
        if method == "Get":
            if parameters.unpack() == (session_limit_check.LOGIN_SESSION_INTERFACE, "Service"):
                return GLib.Variant("(v)", (GLib.Variant("s", state.current[path]["Service"]),))
            assert parameters.unpack() == (session_limit_check.LOGIN_USER_INTERFACE, "Sessions")
            return GLib.Variant("(v)", (GLib.Variant("a(so)", [
                (session["Id"], path) for path, session in state.current.items()]),))
        assert (method, parameters.unpack()) == ("GetAll", (session_limit_check.LOGIN_SESSION_INTERFACE,))
        session = state.current[path]
        types = {"User": "(uo)", "Remote": "b", "Timestamp": "t", "TimestampMonotonic": "t"}
        return GLib.Variant("(a{sv})", ({name: GLib.Variant(types.get(name, "s"), value)
                                         for name, value in session.items()},))

    def call(destination, path, interface, method, parameters, reply_type, flags, timeout, _cancellable):
        state.calls.append(method)
        if destination == session_limit_check.LOGIN_NAME:
            return logind(path, method, parameters)
        assert (destination, path, interface) == (
            session_limit_check.BROKER_NAME, session_limit_check.BROKER_PATH, session_limit_check.BROKER_NAME)
        uid, value, signature, expected_timeout = {
            "GetTimeStatus": ((1002, 0), state.time, "(uuuu)", 35_000),
            "RecoverChildExtension": ((1002,), state.recovery, "(b)", 120_000),
            "RecoverChildGrants": ((1002,), state.recovery, "(b)", 120_000),
            "EnterDesktop": ((1002,), state.entry, "(b)", 120_000),
            "EnterDesktopForService": ((1002, state.bound_service, *state.bound_session,
                                        state.helper_started, 121_000_000_000),
                                       state.entry, "(b)", 120_000),
        }[method]
        assert (parameters.unpack(), reply_type.dup_string(), timeout) == (uid, signature, expected_timeout)
        assert flags == session_limit_check.Gio.DBusCallFlags.NONE
        if value is None:
            raise GLib.Error("unavailable")
        if callable(value):
            value = value()
        return GLib.Variant(signature, value if isinstance(value, tuple) else (value,))

    connection = mock.Mock(call_sync=call)
    state.connection = connection
    monkeypatch.setattr(session_limit_check.Gio, "bus_get_sync", lambda *_args: connection)

    def outcome(*, step=AUTHENTICATE, service="gdm-password"):
        monkeypatch.setenv("PAM_USER", "child")
        monkeypatch.setenv("PAM_SERVICE", service)
        return session_limit_check.AuthenticationOutcome(session_limit_check.main([f"--{step}"])).name

    state.outcome = outcome
    return state


@pytest.mark.parametrize("status,expected", [
    ((0, 0, 0, 0), "DENIED"),
    ((45, 0, 0, 45), "ALLOWED"),
    ((0, 60, 0, 60), "ALLOWED"),
    ((0, 0, 0, 120), "ERROR"),
    (None, "ERROR"),
])
def test_gdm_nonzero_daily_allowance_counts_use(gdm, status, expected):
    gdm.time = status
    assert gdm.outcome() == expected
    # A change or recovery in progress finishes before the time is read. Only
    # the entry step after accepted credentials closes apps, so a wrong password closes nothing.
    assert gdm.calls == ["RecoverChildExtension", "GetTimeStatus"]


def test_gdm_recovery_failure_or_expired_grant_refuses_login(gdm):
    gdm.malcontent = [(True, 1, True, True), (False, 0, True, False)]
    assert gdm.outcome() == "DENIED"
    gdm.malcontent = [(True, 1, True, True)]
    gdm.recovery = None
    assert gdm.outcome() == "ERROR"
    assert gdm.calls == ["RecoverChildExtension"] * 2


@pytest.mark.parametrize("step", [AUTHENTICATE, ACCOUNT, ENTER])
@pytest.mark.parametrize("malcontent,expected", [
    ((False, 0, True, False), "DENIED"),   # Outside the allowed hours, or no allowance and no grant.
    ((False, 300, True, False), "ERROR"),
    ((True, 120, False, False), "ALLOWED"),
])
def test_malcontents_own_check_comes_before_any_change(gdm, step, malcontent, expected):
    gdm.malcontent = [malcontent]
    assert gdm.outcome(step=step) == expected
    assert gdm.calls == []


@pytest.mark.parametrize("status,expected", [((45, 0, 0, 45), "ALLOWED"), ((0, 0, 0, 0), "DENIED")])
def test_account_step_before_a_fresh_session_only_checks_the_time(gdm, status, expected):
    """A desktop or session type refused later must find any saved grant unstarted."""
    gdm.time = status
    assert gdm.outcome(step=ACCOUNT) == expected
    assert gdm.calls == ["GetUser", "GetTimeStatus"]


@pytest.mark.parametrize("session", [
    desktop(service="sshd"), desktop(service="gdm-launch-environment"), desktop(Remote=True),
    desktop(State="closing"), desktop(Class="greeter"), desktop(Type="x11"), desktop(desktop="plasma"),
    desktop(User=(1003, "/org/freedesktop/login1/user/_1003")),
])
def test_only_a_live_paired_desktop_counts_as_retained(gdm, session):
    gdm.sessions = [[session]]
    assert gdm.outcome(step=ACCOUNT) == "ALLOWED"
    assert "EnterDesktop" not in gdm.calls


@pytest.mark.parametrize("entry,expected", [(True, "ALLOWED"), (False, "DENIED"), (None, "ERROR")])
def test_unlocking_or_returning_enters_the_retained_desktop(gdm, entry, expected):
    """After authentication and account validation, bound to the session, rechecked at handoff."""
    gdm.sessions = [[desktop(service="gdm-fingerprint", desktop="")]]
    gdm.entry = entry
    assert gdm.outcome(step=ACCOUNT) == expected
    lookup = ["GetUser", "Get", "GetAll"]
    assert gdm.calls == lookup + ["EnterDesktop"] + (lookup + ["GetTimeStatus"]) * (entry is True)


@pytest.mark.parametrize("after", [
    [], [desktop(session_id="4")], [desktop(started=2_000)], [desktop(State="closing")],
    GLib.Error("unavailable")])
def test_a_retained_desktop_replaced_while_entering_is_refused(gdm, after):
    gdm.sessions = [[desktop()], after]
    assert gdm.outcome(step=ACCOUNT) == "ERROR"
    assert gdm.calls.count("EnterDesktop") == 1 and "GetTimeStatus" not in gdm.calls


def test_an_unverifiable_retained_desktop_is_refused_before_entering(gdm):
    gdm.sessions = [GLib.Error("unavailable")]
    assert gdm.outcome(step=ACCOUNT) == "ERROR"
    assert gdm.calls == ["GetUser"]


# A failed broker call leaves the helper unable to verify admission.
@pytest.mark.parametrize("entry,expected", [(True, "ALLOWED"), (False, "DENIED"), (None, "ERROR")])
def test_entering_a_fresh_session_starts_the_saved_grant_once(gdm, entry, expected):
    gdm.entry = entry
    assert gdm.outcome(step=ENTER) == expected
    assert gdm.calls == ["EnterDesktop"] + ["GetTimeStatus"] * (entry is True)


@pytest.mark.parametrize("status,expected", [((0, 0, 0, 0), "DENIED"), (None, "ERROR")])
def test_entry_rechecks_the_time_at_handoff(gdm, status, expected):
    """After the broker's wait, daily time may be used up or unavailable."""
    gdm.time = status
    assert gdm.outcome(step=ENTER) == expected
    assert gdm.calls == ["EnterDesktop", "GetTimeStatus"]


@pytest.mark.parametrize("handoff,expected", [
    ((True, 60, True, True), "ALLOWED"),
    ((False, 0, True, False), "DENIED"),
])
def test_entry_rechecks_the_active_grant_at_handoff(gdm, handoff, expected):
    # Malcontent can verify grant-only admission without a separate daily usage call.
    gdm.malcontent = [(True, 120, True, True), handoff]
    assert gdm.outcome(step=ENTER) == expected
    assert gdm.calls == ["EnterDesktop"]


@pytest.mark.parametrize("step", [AUTHENTICATE, ACCOUNT, ENTER])
@pytest.mark.parametrize("service,checked", [
    ("gdm-password", True), ("gdm-fingerprint", True), ("gdm-smartcard", True),
    ("gdm-smartcard-sssd-or-password", True),
    ("gdm-launch-environment", False), ("gdm", False), ("login", False), ("sudo", False), ("", False),
    ("sddm", False), ("plasmalogin", False),
])
def test_every_paired_sign_in_gets_the_same_checks(gdm, sddm_hooks, step, service, checked):
    """Plasma managers require their installed hooks."""
    assert gdm.outcome(step=step, service=service) == ("ALLOWED" if checked else "UNPAIRED")
    assert bool(gdm.calls) is checked


@pytest.mark.parametrize("service", ["gdm-autologin", "sddm-autologin", "plasmalogin-autologin"])
def test_automatic_sign_in_refuses_only_limited_accounts(gdm, sddm_hooks, service):
    sddm_hooks.touch()
    for step in (AUTHENTICATE, ACCOUNT, ENTER):
        assert gdm.outcome(step=step, service=service) == "REFUSED"
    gdm.malcontent = [(True, 120, False, False)]
    for step in (AUTHENTICATE, ACCOUNT, ENTER):
        assert gdm.outcome(step=step, service=service) == "ALLOWED"
    assert gdm.calls == []


def test_gdm_password_still_restores_a_desktop_from_earlier_automatic_sign_in(gdm, monkeypatch):
    monkeypatch.setattr(desktops, "_read_os_release", lambda: "ID=fedora\n")
    gdm.sessions = [[desktop(service="gdm-autologin")]]
    assert gdm.outcome(step=ACCOUNT) == "ALLOWED"
    assert "EnterDesktop" in gdm.calls


@pytest.mark.parametrize("service,checked", [
    ("sddm", True), ("sddm-greeter", False), ("sddm-autologin", False)])
def test_installed_sddm_hooks_pair_only_its_sign_in_service(sddm_hooks, service, checked):
    sddm_hooks.touch()
    assert bool(session_limit_check.login_manager(service)) is checked


def test_a_desktop_from_another_login_manager_is_not_retained(gdm, sddm_hooks):
    sddm_hooks.touch()
    gdm.sessions = [[desktop(service="sddm", desktop="KDE")]]
    assert gdm.outcome(step=ACCOUNT) == "ALLOWED"
    assert "EnterDesktop" not in gdm.calls


@pytest.fixture
def wayland_entries(monkeypatch, tmp_path):
    overrides, vendor = tmp_path / "overrides", tmp_path / "vendor"
    overrides.mkdir()
    vendor.mkdir()
    monkeypatch.setattr(session_limit_check, "WAYLAND_SESSION_DIRS", (overrides, vendor))
    protected = {overrides, vendor, *tmp_path.parents, tmp_path}
    lstat = Path.lstat
    monkeypatch.setattr(Path, "lstat", lambda path:
                        SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755)
                        if path in protected else lstat(path))

    def root_fstat(fd):
        return SimpleNamespace(st_uid=0, st_mode=os.fstat(fd).st_mode)

    monkeypatch.setattr(greeter_return, "fstat", root_fstat)
    return overrides / "plasma.desktop", vendor / "plasma.desktop"


@pytest.fixture
def plasma_entry(monkeypatch, gdm, wayland_entries):
    def configure(hook, service, selection, command):
        hook.touch()
        wayland_entries[1].write_bytes(b"[Desktop Entry]\nExec=" + command + b"\n")
        wayland_entries[1].chmod(0o644)
        gdm.bound_service = service
        gdm.selection = selection
        gdm.command = command
        gdm.helper_attempt = mock.Mock(side_effect=lambda *_: (gdm.command, gdm.helper_started))
        monkeypatch.setattr(session_limit_check, "helper_attempt", gdm.helper_attempt)
        monkeypatch.setattr(session_limit_check.time, "clock_gettime_ns", lambda _: 1_000_000_000)
        gdm.verify_fresh = mock.Mock(return_value=True)
        gdm.verify_return = mock.Mock(return_value=None)
        monkeypatch.setattr(session_limit_check, "verify_fresh_start", gdm.verify_fresh)
        monkeypatch.setattr(session_limit_check, "verified_return", gdm.verify_return)
        gdm.verify_command = mock.Mock(wraps=session_limit_check._wayland_command)
        monkeypatch.setattr(session_limit_check, "_wayland_command", gdm.verify_command)
        monkeypatch.setenv("DESKTOP_SESSION", selection)
        monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
        monkeypatch.setenv("ONPC_PAM_UID", "1002")
        gdm.pam_parent = mock.Mock(return_value=2345)
        gdm.prctl = mock.Mock(return_value=0)
        monkeypatch.setenv("ONPC_PAM_PID", "2345")
        monkeypatch.setattr(session_limit_check.os, "getppid", gdm.pam_parent)
        monkeypatch.setattr(session_limit_check, "CDLL", lambda *_args, **_kwargs:
                            SimpleNamespace(prctl=gdm.prctl))
        gdm.sign_in = lambda step: gdm.outcome(step=step, service=service)
        return gdm

    return configure


@pytest.fixture
def sddm(plasma_entry, sddm_hooks):
    return plasma_entry(sddm_hooks, "sddm", "plasma", b"/usr/bin/startplasma-wayland")


@pytest.fixture
def plasmalogin(plasma_entry, plasmalogin_hooks, wayland_entries):
    return plasma_entry(plasmalogin_hooks, "plasmalogin", str(wayland_entries[1]),
                        b"/usr/libexec/plasma-dbus-run-session-if-needed /usr/bin/startplasma-wayland")


def test_sddm_recovers_grants_without_activating_a_desktop_or_gnome_extension(sddm):
    assert sddm.sign_in(AUTHENTICATE) == "ALLOWED"
    sddm.helper_attempt.assert_called_once_with(desktops.login_manager("sddm"), "child")
    assert sddm.calls == ["RecoverChildGrants", "GetTimeStatus"]


def test_sddm_unrestricted_account_keeps_native_entry(sddm, monkeypatch):
    monkeypatch.setattr(desktops, "_read_os_release", lambda: "ID=fedora\n")
    sddm.malcontent = [(True, 120, False, False)]
    attempt = mock.Mock(side_effect=AssertionError("unrestricted accounts do not need session binding"))
    monkeypatch.setattr(session_limit_check, "helper_attempt", attempt)
    assert sddm.sign_in(ACCOUNT) == "ALLOWED"
    assert sddm.sign_in(ENTER) == "ALLOWED"
    attempt.assert_not_called()
    assert sddm.calls == []


@pytest.mark.parametrize("service", ["sddm", "plasmalogin"])
def test_plasma_fresh_account_checks_time_and_only_a_verified_entry_starts_saved_time(request, service):
    entry = request.getfixturevalue(service)
    manager = desktops.login_manager(service)
    assert entry.sign_in(ACCOUNT) == "FRESH_ALLOWED"
    assert entry.calls == ["GetTimeStatus"]
    entry.verify_fresh.assert_called_once_with(entry.connection, 1002, "child", service)
    account_checks = entry.verify_command.call_count
    assert entry.sign_in(ENTER) == "ALLOWED"
    assert entry.calls == ["GetTimeStatus", "EnterDesktopForService"]
    assert entry.verify_fresh.call_args_list == [mock.call(entry.connection, 1002, "child", service)] * 2
    # The account step finds the paired entry; the entry step checks the selection itself.
    assert entry.verify_command.call_args_list[account_checks:] == [
        mock.call(manager, entry.selection, entry.command)]
    assert entry.helper_attempt.call_args_list == [mock.call(manager, "child")] * 2
    assert entry.prctl.call_args_list == [
        mock.call(session_limit_check.PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0),
    ] * 2


@pytest.mark.parametrize("caller", ["missing", "reparented", "exits-during-setup", "cannot-arm"])
def test_plasma_refuses_caller_loss_before_connecting_to_the_broker(plasmalogin, monkeypatch, journal, caller):
    if caller == "missing":
        monkeypatch.delenv("ONPC_PAM_PID")
    elif caller == "reparented":
        # A live subreaper is also a different process from the PAM caller.
        plasmalogin.pam_parent.return_value = 42
    elif caller == "exits-during-setup":
        plasmalogin.pam_parent.side_effect = [2345, 1]
    else:
        plasmalogin.prctl.return_value = -1
        monkeypatch.setattr(session_limit_check, "get_errno", lambda: errno.EPERM)
    bus = mock.Mock(return_value=plasmalogin.connection)
    monkeypatch.setattr(session_limit_check.Gio, "bus_get_sync", bus)
    assert plasmalogin.sign_in(ENTER) == "ERROR"
    assert plasmalogin.prctl.call_count == int(caller in {"exits-during-setup", "cannot-arm"})
    plasmalogin.helper_attempt.assert_not_called()
    bus.assert_not_called()
    cause, outcome = (call.args[1] for call in journal.call_args_list)
    error_type = "PermissionError" if caller == "cannot-arm" else "ValueError"
    assert re.fullmatch(rf"onpc\.session-limit check service=plasmalogin error={error_type} "
                        r"category=other line=[1-9][0-9]*", cause)
    assert outcome == "onpc.session-limit entry outcome=denied-check-error service=plasmalogin target=[Child user]"


@pytest.mark.parametrize("step,replacement_uid", [(ACCOUNT, 1003), (ENTER, 1003), (ENTER, 0)])
def test_sddm_refuses_a_name_that_no_longer_resolves_to_the_pam_uid(sddm, monkeypatch, step, replacement_uid):
    if step == ENTER:
        assert sddm.sign_in(ACCOUNT) == "FRESH_ALLOWED"
        sddm.calls.clear()
    monkeypatch.setattr(session_limit_check.pwd, "getpwnam",
                        lambda name: SimpleNamespace(pw_name=name, pw_uid=replacement_uid))
    outcome = mock.Mock(return_value=(session_limit_check.AuthenticationOutcome.ALLOWED, False, 0))
    monkeypatch.setattr(session_limit_check, "_malcontent_outcome", outcome)
    assert sddm.sign_in(step) == "ERROR"
    outcome.assert_not_called()
    assert sddm.calls == []


@pytest.mark.parametrize("selection", [
    {"DESKTOP_SESSION": "other"}, {"XDG_SESSION_TYPE": "x11"}, {"DESKTOP_SESSION": ""},
    {},  # Valid entry id and type, but SDDM's carried-over command differs.
])
def test_sddm_refuses_an_unverified_entry_before_any_grant_activation(sddm, monkeypatch, selection):
    if not selection:
        sddm.command = b"/usr/bin/other-desktop"
    for name, value in selection.items():
        monkeypatch.setenv(name, value)
    assert sddm.sign_in(ENTER) == "ERROR"
    assert sddm.calls == []


@pytest.mark.parametrize("service", ["sddm", "plasmalogin"])
def test_plasma_account_refuses_another_desktop_before_the_greeter_remembers_it(request, journal, service):
    entry = request.getfixturevalue(service)
    entry.command = b"/usr/bin/gnome-session"  # The helper will launch another desktop's entry.
    assert entry.sign_in(ACCOUNT) == "REFUSED"
    assert entry.calls == ["GetTimeStatus"]
    assert [call.args[1] for call in journal.call_args_list] == [
        f"onpc.session-limit account outcome=denied-unsupported-route service={service} target=[Child user]"]
    # Without time left the child still gets the time-limit explanation.
    entry.time = (0, 0, 0, 0)
    assert entry.sign_in(ACCOUNT) == "DENIED"


@pytest.mark.parametrize("entry,expected", [(True, "ALLOWED"), (False, "DENIED"), (None, "ERROR")])
def test_plasma_return_binds_the_selected_session_and_obeys_brokers_handoff(plasmalogin, entry, expected):
    plasmalogin.command = None
    plasmalogin.bound_session = "3", 1_000
    plasmalogin.verify_return.return_value = greeter_return.VerifiedReturn(
        1002, "plasmalogin", *plasmalogin.bound_session)
    plasmalogin.entry = entry
    assert plasmalogin.sign_in(ACCOUNT) == expected
    plasmalogin.verify_return.assert_called_once_with(plasmalogin.connection, 1002, "child", "plasmalogin")
    assert plasmalogin.calls == ["EnterDesktopForService"]
    plasmalogin.verify_command.assert_not_called()


def test_plasma_login_refuses_the_other_managers_return(plasmalogin):
    plasmalogin.command = None
    plasmalogin.verify_return.return_value = greeter_return.VerifiedReturn(1002, "sddm", "3", 1_000)
    assert plasmalogin.sign_in(ACCOUNT) == "ERROR"
    assert plasmalogin.calls == []


def test_plasma_login_requires_fedora_for_limited_entry(plasmalogin, monkeypatch):
    monkeypatch.setattr(desktops, "_read_os_release", lambda: "ID=ubuntu\n")
    assert plasmalogin.sign_in(ACCOUNT) == "REFUSED"
    plasmalogin.helper_attempt.assert_not_called()
    assert plasmalogin.calls == []


def test_fedora_refresh_blocks_limited_entry_but_preserves_native_access(plasmalogin, plasmalogin_hooks):
    plasmalogin_hooks.with_suffix(".disabled").symlink_to("missing")
    assert plasmalogin.sign_in(ACCOUNT) == "REFUSED"
    assert plasmalogin.sign_in(ENTER) == "REFUSED"
    plasmalogin.malcontent = [(True, 120, False, False)]
    assert plasmalogin.sign_in(ACCOUNT) == "ALLOWED"
    assert plasmalogin.sign_in(ENTER) == "ALLOWED"
    plasmalogin.helper_attempt.assert_not_called()
    assert plasmalogin.calls == []


@pytest.mark.parametrize("retained", [False, True], ids=["fresh", "retained"])
@pytest.mark.parametrize("release,allowed", [
    ("ID='ubuntu'\n", True),
    ('ID="ubuntu"\nVARIANT_ID=kubuntu\n', True),  # Kubuntu's shared Ubuntu identity.
    ("ID=kubuntu\n", True),
    ("ID=fedora\n", False),
    ("ID=derivative\nID_LIKE=ubuntu\n", False),
    (None, False),
    ('ID="ubuntu\n', False),
], ids=["ubuntu", "kubuntu-shared-id", "kubuntu", "fedora", "ubuntu-like", "missing", "invalid"])
def test_sddm_requires_an_admitted_runtime_os(sddm, monkeypatch, retained, release, allowed):
    def read_os_release():
        if release is None:
            raise FileNotFoundError
        return release

    monkeypatch.setattr(desktops, "_read_os_release", read_os_release)
    if retained:
        sddm.command = None
        sddm.bound_session = "3", 1_000
        sddm.verify_return.return_value = greeter_return.VerifiedReturn(1002, "sddm", *sddm.bound_session)
        assert sddm.sign_in(ACCOUNT) == ("ALLOWED" if allowed else "REFUSED")
    else:
        assert sddm.sign_in(ACCOUNT) == ("FRESH_ALLOWED" if allowed else "REFUSED")
        assert sddm.sign_in(ENTER) == ("ALLOWED" if allowed else "REFUSED")
    assert ("EnterDesktopForService" in sddm.calls) is allowed
    # Even if new admission closes, the running session still needs enforcement.
    pairing = desktops.desktop_pairing("sddm", "KDE", "wayland")
    assert pairing.broker_records_use and pairing.broker_enforces_expiry


def test_runtime_identity_uses_only_the_trusted_system_release(monkeypatch, tmp_path):
    tmp_path = tmp_path.resolve()
    local, vendor = tmp_path / "etc-release", tmp_path / "vendor-release"
    monkeypatch.setattr(desktops, "OS_RELEASE_PATHS", (local, vendor))
    # Exercise real file lookup and permissions on an unprivileged test host.
    monkeypatch.setattr(desktops, "fstat", lambda fd: SimpleNamespace(st_uid=0, st_mode=os.fstat(fd).st_mode))
    monkeypatch.setattr(desktops, "lstat", lambda path: SimpleNamespace(st_uid=0, st_mode=os.lstat(path).st_mode))
    monkeypatch.setenv("ID", "ubuntu")
    vendor.write_text("ID=ubuntu\n", encoding="utf-8")
    vendor.chmod(0o644)
    assert desktops.SDDM.admits_limited_desktop()  # Standard vendor fallback.
    local.symlink_to(vendor.name)
    assert desktops.SDDM.admits_limited_desktop()  # Stock /etc link.
    local.unlink()
    other = tmp_path / "other-release"
    other.write_text("ID=ubuntu\n", encoding="utf-8")
    other.chmod(0o644)
    local.symlink_to(other.name)
    assert not desktops.SDDM.admits_limited_desktop()
    local.unlink()
    local.write_text("ID=fedora\nID_LIKE=ubuntu\n", encoding="utf-8")
    local.chmod(0o644)
    assert not desktops.SDDM.admits_limited_desktop()  # /etc overrides the vendor file.
    local.write_text("ID=ubuntu\nID=fedora\n", encoding="utf-8")
    assert not desktops.SDDM.admits_limited_desktop()
    local.write_text("ID=ubuntu\n", encoding="utf-8")
    local.chmod(0o666)
    assert not desktops.SDDM.admits_limited_desktop()
    local.chmod(0o644)

    def unreadable(path, *args, **kwargs):
        assert path == local  # Never try the vendor file after failure to read /etc.
        raise PermissionError

    monkeypatch.setattr(desktops, "open", unreadable, raising=False)
    assert not desktops.SDDM.admits_limited_desktop()


@pytest.mark.parametrize("command", [None, b"/usr/bin/startplasma-wayland"])
def test_sddm_refuses_an_attempt_without_evidence_even_if_the_session_vanished(sddm, command):
    sddm.command = command
    sddm.verify_fresh.return_value = False
    assert sddm.sign_in(ACCOUNT) == "ERROR"
    assert sddm.calls == []


def test_plasma_refuses_fresh_entry_if_the_greeter_evidence_changes_before_opening(plasmalogin):
    assert plasmalogin.sign_in(ACCOUNT) == "FRESH_ALLOWED"
    plasmalogin.verify_fresh.return_value = False
    assert plasmalogin.sign_in(ENTER) == "ERROR"
    assert plasmalogin.verify_fresh.call_count == 2
    assert plasmalogin.calls == ["GetTimeStatus"]


def test_first_greeter_after_boot_may_start_the_broker(monkeypatch, tmp_path, plasmalogin_hooks, journal):
    """Nothing else asks for the on-demand broker before the first greeter."""
    (tmp_path / "cmdline").write_bytes(
        b"plasmalogin-helper\0--socket\0/run/socket\0--id\0" +
        b"1\0--start\0greeter-command\0--user\0plasmalogin\0--greeter\0"
    )
    origin = mock.Mock(return_value=(tmp_path, 4321, 1))
    monkeypatch.setattr(greeter_return, "_helper_origin", origin)
    connection = mock.Mock()
    connection.call_sync.return_value = GLib.Variant("(b)", (True,))
    monkeypatch.setattr(session_limit_check.Gio, "bus_get_sync", lambda *_args: connection)
    for name, value in {
        "PAM_SERVICE": "plasmalogin-greeter", "PAM_TYPE": "close_session", "PAM_USER": "plasmalogin",
    }.items():
        monkeypatch.setenv(name, value)
    assert session_limit_check.main(["--observe-greeter"]) == 1  # Wrong PAM phase.
    monkeypatch.setenv("PAM_TYPE", "open_session")
    assert session_limit_check.main(["--observe-greeter"]) == 1  # Hook marker missing.
    plasmalogin_hooks.touch()
    monkeypatch.setenv("PAM_USER", "sddm")
    assert session_limit_check.main(["--observe-greeter"]) == 1  # Wrong account for this greeter.
    origin.assert_not_called()
    monkeypatch.setenv("PAM_USER", "plasmalogin")
    assert session_limit_check.main(["--observe-greeter"]) == 0
    origin.assert_called_once_with(desktops.login_manager("plasmalogin"))
    *call, flags, timeout, _cancellable = connection.call_sync.call_args.args
    assert (call[3], call[4].unpack()) == ("ObserveGreeter", ("plasmalogin-greeter", 4321))
    assert (flags, timeout) == (Gio.DBusCallFlags.NONE, 25_000)
    connection.call_sync.side_effect = Gio.DBusError.new_for_dbus_error(
        "org.freedesktop.DBus.Error.NoReply", "private-canary"
    )
    assert session_limit_check.main(["--observe-greeter"]) == 1  # The greeter still starts.
    *ignored, unavailable = (call.args[1] for call in journal.call_args_list)
    assert ignored == [
        "onpc.pam diagnostic stage=greeter-observation reason=unexpected-pam-type",
        "onpc.pam diagnostic stage=greeter-observation reason=unconfirmed",
        "onpc.pam diagnostic stage=greeter-observation reason=unconfirmed",
    ]
    assert re.fullmatch(r"onpc\.pam diagnostic stage=greeter-observation reason=check-error "
                        r"error=[A-Za-z]+ category=no-reply line=[1-9][0-9]*", unavailable)


def test_plasma_reads_only_the_paired_root_helper_attempt(monkeypatch, tmp_path):
    process = tmp_path / "4321"
    process.mkdir()
    helper = tmp_path / "plasmalogin-helper"
    other = tmp_path / "sddm-helper"
    helper.touch()
    other.touch()
    (process / "exe").symlink_to(helper)
    (process / "stat").write_bytes(b"4321 (plasmalogin-helper) S 5678 " + b"0 " * 17 + b"100\n")
    manager = replace(desktops.PLASMA_LOGIN, helper=helper)
    wrong_manager = replace(desktops.SDDM, helper=other)
    monkeypatch.setattr(greeter_return, "Path", lambda path: process if path == "/proc/4321" else None)
    monkeypatch.setattr(greeter_return.os, "getppid", lambda: 4321)
    monkeypatch.setattr(greeter_return.os, "getuid", lambda: 0)
    monkeypatch.setattr(greeter_return.os, "geteuid", lambda: 0)
    args = b"/usr/libexec/plasmalogin-helper\0--socket\0/run/socket\0--id\0" + b"1\0--user\0child\0"
    cmdline = process / "cmdline"
    cmdline.write_bytes(args)
    started = 100 * 1_000_000_000 // os.sysconf("SC_CLK_TCK")
    assert greeter_return.helper_attempt(manager, "child") == (None, started)
    cmdline.write_bytes(args + b"--start\0command\0")
    assert greeter_return.helper_attempt(manager, "child") == (b"command", started)
    with pytest.raises(ValueError):
        greeter_return.helper_attempt(wrong_manager, "child")
    with pytest.raises(ValueError):
        greeter_return.helper_attempt(manager, "another-child")
    monkeypatch.setattr(greeter_return.os, "geteuid", lambda: 1002)
    with pytest.raises(ValueError):
        greeter_return.helper_attempt(manager, "child")


def test_plasma_checks_the_effective_protected_wayland_entry(wayland_entries):
    override, vendor = wayland_entries
    stock = b"/usr/bin/startplasma-wayland"
    gated = b"/usr/libexec/oh-no-parent-control-session-gate " + stock
    override.write_bytes(b"[Desktop Entry]\nExec=" + gated + b"\n")
    vendor.write_bytes(b"[Desktop Entry]\nExec=" + stock + b"\n")
    override.chmod(0o644)
    vendor.chmod(0o644)
    check = session_limit_check._wayland_command
    assert check(desktops.SDDM, "plasma", gated)
    assert not check(desktops.SDDM, "plasma", stock)
    assert check(desktops.PLASMA_LOGIN, str(override), gated)
    assert not check(desktops.PLASMA_LOGIN, str(vendor), stock)
    assert not check(desktops.PLASMA_LOGIN, str(override.parent / ".." / override.parent.name / override.name), gated)
    assert not check(desktops.PLASMA_LOGIN, override.name, gated)
    override.unlink()
    assert check(desktops.PLASMA_LOGIN, str(vendor), stock)
    vendor.write_bytes(b"[Desktop Entry]\nExec=/usr/bin/other\nExec=" + stock + b"\n")
    assert not check(desktops.PLASMA_LOGIN, str(vendor), stock)
    vendor.chmod(0o666)
    with pytest.raises(ValueError):
        check(desktops.PLASMA_LOGIN, str(vendor), stock)


@pytest.mark.parametrize("argument,step,label", [
    ("--authenticate", AUTHENTICATE, "authentication"), ("--account", ACCOUNT, "account"),
    ("--enter", ENTER, "entry")])
@pytest.mark.parametrize("outcome,status", [
    ("ALLOWED", 0), ("DENIED", 6), ("ERROR", 2), ("UNPAIRED", 3), ("REFUSED", 5)])
def test_helper_modes_return_and_log_the_policy_result(
        monkeypatch, journal, argument, step, label, outcome, status):
    monkeypatch.setenv("PAM_USER", "child")
    monkeypatch.setenv("PAM_SERVICE", "gdm-fingerprint")
    check = mock.Mock(return_value=session_limit_check.AuthenticationOutcome[outcome])
    monkeypatch.setattr(session_limit_check, "desktop_outcome", check)
    assert session_limit_check.main([argument]) == status
    check.assert_called_once_with("child", "gdm-fingerprint", step=step)
    if outcome == "UNPAIRED":
        journal.assert_not_called()  # The PAM module records a refused route.
        return
    (_level, message), _ = journal.call_args
    assert message.startswith(f"onpc.session-limit {label} outcome=") and "child" not in message
    assert message.endswith(" service=gdm-fingerprint target=[Child user]")


def test_failed_check_logs_its_cause_beside_the_outcome(monkeypatch, journal):
    monkeypatch.setenv("PAM_USER", "child")
    monkeypatch.setenv("PAM_SERVICE", "gdm-password")
    monkeypatch.setattr(session_limit_check.pwd, "getpwnam", mock.Mock(side_effect=KeyError("private-child")))
    assert session_limit_check.main(["--authenticate"]) == session_limit_check.AuthenticationOutcome.ERROR
    cause, outcome = (call.args[1] for call in journal.call_args_list)
    assert re.fullmatch(r"onpc\.session-limit check service=gdm-password error=KeyError category=other "
                        r"line=[1-9][0-9]*", cause)
    assert outcome == ("onpc.session-limit authentication outcome=denied-check-error service=gdm-password "
                       "target=[Child user]")


@pytest.mark.parametrize("limit,service,hooks,os_id,status", [
    (0, None, False, "fedora", 0),                 # no limits: no session lookup
    (None, "gdm-password", False, "fedora", 2),    # unconfirmed limits
    (1, "gdm-password", False, "ubuntu", 1),       # GDM relies on the gate
    (3, "gdm-autologin", False, "ubuntu", 1),
    (1, "sddm", False, "ubuntu", 1),               # SDDM without its hooks is unpaired
    (1, "sddm", True, "ubuntu", 0),                # SDDM's own hook decided the desktop
    (1, "sddm", True, "fedora", 1),                # No limited Plasma admission
    (1, "login", True, "ubuntu", 1),               # unknown route
    (1, GLib.Error("unavailable"), True, "ubuntu", 2),
])
def test_session_gate_refuses_a_limited_child_where_the_manager_relies_on_it(
        monkeypatch, sddm_hooks, limit, service, hooks, os_id, status):
    if hooks:
        sddm_hooks.touch()
    monkeypatch.setattr(desktops, "_read_os_release", lambda: f"ID={os_id}\n")
    monkeypatch.setenv("PAM_USER", "child")
    limit_type = mock.Mock(return_value=limit)
    monkeypatch.setattr(session_limit_check, "limit_type", limit_type)
    path = "/org/freedesktop/login1/session/c3"

    def call(destination, object_path, interface, method, parameters, reply_type, *_args):
        assert destination == session_limit_check.LOGIN_NAME
        if isinstance(service, Exception):
            raise service
        if method == "GetSessionByPID":
            assert parameters.unpack() == (0,)  # logind identifies the caller itself
            return GLib.Variant("(o)", (path,))
        assert (object_path, method, parameters.unpack()) == (
            path, "Get", (session_limit_check.LOGIN_SESSION_INTERFACE, "Service"))
        return GLib.Variant("(v)", (GLib.Variant("s", service),))

    connection = SimpleNamespace(call_sync=mock.Mock(side_effect=call))
    monkeypatch.setattr(session_limit_check.Gio, "bus_get_sync", lambda *args: connection)
    assert session_limit_check.main(["--session-gate"]) == status
    limit_type.assert_called_once_with("child", None)
    assert connection.call_sync.called is (limit not in (0, None))


class SessionLimitCheckTests(unittest.TestCase):
    @mock.patch("tools.session_limit_check.pwd.getpwnam")
    @mock.patch("tools.session_limit_check._call")
    def test_only_confirmed_limit_type_none_is_unrestricted(self, call, getpwnam):
        getpwnam.return_value = SimpleNamespace(pw_name="child", pw_uid=1001)
        call.side_effect = [
            Reply(("/org/freedesktop/Accounts/User1001",)),
            Reply((0,)),
        ]

        self.assertTrue(
            session_limit_check.is_confirmed_unrestricted("child", object())
        )

    @mock.patch("tools.session_limit_check.pwd.getpwnam")
    @mock.patch("tools.session_limit_check._call")
    def test_all_nonzero_limit_types_continue_to_pam(self, call, getpwnam):
        getpwnam.return_value = SimpleNamespace(pw_name="child", pw_uid=1001)
        for limit_type in (2, 3):
            with self.subTest(limit_type=limit_type):
                call.side_effect = [
                    Reply(("/org/freedesktop/Accounts/User1001",)),
                    Reply((limit_type,)),
                ]
                self.assertFalse(
                    session_limit_check.is_confirmed_unrestricted("child", object())
                )

    @mock.patch("tools.session_limit_check.pwd.getpwnam")
    @mock.patch("tools.session_limit_check._call")
    def test_unexpected_account_path_fails_closed(self, call, getpwnam):
        getpwnam.return_value = SimpleNamespace(pw_name="child", pw_uid=1001)
        call.return_value = Reply(("/org/freedesktop/Accounts/User9999",))

        self.assertFalse(
            session_limit_check.is_confirmed_unrestricted("child", object())
        )

    @mock.patch("tools.session_limit_check.pwd.getpwnam")
    @mock.patch("tools.session_limit_check._call")
    def test_backend_failure_fails_closed(self, call, getpwnam):
        getpwnam.return_value = SimpleNamespace(pw_name="child", pw_uid=1001)
        call.side_effect = GLib.Error("unavailable")

        self.assertFalse(
            session_limit_check.is_confirmed_unrestricted("child", object())
        )

    @mock.patch.dict(os.environ, {"PAM_USER": "child"}, clear=True)
    @mock.patch("tools.session_limit_check.is_confirmed_unrestricted")
    def test_pam_exit_status_skips_only_unrestricted_accounts(self, check):
        check.return_value = True
        self.assertEqual(session_limit_check.main([]), 0)
        check.return_value = False
        self.assertEqual(session_limit_check.main([]), 1)

    @mock.patch("tools.session_limit_check.pwd.getpwnam")
    def test_root_remains_a_recovery_path(self, getpwnam):
        getpwnam.return_value = SimpleNamespace(pw_name="root", pw_uid=0)
        for step in (AUTHENTICATE, ACCOUNT, ENTER):
            self.assertEqual(
                session_limit_check.desktop_outcome("root", "gdm-password", step=step),
                session_limit_check.AuthenticationOutcome.ALLOWED,
            )

    @mock.patch("tools.session_limit_check.pwd.getpwnam")
    def test_unavailable_malcontent_fails_closed(self, getpwnam):
        getpwnam.return_value = SimpleNamespace(pw_name="child", pw_uid=1001)
        with mock.patch.object(
                session_limit_check.Malcontent.Manager, "new",
                side_effect=GLib.Error("unavailable")):
            self.assertEqual(
                session_limit_check.desktop_outcome("child", "gdm-password", object()),
                session_limit_check.AuthenticationOutcome.ERROR,
            )

    def test_unknown_mode_fails_closed(self):
        self.assertEqual(session_limit_check.main(["--unexpected"]), 1)


if __name__ == "__main__":
    unittest.main()
