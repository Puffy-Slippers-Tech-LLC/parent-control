import os
import re
import socket
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock
from types import SimpleNamespace

from gi.repository import Gio, GLib
import pytest

from oh_no_parent_control import desktops, plasma_lock
from oh_no_parent_control.adapters import (
    ACCOUNTS_USER_INTERFACE, APP_FILTER_INTERFACE, AccountsService, LOGIN_MANAGER_INTERFACE,
    LOGIN_NAME, LOGIN_PATH, LogindSessions,
    RUNTIME_MAX_USEC_INFINITY, SESSION_LIMITS_INTERFACE, TimerUsage, TimerUsageError,
)
from oh_no_parent_control.core import (
    AccessDenied, AccountMissing, BackendFailure, GrantAccountChanged, NativeBridgeScheduleChanged,
    NativeGrantRefused, NativeTimerUnexpired, SessionState, UserAccount, entry_effect,
)
from oh_no_parent_control.execution_policy import ExecutionPolicyError
from oh_no_parent_control.grant_store import GrantRecord, GrantStore, SavedBalance
from tests.support.broker import make_broker


@pytest.mark.parametrize("installed", (desktops.SDDM, desktops.PLASMA_LOGIN), ids=("sddm", "plasmalogin"))
def test_configured_plasma_manager_requires_its_own_final_script(plasma_hooks, tmp_path, monkeypatch, installed):
    service = installed.unit.removesuffix(".service")
    expected_path = Path("/etc/xdg/plasma-workspace/env") / f"zz-oh-no-parent-control-{service}.sh"
    assert installed.hooks == expected_path
    manager = next(row for row in plasma_hooks if row.unit == installed.unit)
    other_manager = next(row for row in plasma_hooks if row is not manager)
    other_manager.hooks.touch()
    selected = tmp_path / "display-manager.service"
    selected.symlink_to(installed.unit)
    monkeypatch.setattr(desktops, "DISPLAY_MANAGER_UNIT", selected)

    assert desktops.configured_login_manager() == service
    assert desktops.default_login_manager() is manager
    assert desktops.greeter_manager(manager.greeter_service) is None
    assert desktops.desktop_pairing(service, "KDE", "wayland") is None
    manager.hooks.mkdir()
    assert not manager.active
    manager.hooks.rmdir()

    template = tmp_path / "final-environment.sh"
    template.touch()
    manager.hooks.symlink_to(template)
    assert desktops.greeter_manager(manager.greeter_service) is manager
    assert desktops.desktop_pairing(service, "KDE", "wayland") is manager
    assert desktops.login_manager(manager.automatic_service) is None


def test_incomplete_account_properties_preserve_saved_time_until_promotion_is_confirmed(tmp_path):
    uid = 1001
    store = GrantStore(tmp_path / "grants")
    before = store.write(GrantRecord(uid, "child", saved=SavedBalance(300)))
    properties = {
        "Uid": GLib.Variant("t", uid),
        "UserName": GLib.Variant("s", "child"),
        "AccountType": GLib.Variant("i", 1),
        "SystemAccount": GLib.Variant("b", False),
    }

    def call(_name, _path, _interface, method, *_args):
        if method == "FindUserById":
            return GLib.Variant("(o)", (f"/org/freedesktop/Accounts/User{uid}",))
        assert method == "GetAll"
        return GLib.Variant("(a{sv})", (properties,))

    accounts = AccountsService(SimpleNamespace(call_sync=call))
    broker = make_broker(accounts=accounts, grant_store=store)
    broker.recover_grant(uid)
    assert store.load(uid, "child") == before

    properties["LocalAccount"] = GLib.Variant("b", True)
    properties["AccountType"] = GLib.Variant("u", 1)
    broker.recover_grant(uid)
    assert store.load(uid, "child") == before

    properties["AccountType"] = GLib.Variant("i", 1)
    broker.recover_grant(uid)
    assert store.load(uid, "child") == GrantRecord(uid, "child", before.revision + 1)


