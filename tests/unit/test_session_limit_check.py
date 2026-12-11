import os
import unittest
from types import SimpleNamespace
from unittest import mock

import pytest

import gi
import gi.repository
from gi.repository import GLib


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


class Reply:
    def __init__(self, value):
        self.value = value

    def unpack(self):
        return self.value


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


@pytest.fixture
def gdm(monkeypatch):
    """A child, Malcontent's answers and the broker's replies by method name."""
    monkeypatch.setattr(session_limit_check.pwd, "getpwnam",
                        lambda name: SimpleNamespace(pw_name=name, pw_uid=1002))
    state = SimpleNamespace(malcontent=[(True, 120, True, False)], time=(45, 0, 0, 45),
                            recovery=True, entry=True, calls=[])

    def check_time_remaining(_now, used):
        assert used == 0
        return state.malcontent.pop(0) if len(state.malcontent) > 1 else state.malcontent[0]

    manager = mock.Mock()
    manager.get_session_limits.return_value.check_time_remaining = check_time_remaining
    monkeypatch.setattr(session_limit_check.Malcontent.Manager, "new", lambda bus: manager)

    def call(destination, path, interface, method, parameters, reply_type, flags, timeout, _cancellable):
        assert (destination, path, interface) == (
            session_limit_check.BROKER_NAME, session_limit_check.BROKER_PATH, session_limit_check.BROKER_NAME)
        state.calls.append(method)
        uid, value, signature, expected_timeout = {
            "GetTimeStatus": ((1002, 0), state.time, "(uuuu)", 35_000),
            "RecoverChildExtension": ((1002,), state.recovery, "(b)", 120_000),
            "EnterDesktop": ((1002,), state.entry, "(b)", 120_000),
        }[method]
        assert (parameters.unpack(), reply_type.dup_string(), timeout) == (uid, signature, expected_timeout)
        assert flags == session_limit_check.Gio.DBusCallFlags.NONE
        if value is None:
            raise GLib.Error("unavailable")
        return GLib.Variant(signature, value if isinstance(value, tuple) else (value,))

    connection = mock.Mock(call_sync=call)

    def outcome(*, enter=False, service="gdm-password"):
        return session_limit_check.desktop_outcome("child", service, connection, enter=enter).name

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


@pytest.mark.parametrize("enter", [False, True])
@pytest.mark.parametrize("malcontent,expected", [
    ((False, 0, True, False), "DENIED"),   # Outside the allowed hours, or no allowance and no grant.
    ((False, 300, True, False), "ERROR"),
    ((True, 120, False, False), "ALLOWED"),
])
def test_malcontents_own_check_comes_before_any_change(gdm, enter, malcontent, expected):
    gdm.malcontent = [malcontent]
    assert gdm.outcome(enter=enter) == expected
    assert gdm.calls == []


# ERROR: the broker could not start the saved grant or close ended soft-app time's apps.
@pytest.mark.parametrize("entry,expected", [(True, "ALLOWED"), (False, "DENIED"), (None, "ERROR")])
def test_entering_the_desktop_starts_the_saved_grant_once(gdm, entry, expected):
    gdm.entry = entry
    assert gdm.outcome(enter=True) == expected
    assert gdm.calls == ["EnterDesktop"]


@pytest.mark.parametrize("enter", [False, True])
@pytest.mark.parametrize("service,checked", [
    ("gdm-password", True), ("gdm-fingerprint", True), ("gdm-smartcard", True),
    ("gdm-smartcard-sssd-or-password", True), ("gdm-autologin", True),
    ("gdm-launch-environment", False), ("gdm", False), ("login", False), ("sudo", False), ("", False),
    ("sddm", False),
])
def test_every_paired_sign_in_gets_the_same_checks(gdm, sddm_hooks, enter, service, checked):
    """Without its installed hooks, SDDM is not a paired login manager."""
    assert gdm.outcome(enter=enter, service=service) == ("ALLOWED" if checked else "UNPAIRED")
    assert bool(gdm.calls) is checked


@pytest.mark.parametrize("service,checked", [
    ("sddm", True), ("sddm-greeter", False), ("sddm-autologin", False)])
def test_installed_sddm_hooks_pair_only_its_sign_in_service(gdm, sddm_hooks, service, checked):
    sddm_hooks.touch()
    assert gdm.outcome(enter=True, service=service) == ("ALLOWED" if checked else "UNPAIRED")
    assert gdm.calls == ["EnterDesktop"] * checked


@pytest.mark.parametrize("argument,enter,label", [
    ("--authenticate", False, "authentication"), ("--enter", True, "entry")])
@pytest.mark.parametrize("outcome,status", [("ALLOWED", 0), ("DENIED", 1), ("ERROR", 2), ("UNPAIRED", 3)])
def test_helper_modes_return_and_log_the_policy_result(monkeypatch, argument, enter, label, outcome, status):
    monkeypatch.setenv("PAM_USER", "child")
    monkeypatch.setenv("PAM_SERVICE", "gdm-fingerprint")
    check = mock.Mock(return_value=session_limit_check.AuthenticationOutcome[outcome])
    log = mock.Mock()
    monkeypatch.setattr(session_limit_check, "desktop_outcome", check)
    monkeypatch.setattr(session_limit_check.syslog, "syslog", log)
    assert session_limit_check.main([argument]) == status
    check.assert_called_once_with("child", "gdm-fingerprint", enter=enter)
    if outcome == "UNPAIRED":
        log.assert_not_called()  # The PAM module records a refused route.
        return
    (_level, message), _ = log.call_args
    assert message.startswith(f"onpc.session-limit {label} outcome=") and "child" not in message


@pytest.mark.parametrize("limit,service,hooks,status", [
    (0, None, False, 0),                 # no limits: no session lookup
    (None, "gdm-password", False, 2),    # unconfirmed limits
    (1, "gdm-password", False, 1),       # GDM relies on the gate
    (3, "gdm-autologin", False, 1),
    (1, "sddm", False, 1),               # SDDM without its hooks is unpaired
    (1, "sddm", True, 0),                # SDDM's own hook decided the desktop
    (1, "login", True, 1),               # unknown route
    (1, GLib.Error("unavailable"), True, 2),
])
def test_session_gate_refuses_a_limited_child_where_the_manager_relies_on_it(
        monkeypatch, sddm_hooks, limit, service, hooks, status):
    if hooks:
        sddm_hooks.touch()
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
        for enter in (False, True):
            self.assertEqual(
                session_limit_check.desktop_outcome("root", "gdm-password", enter=enter),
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
