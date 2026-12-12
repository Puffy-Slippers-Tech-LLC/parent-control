"""Exercise the generated logind restrictions on an isolated system bus."""

from contextlib import ExitStack, nullcontext
import os
from unittest.mock import Mock, patch

from dbusmock.testcase import BusType
from gi.repository import Gio, GLib
import pytest

from oh_no_parent_control import plasma_policy
from oh_no_parent_control.core import SessionState
from tests.support.dbus import DBUS_INTERFACE, DBUS_NAME, DBUS_PATH, close_connection, open_bus
from tests.support.private_dbus import private_bus


LOGIN = "org.freedesktop.login1"
PATH = "/org/freedesktop/login1"


@pytest.fixture
def policy_path(tmp_path, monkeypatch):
    directory = tmp_path / "plasma"
    directory.mkdir()
    directory.chmod(0o755)
    path = directory / "limits.conf"
    monkeypatch.setattr(plasma_policy, "POLICY_PATH", path)
    monkeypatch.setattr(plasma_policy, "POLICY_OWNER", os.getuid())
    locker_link = tmp_path / "kscreenlockerrc"
    locker_link.symlink_to(directory / plasma_policy.LOCKER_NAME)
    monkeypatch.setattr(plasma_policy, "LOCKER_LINK", locker_link)
    return path


def test_only_the_managed_user_loses_unlock_and_idle_writes(policy_path):
    with patch.dict(os.environ), private_bus(BusType.SYSTEM, policy=policy_path) as bus, ExitStack() as owned:
        def connect():
            connection = open_bus(bus.address)
            owned.callback(close_connection, connection)
            return connection

        logind, client = connect(), connect()
        result = logind.call_sync(
            DBUS_NAME, DBUS_PATH, DBUS_INTERFACE, "RequestName", GLib.Variant("(su)", (LOGIN, 0)),
            GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 3000, None,
        )
        assert result.unpack() == (1,)

        def check(connection, destination, member, *, denied=False):
            manager = member.endswith(("Session", "Sessions"))
            interface = LOGIN + (".Manager" if manager else ".Session")
            target = PATH if manager else PATH + "/session/_32"
            # An unimplemented object answers UnknownMethod only if the bus
            # actually delivered the call. A blocked call fails on the bus.
            with pytest.raises(GLib.Error) as failure:
                connection.call_sync(destination, target, interface, member, None, None,
                                     Gio.DBusCallFlags.NONE, 3000, None)
            assert Gio.dbus_error_get_remote_error(failure.value) == (
                "org.freedesktop.DBus.Error.AccessDenied" if denied else "org.freedesktop.DBus.Error.UnknownMethod"
            )

        policy = plasma_policy.PlasmaPolicy(client)
        uid = os.getuid()
        other = 1001 if uid != 1001 else 1002
        policy.set_enabled(other, True)
        check(client, LOGIN, "Unlock")
        with patch.object(policy, "_reload", side_effect=RuntimeError("no reload reply")):
            with pytest.raises(RuntimeError):
                policy.set_enabled(uid, True)
        assert policy.owned_uids() == {uid, other}
        locker = policy_path.parent / plasma_policy.LOCKER_NAME
        assert locker.read_bytes() == plasma_policy.LOCKER_CONFIG
        with locker.open("rb") as stream:
            acl = policy._locker_acl(stream.fileno(), "/usr/bin/getfacl", "--omit-header", "--numeric").splitlines()
        assert acl == ["user::rw-", *(f"user:{allowed}:r--" for allowed in sorted((uid, other))),
                       "group::---", "mask::r--", "other::---"]
        for sender in (client, connect()):
            for destination in (LOGIN, logind.get_unique_name()):
                for member in ("Unlock", "UnlockSession", "UnlockSessions", "SetIdleHint"):
                    check(sender, destination, member, denied=True)
            for member in ("Lock", "GetSession", "SetLockedHint"):
                check(sender, LOGIN, member)
        # D-Bus allows a caller to omit the interface header.
        message = Gio.DBusMessage.new_method_call(LOGIN, PATH + "/session/self", None, "Unlock")
        reply, _ = client.send_message_with_reply_sync(message, Gio.DBusSendMessageFlags.NONE, 3000, None)
        assert reply.get_error_name() == "org.freedesktop.DBus.Error.AccessDenied"
        # Restart with the first user's protection still in force, then
        # release just that user, including their already-open connection.
        with patch.object(policy, "_reload", side_effect=RuntimeError("no reload reply")):
            with pytest.raises(RuntimeError):
                policy.set_enabled(uid, False)
        policy = plasma_policy.PlasmaPolicy(client)
        assert policy.owned_uids() == {other}
        check(client, LOGIN, "Unlock")
        check(client, LOGIN, "SetIdleHint")
        # Uninstall retires the entire owned file. Retry the reload even
        # when a previous attempt removed the file before losing the reply.
        policy.set_enabled(uid, True)
        check(client, LOGIN, "Unlock", denied=True)
        with patch.object(policy, "_reload", side_effect=RuntimeError("no reload reply")):
            with pytest.raises(RuntimeError):
                policy.remove()
        assert not policy_path.exists()
        assert not locker.exists()
        policy = plasma_policy.PlasmaPolicy(client)
        with patch.object(policy, "_reload", wraps=policy._reload) as reload:
            policy.remove()
        reload.assert_called_once_with()
        assert not policy.owned_uids()
        check(client, LOGIN, "Unlock")
        check(client, LOGIN, "SetIdleHint")


