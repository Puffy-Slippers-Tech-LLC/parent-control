"""Exercise the generated logind restrictions on an isolated system bus."""

from contextlib import ExitStack
import os
from unittest.mock import patch

from dbusmock.testcase import BusType
from gi.repository import Gio, GLib
import pytest

from oh_no_parent_control import plasma_policy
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
        policy.set_enabled(other, False)
        assert not policy.owned_uids()


def test_policy_reconciliation_preserves_unowned_rules(tmp_path, policy_path):
    path = policy_path
    policy = plasma_policy.PlasmaPolicy(None)
    other = tmp_path / "local.conf"
    other.write_text('<busconfig><policy user="1001"><allow own="org.example.Local"/></policy></busconfig>')
    path.write_bytes(other.read_bytes())
    with pytest.raises(RuntimeError):
        policy.set_enabled(1001, False)
    assert path.read_bytes() == other.read_bytes()
    path.unlink()
    path.symlink_to(other)
    with pytest.raises(OSError):
        policy.set_enabled(1001, True)
    assert path.is_symlink() and path.samefile(other)