class LogindSessionsTests(unittest.TestCase):
    SESSION = "/org/freedesktop/login1/session/c7"
    OTHER_SESSION = "/org/freedesktop/login1/session/c8"
    USER = "/org/freedesktop/login1/user/_1001"

    def setUp(self):
        self.call = mock.Mock()
        self.sessions = LogindSessions(SimpleNamespace(call_sync=self.call))

    def _snapshot(self, **overrides):
        return GLib.Variant("(a{sv})", ({
            "Id": GLib.Variant("s", "c7"),
            "User": GLib.Variant("(uo)", (1001, self.USER)),
            "Remote": GLib.Variant("b", False),
            "Active": GLib.Variant("b", True),
            "LockedHint": GLib.Variant("b", False),
            "State": GLib.Variant("s", "active"),
            "Type": GLib.Variant("s", "wayland"),
            "TimestampMonotonic": GLib.Variant("t", 9876),
            **overrides,
        },))

    @staticmethod
    def _remote_error(name):
        return Gio.DBusError.new_for_dbus_error(name, "private detail")

    def test_caller_scope_and_user_manager_display_resolve_the_same_typed_session(self):
        pid = GLib.Variant("(u)", (123,))
        expected = SessionState(self.SESSION, "c7", 1001, False, True, False,
                                "active", "wayland", 9876)
        cases = {
            "process scope": {"GetSessionByPID": GLib.Variant("(o)", (self.SESSION,))},
            "user manager": {
                "GetSessionByPID": self._remote_error("org.freedesktop.login1.NoSessionForPID"),
                "GetUserByPID": GLib.Variant("(o)", (self.USER,)),
                "Get": GLib.Variant("(v)", (GLib.Variant("(so)", ("c7", self.SESSION)),)),
            },
        }
        for source, replies in cases.items():
            with self.subTest(source=source):
                self.call.reset_mock()
                self.call.side_effect = [pid, *replies.values(), self._snapshot()]
                self.assertEqual(self.sessions.resolve(":1.42"), expected)
                calls = [call.args for call in self.call.call_args_list]
                self.assertEqual([call[3] for call in calls], [
                    "GetConnectionUnixProcessID", *replies, "GetAll",
                ])
                self.assertEqual(calls[0][4].unpack(), (":1.42",))
                self.assertEqual(calls[1][4].unpack(), (123,))

    def test_absent_or_empty_display_resolves_to_no_session(self):
        for fallback in (
                [self._remote_error("org.freedesktop.login1.NoUserForPID")],
                [GLib.Variant("(o)", (self.USER,)),
                 GLib.Variant("(v)", (GLib.Variant("(so)", ("", "/")),))]):
            self.call.reset_mock()
            self.call.side_effect = [GLib.Variant("(u)", (123,)),
                                     self._remote_error("org.freedesktop.login1.NoSessionForPID"),
                                     *fallback]
            self.assertIsNone(self.sessions.resolve(":1.42"))
            self.assertEqual(self.call.call_count, 2 + len(fallback))

    def test_only_a_user_session_carries_its_sign_in_service(self):
        for session_class, expected in (("user", "gdm-password"), ("greeter", ""), ("manager", "")):
            with self.subTest(session_class=session_class):
                self.call.return_value = self._snapshot(Class=GLib.Variant("s", session_class),
                                                        Service=GLib.Variant("s", "gdm-password"))
                self.assertEqual(self.sessions.get(self.SESSION, timeout_seconds=1).service, expected)

    def test_snapshot_rejects_a_value_with_the_wrong_wire_type(self):
        self.call.return_value = self._snapshot(TimestampMonotonic=GLib.Variant("u", 9876))
        with self.assertRaisesRegex(RuntimeError, "invalid logind session properties"):
            self.sessions.get(self.SESSION, timeout_seconds=1)

    def test_plasma_lock_requires_a_live_witness_for_the_same_session(self):
        self.enterContext(mock.patch("oh_no_parent_control.desktops.LOGIN_MANAGERS", (
            desktops.GDM, replace(desktops.SDDM, hooks=None),
        )))
        hint = True
        greeter_compositor = None
        compositor_path = self.SESSION
        started_at = 9876
        started = iter(())
        state = "active"
        states = iter(())
        foreign_login = None  # Another login's logind state, or the error from reading it.

        def call(name, path, _interface, method, parameters, *_args):
            if method == "GetAll":
                if path == self.OTHER_SESSION:
                    self.assertEqual(name, ":1.5")
                    if isinstance(foreign_login, GLib.Error):
                        raise foreign_login
                    return self._snapshot(Id=GLib.Variant("s", "c8"), Active=GLib.Variant("b", False),
                                          State=GLib.Variant("s", foreign_login))
                self.assertEqual(path, self.SESSION)
                observed_state = next(states, state)
                return self._snapshot(
                    Class=GLib.Variant("s", "user"), Service=GLib.Variant("s", "sddm"),
                    Desktop=GLib.Variant("s", "KDE"),
                    Seat=GLib.Variant("(so)", ("seat0", "/org/freedesktop/login1/seat/seat0")),
                    LockedHint=GLib.Variant("b", hint), Active=GLib.Variant("b", observed_state == "active"),
                    State=GLib.Variant("s", observed_state),
                    TimestampMonotonic=GLib.Variant("t", next(started, started_at)),
                )
            if method == "GetNameOwner":
                return GLib.Variant("(s)", (":1.5",))
            if method == "GetConnectionUnixProcessID":
                self.assertEqual(parameters.unpack(), (":1.5",))
                return GLib.Variant("(u)", (100,))
            if method == "GetSessionByPID":
                pid, = parameters.unpack()
                if pid == 101:
                    self.assertEqual(name, ":1.5")
                    if compositor_path is not None:
                        return GLib.Variant("(o)", (compositor_path,))
                    raise self._remote_error("org.freedesktop.login1.NoSessionForPID")
                return GLib.Variant("(o)", (self.SESSION,))
            if method == "GetUserByPID":
                return GLib.Variant("(o)", (self.USER,))
            if method == "Get":
                return GLib.Variant("(v)", (GLib.Variant("(so)", ("c7", self.SESSION)),))
            if method == "ListSessions":
                entries = [("c7", 1001, "child", "seat0", self.SESSION)]
                if foreign_login is not None:
                    entries.append(("c8", 1001, "child", "seat0", self.OTHER_SESSION))
                return GLib.Variant("(a(susso))", (entries,))
            self.fail(method)

        def native_observation(uid, _deadline, compositor_matches, *, locker_pid=None):
            self.assertEqual(uid, 1001)
            return (greeter_compositor is not None and locker_pid in (None, 102)
                    and compositor_matches(greeter_compositor))

        self.call.side_effect = call
        self.enterContext(mock.patch("oh_no_parent_control.adapters.native_lock_active",
                                     side_effect=native_observation))
        device = self.enterContext(mock.patch("oh_no_parent_control.adapters.owns_seat_device",
                                              return_value=True))

        self.assertFalse(self.sessions.get(self.SESSION, timeout_seconds=1).locked)
        greeter_compositor, hint = 101, False
        self.assertTrue(self.sessions.get(self.SESSION, timeout_seconds=1).locked)
        self.assertEqual(device.call_args.args[:3], (101, 100, "seat0"))
        self.assertEqual(self.sessions.locker_session(1001, 102, timeout_seconds=1).session_id, "c7")
        for uid, pid in ((1002, 102), (1001, 103)):
            with self.subTest(uid=uid, pid=pid), self.assertRaisesRegex(RuntimeError, "could not be verified"):
                self.sessions.locker_session(uid, pid, timeout_seconds=1)

        compositor_path = self.OTHER_SESSION
        self.assertFalse(self.sessions.get(self.SESSION, timeout_seconds=1).locked)
        compositor_path = None  # The stock compositor can run in the user manager.
        gone = self._remote_error("org.freedesktop.DBus.Error.UnknownObject")
        refused = self._remote_error("org.freedesktop.DBus.Error.AccessDenied")
        # Another open login makes the desktop ambiguous. One the child signed
        # out of stays listed as closing until its last process exits.
        for foreign_login, locked in (("online", False), ("closing", True), (gone, True),
                                      (refused, False), (None, True)):
            with self.subTest(foreign_login=foreign_login):
                self.assertIs(self.sessions.get(self.SESSION, timeout_seconds=1).locked, locked)
        started = iter((9876, 9877))  # The session ID was reused during observation.
        self.assertFalse(self.sessions.get(self.SESSION, timeout_seconds=1).locked)
        device.return_value = False  # A nested compositor's open file is not logind's.
        self.assertFalse(self.sessions.get(self.SESSION, timeout_seconds=1).locked)
        device.return_value = True

        # The child switches away during get(), then returns during reload verification.
        states = iter(("active", "online", "online", "active"))
        foreground = self.sessions.get(self.SESSION, timeout_seconds=1)
        self.assertFalse(foreground.locked)
        with self.assertRaises(plasma_lock.PlasmaSessionMismatch):
            self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1)

        self.assertEqual(self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1),
                         replace(foreground, locked=True))

        # The reload is verified against the same logins as the lock.
        for foreign_login in ("closing", gone):
            with self.subTest(foreign_login=foreign_login):
                self.assertEqual(self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1),
                                 replace(foreground, locked=True))
        foreign_login = "online"
        with self.assertRaises(plasma_lock.PlasmaSessionMismatch):
            self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1)
        foreign_login = refused
        with self.assertRaises(GLib.Error) as raised:
            self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1)
        self.assertIs(raised.exception, refused)
        foreign_login = None

        state = "online"
        background = replace(foreground, active=False, state="online", locked=True)
        for first_state in ("online", "active"):
            with self.subTest(first_state=first_state):
                states = iter((first_state,))
                self.assertEqual(self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1),
                                 background)
        self.assertEqual(self.sessions.get(self.SESSION, timeout_seconds=1), background)
        with self.assertRaisesRegex(RuntimeError, "could not be verified"):
            self.sessions.locker_session(1001, 102, timeout_seconds=1)

        # A failed device check during the retry must reach the reload caller,
        # even if a subsequent check would succeed.
        error = self._remote_error("org.freedesktop.DBus.Error.Failed")
        states = iter(("active",))
        device.side_effect = (True, error, True)
        with self.assertRaises(GLib.Error) as raised:
            self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1)
        self.assertIs(raised.exception, error)
        device.side_effect = None

        hint = True
        for greeter_compositor in (None, 104):
            with self.subTest(greeter_compositor=greeter_compositor):
                verified = self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1)
                self.assertEqual(verified, replace(foreground, active=False, state="online", locked=False))
        greeter_compositor = 101

        started_at = 9877
        with self.assertRaises(plasma_lock.PlasmaSessionMismatch):
            self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1)
        started_at = 9876
        compositor_path = self.OTHER_SESSION
        with self.assertRaises(plasma_lock.PlasmaSessionMismatch):
            self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1)
        compositor_path = None
        for state in ("opening", "closing"):
            with self.subTest(state=state), self.assertRaises(plasma_lock.PlasmaSessionMismatch):
                self.sessions.verify_plasma_compositor(foreground, 101, timeout_seconds=1)

    def test_ending_a_session_signals_only_the_pinned_session(self):
        connection = mock.Mock()
        session = SessionState(self.SESSION, "c7", 1001, False, False, True, "online", "wayland", 9876)
        for action, signalled in (("Terminate", ("leader", 15)), ("Kill", ("all", 9))):
            with self.subTest(action=action):
                LogindSessions(connection, ":1.5").send_session_action(session, action)
                name, path, _interface, method, parameters, *_rest = connection.call.call_args.args
                self.assertEqual((name, path, method), (":1.5", self.SESSION, "Kill"))
                self.assertEqual((parameters.get_type_string(), parameters.unpack()), ("(si)", signalled))

    def test_user_listing_only_reads_matching_sessions_and_rechecks_ownership(self):
        listing = GLib.Variant("(a(susso))", ([
            ("c8", 1002, "other", "seat0", self.OTHER_SESSION),
            ("c7", 1001, "child", "seat0", self.SESSION),
        ],))
        for observed_uid in (1001, 1002):
            with self.subTest(observed_uid=observed_uid):
                self.call.reset_mock()
                self.call.side_effect = [listing, self._snapshot(
                    User=GLib.Variant("(uo)", (observed_uid, self.USER)))]
                if observed_uid == 1001:
                    session, = self.sessions.for_user(1001, timeout_seconds=1)
                    self.assertEqual(session.path, self.SESSION)
                else:
                    with self.assertRaisesRegex(RuntimeError, "logind session listing changed"):
                        self.sessions.for_user(1001, timeout_seconds=1)
                self.assertEqual([(call.args[1], call.args[3]) for call in self.call.call_args_list], [
                    (LOGIN_PATH, "ListSessions"), (self.SESSION, "GetAll"),
                ])

    def test_listing_restarts_once_when_a_session_ends(self):
        child = ("c7", 1001, "child", "seat0", self.SESSION)
        other = ("c8", 1002, "other", "seat0", self.OTHER_SESSION)
        initial = GLib.Variant("(a(susso))", ([child, other],))
        fresh = GLib.Variant("(a(susso))", ([child],))
        signed_out = GLib.Variant("(a(susso))", ([],))
        for name in ("org.freedesktop.DBus.Error.UnknownObject", "org.freedesktop.login1.NoSuchSession"):
            with self.subTest(name=name):
                self.call.reset_mock()
                self.call.side_effect = [initial, self._snapshot(), self._remote_error(name),
                                         fresh, self._snapshot(Active=GLib.Variant("b", False))]
                session, = self.sessions.for_user(None, timeout_seconds=1)
                self.assertFalse(session.active)
                self.assertEqual([call.args[3] for call in self.call.call_args_list],
                                 ["ListSessions", "GetAll", "GetAll", "ListSessions", "GetAll"])
                # The child's only desktop ends as the broker reads it.
                self.call.side_effect = [fresh, self._remote_error(name), signed_out]
                self.assertEqual(self.sessions.for_user(1001, timeout_seconds=1), ())
                self.call.side_effect = [fresh, self._remote_error(name), fresh, self._remote_error(name)]
                with self.assertRaises(GLib.Error):
                    self.sessions.for_user(None, timeout_seconds=1)
                self.call.side_effect = [initial, self._remote_error(name), self._snapshot(
                    Id=GLib.Variant("s", "c8"), User=GLib.Variant("(uo)", (1002, self.USER)))]
                watched, = self.sessions.for_user(None, timeout_seconds=1, skip_vanished=True)
                self.assertEqual(watched.session_id, "c8")

    def test_listing_retry_shares_the_deadline_and_only_handles_a_vanished_session(self):
        listing = GLib.Variant("(a(susso))", ([("c7", 1001, "child", "seat0", self.SESSION)],))
        self.call.side_effect = [listing, self._remote_error("org.freedesktop.DBus.Error.AccessDenied")]
        with self.assertRaises(GLib.Error):
            self.sessions.for_user(None, timeout_seconds=1)
        with mock.patch("oh_no_parent_control.adapters.time") as clock:
            clock.monotonic.side_effect = (100.0, 100.0, 100.5, 100.5, 101.0)
            self.call.side_effect = [listing, self._remote_error("org.freedesktop.DBus.Error.UnknownObject")]
            with self.assertRaises(TimeoutError):
                self.sessions.for_user(None, timeout_seconds=1)

    def test_caller_resolution_does_not_refresh_the_call_budget(self):
        with mock.patch("oh_no_parent_control.adapters.time") as clock:
            clock.monotonic.side_effect = (100.0, 100.0, 100.5, 100.5, 101.0)
            self.call.side_effect = [GLib.Variant("(u)", (123,)),
                                     GLib.Variant("(o)", (self.SESSION,))]
            with self.assertRaises(TimeoutError):
                self.sessions.resolve(":1.42", timeout_seconds=1)
        self.assertEqual([call.args[7] for call in self.call.call_args_list], [1000, 500])

    def test_lock_uses_the_logind_manager_and_session_id(self):
        self.call.return_value = GLib.Variant("()", ())
        self.sessions.lock("c7", timeout_seconds=1)
        name, path, interface, method, parameters, *_ = self.call.call_args.args
        self.assertEqual((name, path, interface, method),
                         (LOGIN_NAME, LOGIN_PATH, LOGIN_MANAGER_INTERFACE, "LockSession"))
        self.assertEqual(parameters.unpack(), ("c7",))

    def test_listing_every_session_keeps_each_owner(self):
        self.call.side_effect = [GLib.Variant("(a(susso))", ([
            ("c8", 1002, "other", "seat0", self.OTHER_SESSION),
            ("c7", 1001, "child", "seat0", self.SESSION),
        ],)), self._snapshot(Id=GLib.Variant("s", "c8"), User=GLib.Variant("(uo)", (1002, self.USER))),
            self._snapshot()]
        self.assertEqual([(session.session_id, session.uid)
                          for session in self.sessions.for_user(None, timeout_seconds=1)],
                         [("c8", 1002), ("c7", 1001)])

    def test_idle_hint_and_sleep_state_use_the_session_and_manager_objects(self):
        def preparing(value):
            return GLib.Variant("(v)", (GLib.Variant("b", value),))

        self.call.side_effect = [GLib.Variant("()", ()), preparing(False), preparing(True)]
        self.sessions.set_idle_hint(self.SESSION, False, timeout_seconds=1)
        self.assertTrue(self.sessions.preparing_for_sleep_or_shutdown(timeout_seconds=1))
        hint, sleep, shutdown = (call.args for call in self.call.call_args_list)
        self.assertEqual((hint[1], hint[2], hint[3], hint[4].unpack()),
                         (self.SESSION, "org.freedesktop.login1.Session", "SetIdleHint", (False,)))
        self.assertEqual([(read[1], read[3], read[4].unpack()) for read in (sleep, shutdown)],
                         [(LOGIN_PATH, "Get", (LOGIN_MANAGER_INTERFACE, "PreparingForSleep")),
                          (LOGIN_PATH, "Get", (LOGIN_MANAGER_INTERFACE, "PreparingForShutdown"))])
        with self.assertRaises(ValueError):
            self.sessions.set_idle_hint("/org/freedesktop/login1/session/../user", True, timeout_seconds=1)

    def test_sleep_and_shutdown_delay_lasts_until_its_file_is_closed(self):
        reader, writer = os.pipe()
        self.addCleanup(os.close, writer)

        def inhibit(*args):
            self.assertEqual((args[1], args[3], args[4].unpack()[0], args[4].unpack()[3]),
                             (LOGIN_PATH, "Inhibit", "shutdown:sleep", "delay"))
            # Logind passes one end of a FIFO and releases the delay when it closes.
            return GLib.Variant("(h)", (0,)), Gio.UnixFDList.new_from_array([reader])

        sessions = LogindSessions(SimpleNamespace(call_with_unix_fd_list_sync=inhibit))
        delay = sessions.delay_sleep_and_shutdown(timeout_seconds=1)
        os.write(writer, b"x")
        delay.close()
        with self.assertRaises(BrokenPipeError):
            os.write(writer, b"x")