def test_policy_reconciliation_preserves_unowned_rules(tmp_path, policy_path):
    path = policy_path
    policy = plasma_policy.PlasmaPolicy(None)
    other = tmp_path / "local.conf"
    other.write_text('<busconfig><policy user="1001"><allow own="org.example.Local"/></policy></busconfig>')
    path.write_bytes(other.read_bytes())
    with pytest.raises(RuntimeError):
        policy.set_enabled(1001, False)
    with pytest.raises(RuntimeError):
        policy.remove()
    assert path.read_bytes() == other.read_bytes()
    path.unlink()
    path.symlink_to(other)
    with pytest.raises(OSError):
        policy.set_enabled(1001, True)
    assert path.is_symlink() and path.samefile(other)
    path.unlink()
    plasma_policy.LOCKER_LINK.unlink()
    plasma_policy.LOCKER_LINK.write_bytes(b"[Daemon]\nAutolock=false\n")
    with pytest.raises(OSError):
        policy.set_enabled(1001, True)
    assert plasma_policy.LOCKER_LINK.read_bytes() == b"[Daemon]\nAutolock=false\n"
    assert not path.exists()


def test_interrupted_locker_publication_leaves_a_single_link_and_can_be_retried(policy_path):
    locker = policy_path.parent / plasma_policy.LOCKER_NAME
    policy = plasma_policy.PlasmaPolicy(Mock())
    real_link = os.link

    def interrupt_after_publication(*args, **kwargs):
        assert not list(policy_path.parent.iterdir())
        real_link(*args, **kwargs)
        assert locker.stat().st_nlink == 1
        assert list(policy_path.parent.iterdir()) == [locker]
        raise InterruptedError("stopped just after locker publication")

    with patch.object(plasma_policy.os, "link", side_effect=interrupt_after_publication):
        with pytest.raises(InterruptedError, match="just after locker publication"):
            policy.set_enabled(1001, True)

    assert locker.read_bytes() == plasma_policy.LOCKER_CONFIG
    assert not policy_path.exists()
    restarted = plasma_policy.PlasmaPolicy(Mock())
    assert restarted.owned_uids() == set()
    restarted.set_enabled(1001, True)
    assert restarted.owned_uids() == {1001}
    assert locker.stat().st_nlink == 1
    restarted.remove()
    assert not list(policy_path.parent.iterdir())


def test_live_plasma_locker_reloads_verified_policy_when_access_changes(policy_path, sddm_hooks):
    sddm_hooks.touch()
    session = SessionState("/org/freedesktop/login1/session/plasma", "plasma", 1001,
                           False, False, True, "online", "wayland", 1, "sddm", "KDE")
    sessions = Mock()
    sessions.for_user.return_value = (session,)
    transport, bus = Mock(), Mock()
    transport.live_child_bus.side_effect = lambda *_args, **_kwargs: nullcontext((bus, lambda: 3))
    observed = []

    def call(destination, path, interface, method, _parameters, *_args):
        if method == "GetNameOwner":
            return GLib.Variant("(s)", (":1.3",))
        if method == "GetConnectionUnixProcessID":
            return GLib.Variant("(u)", (1234,))
        assert (destination, path, interface, method) == (":1.3", "/ScreenSaver", "org.kde.screensaver", "configure")
        with (policy_path.parent / plasma_policy.LOCKER_NAME).open("rb") as stream:
            acl = plasma_policy.PlasmaPolicy._locker_acl(stream.fileno(), "/usr/bin/getfacl", "--omit-header", "--numeric")
        observed.append("user:1001:r--" in acl)
        return GLib.Variant("()", ())

    bus.call_sync.side_effect = call
    policy = plasma_policy.PlasmaPolicy(Mock(), sessions=sessions, transport=transport)
    with patch.object(plasma_policy, "verified_compositor", return_value=nullcontext()) as verify:
        policy.set_enabled(1001, True)
        policy.set_enabled(1001, True)  # An unchanged pass does not restart the idle timer.
        policy.set_enabled(1001, False)
    assert observed == [True, False]
    assert [call.args for call in verify.call_args_list] == [
        (1234, 1001, plasma_policy.LOCKER_LINK.parent), (1234, 1001, None),
    ]
    assert sessions.verify_plasma_compositor.call_count == 2
    sessions.lock.assert_called_once_with(session.session_id, timeout_seconds=3)