def test_plasma_seat_requires_the_same_open_file_without_driver_fdinfo(tmp_path, monkeypatch):
    # Model two /proc listings with our own descriptors and a character
    # device that provides no DRM client id. Keep the kernel comparison real.
    monkeypatch.setattr(plasma_lock, "_PROC", tmp_path)
    monkeypatch.setattr(plasma_lock, "_DRM_CARD", re.compile("/dev/null"))
    monkeypatch.setattr(plasma_lock, "_device_seat", lambda _device: b"seat0")
    pin = plasma_lock._pin
    monkeypatch.setattr(plasma_lock, "_pin", lambda stack, _pid: pin(stack, os.getpid()))
    manager, compositor = tmp_path / "1/fd", tmp_path / "2/fd"
    manager.mkdir(parents=True)
    compositor.mkdir(parents=True)

    with open("/dev/null", "rb") as card, open("/dev/null", "rb") as other:
        (manager / str(card.fileno())).symlink_to(card.name)
        (compositor / str(other.fileno())).symlink_to(other.name)
        deadline = time.monotonic() + 2
        assert not plasma_lock.owns_seat_device(2, 1, "seat0", deadline)
        with os.fdopen(os.dup(card.fileno()), "rb") as shared:
            (compositor / str(shared.fileno())).symlink_to(card.name)
            assert plasma_lock.owns_seat_device(2, 1, "seat0", deadline)
            assert not plasma_lock.owns_seat_device(2, 1, "seat1", deadline)
            assert not plasma_lock.owns_seat_device(2, 1, "seat0", time.monotonic())


@pytest.mark.parametrize("peer", ["greeter", "worker"])
def test_plasma_lock_witness_rejects_a_greeter_whose_native_channel_closes(tmp_path, peer):
    # Plasma 6.8 and later authenticate in a worker child of the greeter.
    compositor_pid = os.getpid()
    greeter_pid, worker_pid = compositor_pid + 1, compositor_pid + 2
    programs = {str(compositor_pid): "kwin_wayland", str(greeter_pid): "kscreenlocker_greet",
                str(worker_pid): "kscreenlocker_worker"}
    for pid, parent in ((greeter_pid, compositor_pid), (worker_pid, greeter_pid)):
        (tmp_path / str(pid)).mkdir()
        (tmp_path / str(pid) / "stat").write_text(f"{pid} (lock screen) S {parent}\n")
    locker, compositor = socket.socketpair()
    (tmp_path / str(greeter_pid) / "environ").write_bytes(
        b"WAYLAND_SOCKET=" + str(locker.fileno()).encode() + b"\0WAYLAND_SOCKET=1\0")
    with locker, compositor, mock.patch.multiple(
            plasma_lock, _PROC=tmp_path, _belongs_to=mock.Mock(return_value=True),
            _executable_matches=lambda process, path: programs.get(process.name) == path.name):
        # Pin our test process as every fixture identity. Track the handles
        # through the same ownership boundary as production.
        def pin(stack, _pid):
            descriptor = os.pidfd_open(compositor_pid)
            stack.callback(os.close, descriptor)
            return descriptor

        def unlock_during_check(pid):
            compositor.close()
            return pid == compositor_pid

        locker_pid = greeter_pid if peer == "greeter" else worker_pid
        with mock.patch.object(plasma_lock, "_pin", side_effect=pin):
            deadline = time.monotonic() + 1
            assert plasma_lock.native_lock_active(
                os.getuid(), deadline, lambda pid: pid == compositor_pid, locker_pid=locker_pid,
            )
            programs[str(worker_pid)] = "kscreenlocker_greet"
            assert not plasma_lock.native_lock_active(
                os.getuid(), deadline, lambda pid: pid == compositor_pid, locker_pid=worker_pid,
            ), "a greeter that another greeter started is not the lock screen"
            programs[str(worker_pid)] = "kscreenlocker_worker"
            assert not plasma_lock.native_lock_active(
                os.getuid(), deadline, unlock_during_check, locker_pid=locker_pid,
            )


class PolkitAdapterTests(unittest.TestCase):
    def test_account_lookup_distinguishes_deleted_accounts_from_service_failures(self):
        missing_reply = "org.freedesktop.Accounts.Error.Failed"
        user_path = GLib.Variant("(o)", ("/org/freedesktop/Accounts/User1001",))
        for operation, reply, expected in (
                ("FindUserById", missing_reply, AccountMissing),
                ("FindUserById", "org.freedesktop.DBus.Error.NoReply", GLib.Error),
                ("GetAll", missing_reply, GLib.Error)):
            with self.subTest(operation=operation, reply=reply):
                error = Gio.DBusError.new_for_dbus_error(reply, "private detail")
                call = mock.Mock(side_effect=[error] if operation == "FindUserById" else [user_path, error])
                accounts = AccountsService(SimpleNamespace(call_sync=call))
                with self.assertRaises(expected):
                    accounts.get_user(1001)

    def test_bound_grant_read_preserves_confirmed_absence_but_leaves_timeouts_retryable(self):
        for reply, expected in (
                ("org.freedesktop.Accounts.Error.Failed", GrantAccountChanged),
                ("org.freedesktop.DBus.Error.NoReply", GLib.Error)):
            with self.subTest(reply=reply):
                error = Gio.DBusError.new_for_dbus_error(reply, "private detail")
                call = mock.Mock(side_effect=error)
                accounts = AccountsService(SimpleNamespace(call_sync=call))
                with accounts.bind_grant_mutations(1001, "child"), self.assertRaises(expected):
                    accounts.get_extension(1001)

    def test_filter_reconciliation_does_not_skip_the_bound_childs_confirmed_absence(self):
        error = Gio.DBusError.new_for_dbus_error("org.freedesktop.Accounts.Error.Failed", "private detail")
        accounts = AccountsService(SimpleNamespace(call_sync=mock.Mock(side_effect=error)), mock.Mock())
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwall", return_value=(
                SimpleNamespace(pw_uid=1001, pw_name="child", pw_shell="/bin/bash"),)):
            accounts.sync_execution_policy()
            with accounts.bind_grant_mutations(1001, "child"), self.assertRaises(GrantAccountChanged):
                accounts.sync_execution_policy()

    def test_bound_grant_write_rechecks_account_after_resolving_the_uid_path(self):
        path = "/org/freedesktop/Accounts/User1001"
        username = "child"
        reassign_on_find = False
        calls = []

        def call(_name, object_path, _interface, method, parameters, *_args):
            nonlocal username
            calls.append(method)
            if method == "FindUserById":
                self.assertEqual(parameters.unpack(), (1001,))
                if reassign_on_find:
                    username = "replacement"
                return GLib.Variant("(o)", (path,))
            self.assertEqual(object_path, path)
            if method == "GetAll":
                return GLib.Variant("(a{sv})", ({
                    "Uid": GLib.Variant("t", 1001),
                    "UserName": GLib.Variant("s", username),
                    "AccountType": GLib.Variant("i", 0),
                    "SystemAccount": GLib.Variant("b", False),
                    "LocalAccount": GLib.Variant("b", True),
                    "Shell": GLib.Variant("s", "/bin/bash"),
                },))
            self.assertEqual(method, "Set")
            return GLib.Variant("()", ())

        accounts = AccountsService(SimpleNamespace(call_sync=call))
        with accounts.bind_grant_mutations(1001, "child"):
            accounts.set_daily_limit(1001, 120)
            self.assertEqual(calls, ["FindUserById", "GetAll", "Set"])
            calls.clear()
            reassign_on_find = True
            with self.assertRaises(GrantAccountChanged):
                accounts.set_daily_schedule(1001, (300, 60_000))
            self.assertEqual(calls, ["FindUserById", "GetAll"])

        calls.clear()
        username, reassign_on_find = "child", False
        accounts.set_daily_limit(1001, 120)
        self.assertEqual(calls, ["FindUserById", "Set"])

    def test_active_extension_set_is_refused_if_wall_clock_passes_boundary_during_lookup(self):
        wall = 1000.0
        path = "/org/freedesktop/Accounts/User1001"

        def call(_name, _path, _interface, method, *_args):
            nonlocal wall
            self.assertEqual(method, "FindUserById")
            wall += 3600
            return GLib.Variant("(o)", (path,))

        connection = SimpleNamespace(call_sync=mock.Mock(side_effect=call))
        accounts = AccountsService(connection)
        with mock.patch("oh_no_parent_control.adapters.time.monotonic", return_value=100), \
                mock.patch("oh_no_parent_control.adapters.time.time", side_effect=lambda: wall):
            with self.assertRaises(TimeoutError):
                accounts.set_extension(1001, (945, 60), deadline=105, wall_deadline=1005)

        connection.call_sync.assert_called_once()

    def test_initial_grant_publication_distinguishes_lookup_failure_from_an_uncertain_set(self):
        wall = 1000
        calls = []
        path = "/org/freedesktop/Accounts/User1001"
        failure = None

        def call(_name, _path, _interface, method, *_args):
            nonlocal wall
            calls.append(method)
            if method == "FindUserById":
                return GLib.Variant("(o)", (path,))
            if method == "GetAll":
                if failure != "set timeout":
                    wall = 1005
                if failure == "lookup timeout":
                    raise Gio.DBusError.new_for_dbus_error("org.freedesktop.DBus.Error.NoReply", "timed out")
                return GLib.Variant("(a{sv})", ({
                    "Uid": GLib.Variant("t", 1001),
                    "UserName": GLib.Variant("s", "child"),
                    "AccountType": GLib.Variant("i", 0),
                    "SystemAccount": GLib.Variant("b", False),
                    "LocalAccount": GLib.Variant("b", True),
                    "Shell": GLib.Variant("s", "/bin/bash"),
                },))
            self.assertEqual(method, "Set")
            if failure == "set timeout":
                raise Gio.DBusError.new_for_dbus_error("org.freedesktop.DBus.Error.NoReply", "timed out")
            return GLib.Variant("()", ())

        accounts = AccountsService(SimpleNamespace(call_sync=call))
        with mock.patch("oh_no_parent_control.adapters.time.time", side_effect=lambda: wall):
            for failure in ("lookup returns at deadline", "lookup timeout", "set timeout"):
                with self.subTest(failure=failure):
                    wall = 1000
                    calls.clear()
                    expected = GLib.Error if failure == "set timeout" else NativeGrantRefused
                    with accounts.bind_grant_mutations(1001, "child", publication_deadline=1005):
                        with self.assertRaises(expected):
                            accounts.set_extension(1001, (999, 6))
                    expected_calls = ["FindUserById", "GetAll"]
                    if failure == "set timeout":
                        expected_calls.append("Set")
                    self.assertEqual(calls, expected_calls)
            failure = None
            accounts.set_extension(1001, (0, 0))
            self.assertEqual(calls[-2:], ["FindUserById", "Set"])

    def test_daily_edit_guards_the_resolved_extension_and_its_source_interval(self):
        path = "/org/freedesktop/Accounts/User1001"
        interface = "com.endlessm.ParentalControls.SessionLimits"
        source, clear = (995, 10), (0, 0)
        properties = {
            "Uid": GLib.Variant("t", 1001),
            "UserName": GLib.Variant("s", "child"),
            "AccountType": GLib.Variant("i", 0),
            "SystemAccount": GLib.Variant("b", False),
            "LocalAccount": GLib.Variant("b", True),
            "Shell": GLib.Variant("s", "/bin/bash"),
        }

        def call(_name, object_path, _interface, method, parameters, *_args):
            nonlocal live, wall
            calls.append(method)
            if method == "FindUserById":
                if outcome == "replacement during lookup":
                    live = (1000, 300)
                return GLib.Variant("(o)", (path,))
            self.assertEqual(object_path, path)
            if method == "GetAll":
                if outcome == "clock rewound during lookup":
                    wall = 994
                elif outcome == "source expires during lookup":
                    wall = 1005
                elif outcome == "replacement during restoration lookup":
                    live = (1000, 300)
                return GLib.Variant("(a{sv})", (properties,))
            if method == "Get":
                self.assertEqual(parameters.unpack(), (interface, "ActiveExtension"))
                if outcome == "guard read fails":
                    raise Gio.DBusError.new_for_dbus_error("org.freedesktop.DBus.Error.NoReply", "timed out")
                return GLib.Variant("(v)", (GLib.Variant("(tu)", live),))
            self.assertEqual(method, "Set")
            self.assertEqual(parameters.unpack(), (interface, "ActiveExtension", destination))
            return GLib.Variant("()", ())

        accounts = AccountsService(SimpleNamespace(call_sync=call))
        with mock.patch("oh_no_parent_control.adapters.time.time", side_effect=lambda: wall):
            for outcome in ("clear active source", "replacement during lookup", "clock rewound during lookup",
                            "source expires during lookup", "guard read fails", "restore expired endpoint",
                            "replacement during restoration lookup"):
                with self.subTest(outcome=outcome):
                    restoring = outcome in ("restore expired endpoint", "replacement during restoration lookup")
                    succeeds = outcome in ("clear active source", "restore expired endpoint")
                    live, destination = (clear, source) if restoring else (source, clear)
                    wall = 1010 if restoring else 1000
                    calls = []
                    with accounts.bind_grant_mutations(1001, "child", expected_extension=live,
                                                       require_active_extension=not restoring):
                        if succeeds:
                            accounts.set_extension(1001, destination)
                        else:
                            with self.assertRaises(NativeGrantRefused):
                                accounts.set_extension(1001, destination)
                    expected_calls = ["FindUserById", "GetAll", "Get"]
                    if succeeds:
                        expected_calls.append("Set")
                    self.assertEqual(calls, expected_calls)

    def test_daily_edit_rollback_guards_native_state_after_resolving_the_account(self):
        path = "/org/freedesktop/Accounts/User1001"
        properties = {
            "Uid": GLib.Variant("t", 1001),
            "UserName": GLib.Variant("s", "child"),
            "AccountType": GLib.Variant("i", 0),
            "SystemAccount": GLib.Variant("b", False),
            "LocalAccount": GLib.Variant("b", True),
            "Shell": GLib.Variant("s", "/bin/bash"),
        }
        live = {
            "DailyLimit": GLib.Variant("u", 3600),
            "LimitType": GLib.Variant("u", 2),
            "DailySchedule": GLib.Variant("(uu)", (0, 86400)),
            "ActiveExtension": GLib.Variant("(tu)", (0, 0)),
        }
        changed_during_lookup = {}
        calls, writes = [], []
        wall = 1000
        wall_after_lookup = None

        def call(_name, object_path, _interface, method, parameters, *_args):
            nonlocal wall
            calls.append(method)
            if method == "FindUserById":
                self.assertEqual(parameters.unpack(), (1001,))
                return GLib.Variant("(o)", (path,))
            self.assertEqual(object_path, path)
            if method == "GetAll":
                if parameters.unpack() == (SESSION_LIMITS_INTERFACE,):
                    return GLib.Variant("(a{sv})", (live,))
                live.update(changed_during_lookup)
                if wall_after_lookup is not None:
                    wall = wall_after_lookup
                return GLib.Variant("(a{sv})", (properties,))
            interface, prop, *values = parameters.unpack()
            self.assertEqual(interface, SESSION_LIMITS_INTERFACE)
            if method == "Get":
                return GLib.Variant("(v)", (live[prop],))
            self.assertEqual(method, "Set")
            writes.append((prop, *values))
            return GLib.Variant("()", ())

        accounts = AccountsService(SimpleNamespace(call_sync=call))
        lookup = ["FindUserById", "GetAll", "Get"]
        with (accounts.bind_grant_mutations(1001, "child"),
              mock.patch("oh_no_parent_control.adapters.time.time", side_effect=lambda: wall)):
            self.assertTrue(accounts.set_daily_limit(1001, 1800, expected=3600))
            self.assertEqual(calls, lookup + ["Set"])
            calls.clear()
            changed_during_lookup["DailyLimit"] = GLib.Variant("u", 7200)
            self.assertFalse(accounts.set_daily_limit(1001, 1800, expected=3600))
            self.assertEqual(calls, lookup)
            self.assertEqual(live["DailyLimit"].unpack(), 7200)
            calls.clear()
            changed_during_lookup["DailyLimit"] = GLib.Variant("i", 7200)
            with self.assertRaisesRegex(BackendFailure, "invalid property type"):
                accounts.set_daily_limit(1001, 1800, expected=3600)
            self.assertEqual(calls, lookup)

            for prop, replacement, write, destination in (
                ("LimitType", GLib.Variant("u", 1), accounts.set_limit_type, 0),
                ("DailySchedule", GLib.Variant("(uu)", (300, 60000)), accounts.set_daily_schedule, (0, 80000)),
            ):
                with self.subTest(property=prop):
                    calls.clear()
                    original = live[prop].unpack()
                    changed_during_lookup.clear()
                    self.assertTrue(write(1001, destination, expected=original))
                    self.assertEqual(calls, lookup + ["Set"])
                    calls.clear()
                    changed_during_lookup[prop] = replacement
                    self.assertFalse(write(1001, destination, expected=original))
                    self.assertEqual(calls, lookup)
                    self.assertEqual(live[prop], replacement)

            calls.clear()
            changed_during_lookup.clear()
            accounts.set_limit_type(1001, 0, require_inactive_extension=True)
            self.assertEqual(calls, lookup + ["Set"])
            calls.clear()
            changed_during_lookup["ActiveExtension"] = GLib.Variant("(tu)", (995, 15))
            with self.assertRaisesRegex(NativeGrantRefused, "cannot be disabled"):
                accounts.set_limit_type(1001, 0, require_inactive_extension=True)
            self.assertEqual(calls, lookup)
            calls.clear()
            with self.assertRaisesRegex(NativeGrantRefused, "cannot be disabled"):
                accounts.set_limit_type(1001, 0, expected=1, require_inactive_extension=True)
            self.assertEqual(calls, ["FindUserById", "GetAll", "GetAll"])
            calls.clear()
            changed_during_lookup["ActiveExtension"] = GLib.Variant("(bb)", (False, False))
            with accounts.bind_grant_mutations(1001, "child", expected_extension=(0, 0)):
                with self.assertRaises(NativeGrantRefused) as refused:
                    accounts.set_extension(1001, (995, 15))
            self.assertIn("invalid property type", str(refused.exception.__cause__))
            self.assertEqual(calls, lookup)

            # A second native change can disable time control while the
            # account recheck is in flight, before it publishes the grant.
            live["ActiveExtension"] = GLib.Variant("(tu)", (0, 0))
            changed_during_lookup.clear()
            calls.clear()
            with accounts.bind_grant_mutations(1001, "child", expected_extension=(0, 0), require_enabled_limits=True):
                accounts.set_extension(1001, (995, 15))
                self.assertEqual(calls, ["FindUserById", "GetAll", "GetAll", "Set"])
                calls.clear()
                changed_during_lookup["LimitType"] = GLib.Variant("u", 0)
                with self.assertRaisesRegex(NativeGrantRefused, "limits were disabled"):
                    accounts.set_extension(1001, (995, 15))
                self.assertEqual(calls, ["FindUserById", "GetAll", "GetAll"])

            # The mode write must use the timer visible at the bound native
            # account, with its interval checked after the account lookup.
            changed_during_lookup.clear()
            live["LimitType"] = GLib.Variant("u", 1)
            for timer, checked_at, allowed in (((1000, 10), 1000, True), ((990, 10), 1000, False),
                                               ((1001, 10), 1000, False)):
                with self.subTest(timer=timer, checked_at=checked_at):
                    calls.clear()
                    wall = checked_at - 1
                    wall_after_lookup = checked_at
                    changed_during_lookup["ActiveExtension"] = GLib.Variant("(tu)", timer)
                    if allowed:
                        self.assertTrue(accounts.set_limit_type(1001, 2, expected=1, require_active_extension=True))
                    else:
                        with self.assertRaisesRegex(NativeGrantRefused, "no longer active"):
                            accounts.set_limit_type(1001, 2, expected=1, require_active_extension=True)
                    self.assertEqual(calls, ["FindUserById", "GetAll", "GetAll"] + (["Set"] if allowed else []))
            calls.clear()
            with self.assertRaisesRegex(NativeTimerUnexpired, "scheduled or running"):
                accounts.set_limit_type(1001, 0, expected=1, require_inactive_extension=True)
            self.assertEqual(calls, ["FindUserById", "GetAll", "GetAll"])

            calls.clear()
            changed_during_lookup.clear()
            full_day = (0, 86_400)
            live["LimitType"] = GLib.Variant("u", 2)
            live["DailySchedule"] = GLib.Variant("(uu)", full_day)
            changed_during_lookup["DailySchedule"] = GLib.Variant("(uu)", (600, 62_000))
            with self.assertRaisesRegex(NativeBridgeScheduleChanged, "native schedule changed"):
                accounts.set_limit_type(1001, 1, expected=2, expected_schedule=full_day)
            self.assertEqual(calls, ["FindUserById", "GetAll", "GetAll"])
        self.assertEqual(writes, [("DailyLimit", 1800), ("LimitType", 0), ("DailySchedule", (0, 80000)),
                                  ("LimitType", 0), ("ActiveExtension", (995, 15)), ("LimitType", 2)])

    def test_active_extension_write_and_read_back_share_the_absolute_call_deadline(self):
        now = 100.0
        calls = []
        path = "/org/freedesktop/Accounts/User1001"
        interface = "com.endlessm.ParentalControls.SessionLimits"
        grant = (123, 456)

        def call(_name, object_path, _interface, method, parameters, _reply, _flags,
                 timeout_ms, _cancellable):
            nonlocal now
            calls.append((method, timeout_ms))
            now += 0.5
            if method == "FindUserById":
                self.assertEqual(parameters.unpack(), (1001,))
                return GLib.Variant("(o)", (path,))
            self.assertEqual(object_path, path)
            if method == "Set":
                self.assertEqual(parameters.unpack(), (interface, "ActiveExtension", grant))
                return GLib.Variant("()", ())
            self.assertEqual(method, "Get")
            self.assertEqual(parameters.unpack(), (interface, "ActiveExtension"))
            return GLib.Variant("(v)", (GLib.Variant("(tu)", grant),))

        accounts = AccountsService(SimpleNamespace(call_sync=call))
        with mock.patch("oh_no_parent_control.adapters.time.monotonic", side_effect=lambda: now):
            accounts.set_extension(1001, grant, deadline=102.5)
            self.assertEqual(accounts.get_extension(1001, deadline=102.5), grant)
            with self.assertRaises(TimeoutError):
                # Account resolution consumes the remaining budget for this attempt.
                accounts.set_extension(1001, grant, deadline=102.5)

        self.assertEqual(calls, [
            ("FindUserById", 2500), ("Set", 2000), ("FindUserById", 1500), ("Get", 1000),
            ("FindUserById", 500),
        ])

    def test_time_property_reads_reject_equal_values_with_wrong_wire_types(self):
        path = GLib.Variant("(o)", ("/org/freedesktop/Accounts/User1001",))
        call = mock.Mock()
        accounts = AccountsService(SimpleNamespace(call_sync=call))
        for prop, read, valid, malformed in (
                ("ActiveExtension", accounts.get_extension,
                 GLib.Variant("(tu)", (0, 0)), GLib.Variant("(bb)", (False, False))),
                ("LimitType", accounts.get_limit_type,
                 GLib.Variant("u", 0), GLib.Variant("b", False)),
                ("DailyLimit", accounts.get_daily_limit,
                 GLib.Variant("u", 3600), GLib.Variant("i", 3600)),
                ("DailySchedule", accounts.get_daily_schedule,
                 GLib.Variant("(uu)", (123, 456)), GLib.Variant("(ii)", (123, 456))),
        ):
            with self.subTest(property=prop):
                call.side_effect = (path, GLib.Variant("(v)", (valid,)),
                                    path, GLib.Variant("(v)", (malformed,)))
                self.assertEqual(read(1001), valid.unpack())
                method, parameters = call.call_args.args[3:5]
                self.assertEqual((method, parameters.unpack()), ("Get", (SESSION_LIMITS_INTERFACE, prop)))
                with self.assertRaisesRegex(BackendFailure, "invalid property type"):
                    read(1001)

    def test_daily_schedule_uses_the_public_session_limits_property(self):
        accounts = AccountsService(object())
        with mock.patch.object(accounts, "_set") as write:
            accounts.set_daily_schedule(1001, (0, 86400))
        interface = "com.endlessm.ParentalControls.SessionLimits"
        uid, actual_interface, prop, value = write.call_args.args
        self.assertEqual((uid, actual_interface, prop), (1001, interface, "DailySchedule"))
        self.assertEqual(value.get_type_string(), "(uu)")
        self.assertEqual(value.unpack(), (0, 86400))

    def test_saved_session_uses_the_public_accounts_user_properties_and_setters(self):
        path = GLib.Variant("(o)", ("/org/freedesktop/Accounts/User1001",))
        call = mock.Mock(side_effect=(
            path, GLib.Variant("(v)", (GLib.Variant("s", "plasma"),)),
            GLib.Variant("(v)", (GLib.Variant("s", "xfce"),)), GLib.Variant("(v)", (GLib.Variant("s", "x11"),)),
            path, GLib.Variant("()", ()),
        ))
        accounts = AccountsService(SimpleNamespace(call_sync=call))
        self.assertEqual(accounts.get_saved_session(1001),
                         {"Session": "plasma", "XSession": "xfce", "SessionType": "x11"})
        accounts.set_saved_session(1001, "SessionType", "wayland")
        self.assertEqual(
            [(c.args[1], c.args[2], c.args[3], c.args[4].unpack()) for c in call.call_args_list[1:4] + [call.call_args]],
            [("/org/freedesktop/Accounts/User1001", "org.freedesktop.DBus.Properties", "Get",
              ("org.freedesktop.Accounts.User", name)) for name in ("Session", "XSession", "SessionType")] +
            [("/org/freedesktop/Accounts/User1001", "org.freedesktop.Accounts.User", "SetSessionType", ("wayland",))])
        with self.assertRaises(ValueError):
            accounts.set_saved_session(1001, "Shell", "/bin/sh")
        self.assertEqual(call.call_count, 6)

    @staticmethod
    def _helper_result(stdout, returncode=0):
        def run(*_args, **kwargs):
            kwargs["stdout"].write(stdout.encode("utf-8"))
            return SimpleNamespace(returncode=returncode)

        return run

    def test_accounts_service_exposes_the_system_user_icon_file(self):
        accounts = AccountsService(object())
        reply = GLib.Variant("(a{sv})", ({
            "Uid": GLib.Variant("t", 1001),
            "UserName": GLib.Variant("s", "child"),
            "RealName": GLib.Variant("s", "Child"),
            "AccountType": GLib.Variant("i", 0),
            "SystemAccount": GLib.Variant("b", False),
            "LocalAccount": GLib.Variant("b", True),
            "Locked": GLib.Variant("b", False),
            "IconFile": GLib.Variant("s", "/var/lib/AccountsService/icons/child"),
            "Language": GLib.Variant("s", "zh_CN.UTF-8"),
        },))
        with mock.patch.object(accounts, "_user_path", return_value="/org/freedesktop/Accounts/User1001"), \
                mock.patch("oh_no_parent_control.adapters._call", return_value=reply):
            user = accounts.get_user(1001)

        self.assertEqual(user.icon_file, "/var/lib/AccountsService/icons/child")
        self.assertEqual(user.desktop_language, "zh_CN.UTF-8")

    def test_user_listing_uses_fresh_nss_candidates(self):
        accounts = AccountsService(object())
        entries = [
            SimpleNamespace(pw_uid=999, pw_shell="/bin/bash"),
            SimpleNamespace(pw_uid=1002, pw_shell="/bin/bash"),
            SimpleNamespace(pw_uid=1001, pw_shell="/bin/bash"),
            SimpleNamespace(pw_uid=1001, pw_shell="/bin/bash"),
            SimpleNamespace(pw_uid=1003, pw_shell="/usr/sbin/nologin"),
            SimpleNamespace(pw_uid=1004, pw_shell="/usr/libexec/oh-no-parent-control-nologin"),
            SimpleNamespace(pw_uid=1 << 32, pw_shell="/bin/bash"),
        ]
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwall", return_value=entries), \
                mock.patch.object(accounts, "get_user", side_effect=lambda uid: uid):
            self.assertEqual(accounts.list_users(), (1001, 1002))

    def test_strict_user_listing_cannot_report_a_partial_household(self):
        accounts = AccountsService(object())
        entries = [SimpleNamespace(pw_uid=uid, pw_shell="/bin/bash") for uid in (1001, 1002)]
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwall", return_value=entries), \
                mock.patch.object(accounts, "get_user", side_effect=[1001, AccountMissing(), 1001, AccountMissing()]):
            self.assertEqual(accounts.list_users(), (1001,))
            with self.assertRaises(AccountMissing):
                accounts.list_users(strict=True)

    def test_direct_account_lookup_preserves_shell_eligibility(self):
        accounts = AccountsService(object())
        for shell in (None, "", "/bin/false", "/usr/bin/false", "/sbin/nologin",
                      "/usr/sbin/nologin", "/usr/libexec/oh-no-parent-control-nologin",
                      "/bin/bash", "/bin/sh"):
            with self.subTest(shell=shell):
                properties = {"Uid": GLib.Variant("t", 1003), "UserName": GLib.Variant("s", "parent"),
                              "AccountType": GLib.Variant("i", 1), "LocalAccount": GLib.Variant("b", True),
                              "SystemAccount": GLib.Variant("b", False), "Locked": GLib.Variant("b", False)}
                if shell is not None:
                    properties["Shell"] = GLib.Variant("s", shell)
                reply = GLib.Variant("(a{sv})", (properties,))
                with mock.patch.object(accounts, "_user_path", return_value="/org/freedesktop/Accounts/User1003"), \
                        mock.patch("oh_no_parent_control.adapters._call", return_value=reply):
                    user = accounts.get_user(1003)
                self.assertEqual(user.is_interactive, shell in ("/bin/bash", "/bin/sh"))

    def test_discovery_excludes_entire_reserved_greeter_range_only(self):
        accounts = AccountsService(object())
        ordinary = (1001, 1002, 60001, 60513, 60577, 60706, 70000)
        entries = [SimpleNamespace(pw_uid=uid, pw_shell="/bin/bash",
                                   pw_name="gdm-greeter") for uid in ordinary]
        # Names are deliberately unrelated: the service UID range, not a name
        # heuristic or a broad high-UID cutoff, owns candidate exclusion.
        entries.extend(SimpleNamespace(pw_uid=uid, pw_shell="/bin/bash",
                                       pw_name="private-service")
                       for uid in range(60578, 60706))
        entries.append(entries[0])
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwall", return_value=entries), \
                mock.patch.object(accounts, "get_user", side_effect=lambda uid: uid) as lookup:
            self.assertEqual(accounts.list_users(), ordinary)
        self.assertEqual(lookup.call_args_list, [mock.call(uid) for uid in ordinary])

    def test_greeter_identity_churn_preserves_lists_and_execution_policy(self):
        policy = mock.Mock()
        accounts = AccountsService(object(), policy)
        entries = [SimpleNamespace(pw_uid=uid, pw_shell="/bin/bash", pw_name="private")
                   for uid in (1001, 1003, 60578, 60705)]

        def call(_connection, _name, path, _interface, method, parameters, _reply_type,
                 **_kwargs):
            if method == "FindUserById":
                uid = parameters.unpack()[0]
                # An obsolete object for either transient greeter must never
                # be consulted by enumeration or aggregate policy sync.
                observed = 60579 if uid in (60578, 60705) else uid
                return GLib.Variant("(o)", (f"/org/freedesktop/Accounts/User{observed}",))
            self.assertEqual(method, "GetAll")
            uid = int(path.rsplit("User", 1)[1])
            return GLib.Variant("(a{sv})", ({
                "Uid": GLib.Variant("t", uid),
                "UserName": GLib.Variant("s", "parent" if uid == 1003 else "child"),
                "AccountType": GLib.Variant("i", 1 if uid == 1003 else 0),
                "SystemAccount": GLib.Variant("b", False),
                "LocalAccount": GLib.Variant("b", True),
                "Locked": GLib.Variant("b", False),
                "Shell": GLib.Variant("s", "/bin/bash"),
            },))

        broker = make_broker(accounts=accounts)
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwall", return_value=entries), \
                mock.patch("oh_no_parent_control.adapters._call", side_effect=call), \
                mock.patch.object(accounts, "get_filter", return_value=(False, ("/blocked/app",))):
            self.assertEqual([user.uid for user in broker.list_managed_users(991)], [1001])
            self.assertEqual([user.uid for user in broker.list_approvers(991)], [1003])
            accounts.sync_execution_policy()
            policy.reconcile.assert_called_once_with({
                1001: ("/blocked/app",), 1003: ("/blocked/app",)})
            # Exclusion is confined to discovery. Direct lookups still reject
            # a wrong UID; they never return or authorize the obsolete object.
            with self.assertRaisesRegex(RuntimeError, "unexpected user object"):
                accounts.get_user(60578)

    def test_session_runtime_cap_is_cleared_only_for_the_child_user_session(self):
        self.enterContext(mock.patch("oh_no_parent_control.desktops.LOGIN_MANAGERS", (
            desktops.GDM, replace(desktops.PLASMA_LOGIN, hooks=None),
        )))
        accounts = AccountsService(object())
        sessions = mock.Mock()
        sessions.unpack.return_value = ([
            ("12", 1001, "child", "seat0", "/org/freedesktop/login1/session/_12"),
            ("2", 1000, "admin", "seat0", "/org/freedesktop/login1/session/_32"),
            ("c25", 1001, "child", "seat0", "/org/freedesktop/login1/session/c25"),
            ("c26", 1001, "child", "seat1", "/org/freedesktop/login1/session/c26"),
            ("../x", 1001, "child", "seat0", "/org/freedesktop/login1/session/bad"),
        ],)
        user_session = mock.Mock()
        user_session.unpack.return_value = ({
            "Class": "user", "Type": "wayland", "Service": "gdm-password",
        },)
        plasma_session = mock.Mock()
        plasma_session.unpack.return_value = ({
            "Class": "user", "Type": "wayland", "Service": "plasmalogin",
        },)
        greeter = mock.Mock()
        greeter.unpack.return_value = ({"Class": "greeter", "Type": "wayland"},)

        def call(connection, name, path, interface, method, parameters, reply_type,
                 timeout=None):
            if method == "ListSessions":
                return sessions
            if method == "GetAll" and path.endswith("/c25"):
                return greeter
            if method == "GetAll" and path.endswith("/c26"):
                return plasma_session
            if method == "GetAll":
                return user_session
            if method == "SetUnitProperties":
                set_property.append(parameters.unpack())
                return mock.Mock()
            raise AssertionError(method)

        set_property = []
        with mock.patch("oh_no_parent_control.adapters._call", side_effect=call):
            cleared = accounts.clear_session_runtime_max(1001)

        self.assertEqual(cleared, ("session-12.scope", "session-c26.scope"))
        self.assertEqual(set_property, [(
            unit, True,
            [("RuntimeMaxUSec", RUNTIME_MAX_USEC_INFINITY)],
        ) for unit in ("session-12.scope", "session-c26.scope")])

    def test_session_runtime_cap_preserves_unpaired_and_unknown_sessions(self):
        accounts = AccountsService(object())
        hooks = mock.patch("oh_no_parent_control.desktops.LOGIN_MANAGERS", (
            desktops.GDM, replace(desktops.SDDM, hooks=Path("/nonexistent/onpc-sddm-hooks"))))
        self.enterContext(hooks)
        for properties in (
                {"Class": "user", "Type": "tty", "Service": "login"},
                {"Class": "user", "Type": "tty", "Service": "sshd"},
                {"Class": "user", "Type": "wayland", "Service": "another-display-manager"},
                {"Class": "user", "Type": "wayland", "Service": "sddm"},  # hooks absent
                {"Class": "user", "Type": "wayland"},
                {"Class": "user", "Service": "gdm-password"}):
            with self.subTest(properties=properties):
                sessions = mock.Mock()
                sessions.unpack.return_value = ([("12", 1001, "child", "seat0",
                    "/org/freedesktop/login1/session/_12")],)
                details = mock.Mock()
                details.unpack.return_value = (properties,)
                with mock.patch("oh_no_parent_control.adapters._call",
                                side_effect=[sessions, details]) as call:
                    self.assertEqual(accounts.clear_session_runtime_max(1001), ())
                self.assertEqual(call.call_count, 2)

    def test_app_filter_write_reconciles_native_execution_policy(self):
        policy = mock.Mock()
        accounts = AccountsService(object(), policy)
        users = (
            UserAccount(1001, "child", "Child", False, False, True),
            UserAccount(1003, "parent", "Parent", True, False, True),
        )
        filters = {
            1001: (False, ("/home/child/Game.AppImage", "app/org.game/x86_64/stable")),
            1003: (False, ()),
        }
        with mock.patch.object(accounts, "_set") as set_property, \
                mock.patch.object(accounts, "list_users", return_value=users), \
                mock.patch.object(accounts, "get_filter",
                                  side_effect=lambda uid: filters[uid]):
            accounts.set_filter(1001, filters[1001])

        set_property.assert_called_once()
        policy.reconcile.assert_called_once_with({
            1001: filters[1001][1],
            1003: (),
        })

    def test_bound_filter_write_preserves_an_independent_change_during_account_lookup(self):
        path = "/org/freedesktop/Accounts/User1001"
        original = (False, ("/apps/Original.AppImage",))
        desired = (False, ("/apps/Requested.AppImage",))
        independent = (True, ("/apps/Kept.AppImage",))
        live, edit_during_lookup = original, False
        invalidate_on_filter_read, active = False, True
        calls = []

        def call(_name, object_path, _interface, method, parameters, *_args):
            nonlocal live, active
            calls.append(method)
            if method == "FindUserById":
                self.assertEqual(parameters.unpack(), (1001,))
                return GLib.Variant("(o)", (path,))
            self.assertEqual(object_path, path)
            if method == "GetAll":
                self.assertEqual(parameters.unpack(), (ACCOUNTS_USER_INTERFACE,))
                if edit_during_lookup:
                    live = independent
                return GLib.Variant("(a{sv})", ({
                    "Uid": GLib.Variant("t", 1001), "UserName": GLib.Variant("s", "child"),
                    "AccountType": GLib.Variant("i", 0), "SystemAccount": GLib.Variant("b", False),
                    "LocalAccount": GLib.Variant("b", True), "Shell": GLib.Variant("s", "/bin/bash"),
                },))
            if method == "Get":
                self.assertEqual(parameters.unpack(), (APP_FILTER_INTERFACE, "AppFilter"))
                if invalidate_on_filter_read:
                    active = False
                return GLib.Variant("(v)", (GLib.Variant("(bas)", live),))
            self.assertEqual(method, "Set")
            self.assertEqual(parameters.unpack(), (APP_FILTER_INTERFACE, "AppFilter", (False, list(desired[1]))))
            live = desired
            return GLib.Variant("()", ())

        accounts = AccountsService(SimpleNamespace(call_sync=call))
        lookup = ["FindUserById", "GetAll", "Get"]
        with (accounts.bind_grant_mutations(1001, "child"),
              mock.patch.object(accounts, "sync_execution_policy") as reconcile):
            self.assertTrue(accounts.set_filter(1001, desired, expected=original))
            self.assertEqual(calls, lookup + ["Set"])
            reconcile.assert_called_once_with()
            calls.clear()
            reconcile.reset_mock()
            self.assertTrue(accounts.set_filter(1001, desired, expected=desired))
            self.assertEqual(calls, lookup)
            reconcile.assert_called_once_with()
            calls.clear()
            reconcile.reset_mock()
            edit_during_lookup = True
            self.assertFalse(accounts.set_filter(1001, original, expected=desired))
            self.assertEqual(calls, lookup)
            self.assertEqual(live, independent)
            reconcile.assert_not_called()

            def check_entry():
                if not active:
                    raise AccessDenied("greeter evidence is no longer current")

            calls.clear()
            edit_during_lookup = False
            invalidate_on_filter_read = True
            with (entry_effect(check_entry),
                  self.assertRaisesRegex(AccessDenied, "greeter evidence is no longer current")):
                accounts.set_filter(1001, original, expected=independent)
            self.assertEqual(calls, lookup)
            self.assertEqual(live, independent)
            reconcile.assert_not_called()

    def test_allowlist_is_not_misrepresented_as_a_native_blocklist(self):
        policy = mock.Mock()
        accounts = AccountsService(object(), policy)
        user = UserAccount(1001, "child", "Child", False, False, True)
        with mock.patch.object(accounts, "list_users", return_value=(user,)), \
                mock.patch.object(
                    accounts, "get_filter", return_value=(True, ("/usr/bin/allowed",))
                ):
            accounts.sync_execution_policy()

        policy.reconcile.assert_called_once_with({1001: ()})

    def test_native_confirmation_cannot_succeed_without_the_backend(self):
        accounts = AccountsService(object())
        accounts.confirm_blocked(1001, ("app/org.game/x86_64/stable", "/snap/bin/example"), ())
        for targets, patterns in ((("/apps/Game.AppImage",), ()), ((), ("/apps/Game*.AppImage",))):
            with self.subTest(targets=targets, patterns=patterns), self.assertRaises(ExecutionPolicyError):
                accounts.confirm_blocked(1001, targets, patterns)

    def test_candidate_validation_uses_proposed_filter_and_retains_other_accounts(self):
        policy, preferences = mock.Mock(), mock.Mock()
        preferences.load.return_value = {"apps": {"game.desktop": {
            "state": "conditional", "targets": ["/apps/Game.AppImage"],
            "patterns": ["/apps/Game*.AppImage"],
        }}}
        accounts = AccountsService(object(), policy, preferences)
        users = (UserAccount(1001, "child", "Child", False, False, True),
                 UserAccount(1002, "other", "Other", False, False, True))
        with mock.patch.object(accounts, "list_users", return_value=users), \
                mock.patch.object(accounts, "get_filter", return_value=(False, ("/bin/other",))) as get, \
                mock.patch.object(accounts, "_set") as write:
            accounts.validate_filter(1001, (False, ("/apps/Game.AppImage",)))
        get.assert_called_once_with(1002)
        policy.validate.assert_called_once_with(
            {1001: ("/apps/Game.AppImage",), 1002: ("/bin/other",)},
            {1001: ("/apps/Game*.AppImage",), 1002: ()},
        )
        policy.reconcile.assert_not_called()
        write.assert_not_called()

    def test_policy_warnings_are_scoped_and_map_to_apps_without_exposing_paths(self):
        policy, preferences = mock.Mock(), mock.Mock()
        policy.rule_issues = ((1001, "pattern", "/private/Game*.AppImage"),
                              (1001, "target", "/private/unknown"),
                              (1002, "target", "/private/other"))
        preferences.load.return_value = {"apps": {"game.desktop": {
            "patterns": ["/private/Game*.AppImage"], "targets": [],
        }}}
        accounts = AccountsService(object(), policy, preferences)
        self.assertEqual(accounts.get_policy_warnings(1001), ("", "game.desktop"))
        self.assertEqual(accounts.get_policy_warnings(1003), ())
        preferences.load.assert_called_once_with(1001)

    def test_timer_usage_queries_as_selected_child_not_root(self):
        identity = SimpleNamespace(pw_name="private-child-name", pw_gid=1201)
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwuid",
                        return_value=identity) as lookup, \
                mock.patch("oh_no_parent_control.adapters.subprocess.run",
                           side_effect=self._helper_result("[[10,20],[30,40]]")) as run, \
                mock.patch("oh_no_parent_control.adapters._call") as root_call, \
                self.assertLogs("onpc.adapters", level="INFO") as logs:
            self.assertEqual(TimerUsage(object()).query_usage(1001), ((10, 20), (30, 40)))
        lookup.assert_called_once_with(1001)
        root_call.assert_not_called()
        self.assertEqual(run.call_args.args[0], [
            "/usr/libexec/oh-no-parent-control-query-usage", "1001"])
        self.assertEqual(run.call_args.kwargs["user"], 1001)
        self.assertEqual(run.call_args.kwargs["group"], 1201)
        self.assertEqual(run.call_args.kwargs["extra_groups"], ())
        self.assertEqual(run.call_args.kwargs["timeout"], 30)
        self.assertNotIn(identity.pw_name, "\n".join(logs.output))
        self.assertNotIn("1001", "\n".join(logs.output))

    def test_timer_usage_polling_spends_only_the_remaining_timeout_as_the_child(self):
        identity = SimpleNamespace(pw_name="child", pw_gid=1201)
        with mock.patch("oh_no_parent_control.adapters.time") as clock, \
                mock.patch("oh_no_parent_control.adapters.pwd.getpwuid", return_value=identity), \
                mock.patch("oh_no_parent_control.adapters.subprocess.run",
                           side_effect=self._helper_result("[[10,20]]")) as run:
            clock.monotonic.side_effect = (100.0, 100.5, 100.75)
            self.assertEqual(TimerUsage(object()).query_usage(1001, timeout_seconds=1), ((10, 20),))
            self.assertEqual(run.call_args.kwargs["timeout"], 0.5)
            self.assertEqual(run.call_args.kwargs["user"], 1001)
            self.assertEqual(run.call_args.kwargs["group"], 1201)
            run.reset_mock()
            clock.monotonic.side_effect = (100.0, 101.0)
            with self.assertRaisesRegex(TimerUsageError, "timeout"):
                TimerUsage(object()).query_usage(1001, timeout_seconds=1)
            run.assert_not_called()

    def test_timer_usage_missing_child_never_launches_helper(self):
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwuid",
                        side_effect=KeyError("private-child-name")), \
                mock.patch("oh_no_parent_control.adapters.subprocess.run") as run:
            with self.assertRaisesRegex(TimerUsageError, "child-unavailable"):
                TimerUsage(object()).query_usage(1001)
        run.assert_not_called()

    def test_timer_usage_helper_runs_as_authenticated_approver(self):
        identity = SimpleNamespace(pw_name="parent", pw_gid=1200)
        approver = UserAccount(1003, "parent", "Parent", True, False, True)
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwuid",
                        return_value=identity), \
                mock.patch("oh_no_parent_control.adapters.subprocess.run",
                           side_effect=self._helper_result(
                               "[[10,20],[30,40]]",
                           )) as run:
            intervals = TimerUsage(object()).query_usage_as(1001, approver)

        self.assertEqual(intervals, ((10, 20), (30, 40)))
        self.assertEqual(run.call_args.args[0], [
            "/usr/libexec/oh-no-parent-control-query-usage", "1001",
        ])
        self.assertEqual(run.call_args.kwargs["user"], 1003)
        self.assertEqual(run.call_args.kwargs["group"], 1200)
        self.assertEqual(run.call_args.kwargs["extra_groups"], ())
        self.assertFalse(run.call_args.kwargs["check"])
        self.assertFalse(run.call_args.kwargs["shell"])

    def test_timer_usage_helper_rejects_changed_approver_identity(self):
        identity = SimpleNamespace(pw_name="someone-else", pw_gid=1200)
        approver = UserAccount(1003, "parent", "Parent", True, False, True)
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwuid",
                        return_value=identity), \
                mock.patch("oh_no_parent_control.adapters.subprocess.run") as run:
            with self.assertRaisesRegex(TimerUsageError, "approver-identity-changed"):
                TimerUsage(object()).query_usage_as(1001, approver)
        run.assert_not_called()

    def test_timer_usage_helper_rejects_failure_and_malformed_output(self):
        identity = SimpleNamespace(pw_name="parent", pw_gid=1200)
        approver = UserAccount(1003, "parent", "Parent", True, False, True)
        outcomes = (
            (69, ""),
            (0, '{"not":"intervals"}'),
            (0, "[[false,20]]"),
        )
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwuid",
                        return_value=identity):
            for returncode, stdout in outcomes:
                with self.subTest(returncode=returncode, stdout=stdout), \
                        mock.patch("oh_no_parent_control.adapters.subprocess.run",
                                   side_effect=self._helper_result(
                                       stdout, returncode,
                                   )), \
                        self.assertRaises(TimerUsageError):
                    TimerUsage(object()).query_usage_as(1001, approver)

    def test_timer_usage_helper_bounds_output_before_reading_it(self):
        identity = SimpleNamespace(pw_name="parent", pw_gid=1200)
        approver = UserAccount(1003, "parent", "Parent", True, False, True)
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwuid",
                        return_value=identity), \
                mock.patch("oh_no_parent_control.adapters.subprocess.run",
                           side_effect=self._helper_result("12345")), \
                mock.patch(
                    "oh_no_parent_control.adapters.MAX_USAGE_HELPER_OUTPUT_BYTES", 4,
                ), self.assertRaisesRegex(TimerUsageError, "reply-too-large"):
            TimerUsage(object()).query_usage_as(1001, approver)

    def test_timer_usage_retains_terminal_query_category_without_private_output(self):
        identity = SimpleNamespace(pw_name="private-child-name", pw_gid=1201)
        for status, category in ((75, "busy"), (79, "timeout"), (80, "access-denied")):
            with self.subTest(category=category), \
                    mock.patch("oh_no_parent_control.adapters.pwd.getpwuid", return_value=identity), \
                    mock.patch("oh_no_parent_control.adapters.subprocess.run",
                               side_effect=self._helper_result("private error details", status)), \
                    self.assertLogs("onpc.adapters", level="WARNING") as logs, \
                    self.assertRaises(TimerUsageError) as raised:
                TimerUsage(object()).query_usage(1001)
            self.assertEqual(raised.exception.category, "backend-unavailable")
            output = "\n".join(logs.output)
            self.assertIn(f"QueryUsage failed category={category}", output)
            self.assertNotIn("private", output)
            self.assertNotIn("1001", output)

    def test_timer_usage_records_a_stretch_as_the_child(self):
        identity = SimpleNamespace(pw_name="private-child-name", pw_gid=1201)
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwuid", return_value=identity), \
                mock.patch("oh_no_parent_control.adapters.subprocess.run",
                           side_effect=self._helper_result("")) as run:
            TimerUsage(object()).record_usage(1001, 100, 160)
            self.assertEqual(run.call_args.args[0], [
                "/usr/libexec/oh-no-parent-control-query-usage", "--record", "100", "160"])
            self.assertEqual((run.call_args.kwargs["user"], run.call_args.kwargs["group"]), (1001, 1201))
            self.assertEqual(run.call_args.kwargs["extra_groups"], ())
            # Malcontent cannot save a stretch that ends where it starts.
            with self.assertRaises(ValueError):
                TimerUsage(object()).record_usage(1001, 160, 160)
            self.assertEqual(run.call_count, 1)
        with mock.patch("oh_no_parent_control.adapters.pwd.getpwuid", return_value=identity), \
                mock.patch("oh_no_parent_control.adapters.subprocess.run",
                           side_effect=self._helper_result("private error details", 75)), \
                self.assertLogs("onpc.adapters", level="WARNING") as logs, \
                self.assertRaises(TimerUsageError):
            TimerUsage(object()).record_usage(1001, 100, 160)
        self.assertIn("RecordUsage failed category=busy", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
