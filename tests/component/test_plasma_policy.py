"""Exercise the generated logind restrictions on an isolated system bus."""

from contextlib import ExitStack, nullcontext
from dataclasses import replace
import errno
import os
from pathlib import Path
from unittest.mock import Mock, patch

from dbusmock.testcase import BusType
from gi.repository import Gio, GLib
import pytest

from oh_no_parent_control import plasma_lock, plasma_policy
from oh_no_parent_control.adapters import LogindSessions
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
    monkeypatch.setattr(plasma_policy, "SELINUX_ENFORCE", tmp_path / "enforce")
    monkeypatch.setattr(plasma_policy, "FEDORA_SELINUX_POLICY", tmp_path / "onpc-ssh-accounts.cil")
    return path


@pytest.fixture
def selinux_label(policy_path, monkeypatch):
    plasma_policy.SELINUX_ENFORCE.write_text("0\n")
    plasma_policy.FEDORA_SELINUX_POLICY.touch()
    label = Mock(return_value=b"system_u:object_r:system_dbusd_var_run_t:s0\0")
    monkeypatch.setattr(plasma_policy.os, "getxattr", label)
    return label


def test_verified_compositor_requires_a_unique_final_policy_directory(tmp_path, monkeypatch):
    # Pin our own PID and model its procfs entries around a packaged executable.
    pid = os.getpid()
    process = tmp_path / str(pid)
    process.mkdir()
    monkeypatch.setattr(plasma_lock, "_PROC", tmp_path)
    monkeypatch.setattr(plasma_lock, "_KWIN", Path("/usr/bin/true"))
    (process / "exe").symlink_to(plasma_lock._KWIN)
    (process / "status").write_bytes(b"Uid:\t1001\t1001\t1001\t1001\n")
    directory = plasma_policy.POLICY_PATH.parent
    policy = str(directory)
    home = tmp_path / "config"
    home.symlink_to(directory)

    def verify(*variables, uid=1001, required=directory):
        (process / "environ").write_bytes(b"".join(os.fsencode(item) + b"\0" for item in variables))
        with plasma_lock.verified_compositor(pid, uid, required):
            pass

    stock = f"XDG_CONFIG_DIRS=/etc/xdg:{policy}"
    kubuntu = f"XDG_CONFIG_DIRS=/home/child/.config/kdedefaults:/etc/xdg:/usr/share/kubuntu-default-settings/kf5-settings:{policy}"
    verify(stock)
    verify(kubuntu, "XDG_CONFIG_HOME=/home/child/.config")
    verify(f"XDG_CONFIG_DIRS=/tmp/child:{policy}")
    verify(stock, "XDG_CONFIG_DIRS=/etc/xdg")  # getenv reads the first value.
    verify(required=None)  # Disabling limits can reload a pre-install desktop.
    with pytest.raises(RuntimeError, match="native compositor"):
        verify(stock, uid=1002)

    for variables in (
        (), ("XDG_CONFIG_DIRS=/etc/xdg", stock), ("XDG_CONFIG_DIRS=/etc/xdg:/proc/self/cwd",),
        (stock + ":/proc/self/cwd",), (stock + ":/tmp/child",),
        (stock, f"XDG_CONFIG_HOME={policy}"), (stock, f"XDG_CONFIG_HOME={home}"),
    ):
        with pytest.raises(RuntimeError, match="locker policy location"):
            verify(*variables)
    for alias in (policy, policy + "/", f"//run//{directory.name}", f"/run/sub/../{directory.name}",
                  "\ufeff" + policy):
        with pytest.raises(RuntimeError, match="locker policy location"):
            verify(f"XDG_CONFIG_DIRS={alias}:/etc/xdg:/tmp/child:{policy}")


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
        # KWin loads global defaults before kscreenlockerrc. Lock both
        # forms of each key without freezing unrelated Daemon settings.
        locker = policy_path.parent / "system.kdeglobals"
        assert locker.read_text().splitlines()[1:] == [
            "[Daemon]",
            "Lock[$i]=true", "RequirePassword[$i]=true", "LockGrace[$i]=0",
            "Lock[][$i]=true", "RequirePassword[][$i]=true", "LockGrace[][$i]=0",
        ]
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
    locker = policy_path.parent / plasma_policy.LOCKER_NAME
    locker.write_bytes(b"[Daemon]\nAutolock=false\n")
    with pytest.raises(RuntimeError, match="unrecognized Plasma locker policy file"):
        policy.set_enabled(1001, True)
    assert locker.read_bytes() == b"[Daemon]\nAutolock=false\n"
    assert not path.exists()


@pytest.mark.parametrize("name", [".", "limits.conf", "system.kdeglobals"])
def test_wrong_selinux_label_prevents_reusing_plasma_policy(policy_path, selinux_label, name):
    connection = Mock()
    policy = plasma_policy.PlasmaPolicy(connection)
    policy.set_enabled(1001, True)
    connection.reset_mock()
    original = policy_path.read_bytes()
    wrong_inode = (policy_path.parent / name).stat().st_ino

    def label(descriptor, attribute):
        assert attribute == "security.selinux"
        if os.fstat(descriptor).st_ino == wrong_inode:
            return b"system_u:object_r:var_run_t:s0\0"
        return selinux_label.return_value

    selinux_label.side_effect = label
    with pytest.raises(RuntimeError, match="unexpected Plasma SELinux label"):
        policy.set_enabled(1002, True)
    assert policy_path.read_bytes() == original
    connection.call_sync.assert_not_called()


def test_wrong_selinux_label_prevents_publishing_plasma_policy(policy_path, selinux_label):
    connection = Mock()
    policy = plasma_policy.PlasmaPolicy(connection)

    def missing_locker_label(descriptor, attribute):
        assert attribute == "security.selinux"
        if os.fstat(descriptor).st_nlink == 0:
            raise OSError(errno.ENODATA, "missing SELinux context")
        return selinux_label.return_value

    selinux_label.side_effect = missing_locker_label
    with pytest.raises(RuntimeError, match=r"Plasma SELinux label could not be read for system\.kdeglobals"):
        policy.set_enabled(1001, True)
    assert not list(policy_path.parent.iterdir())
    connection.call_sync.assert_not_called()

    selinux_label.side_effect = None
    policy.set_enabled(1001, True)
    connection.reset_mock()
    original = policy_path.read_bytes()
    expected_paths = set(policy_path.parent.iterdir())
    original_inodes = {path.stat().st_ino for path in {*expected_paths, policy_path.parent}}

    def wrong_replacement_label(descriptor, attribute):
        assert attribute == "security.selinux"
        if os.fstat(descriptor).st_ino not in original_inodes:
            return b"system_u:object_r:var_run_t:s0\0"
        return selinux_label.return_value

    selinux_label.side_effect = wrong_replacement_label
    with pytest.raises(RuntimeError, match=r"unexpected Plasma SELinux label for limits\.conf"):
        policy.set_enabled(1002, True)
    assert policy_path.read_bytes() == original
    assert set(policy_path.parent.iterdir()) == expected_paths
    connection.call_sync.assert_not_called()

    selinux_label.side_effect = None
    policy.set_enabled(1002, True)
    assert policy.owned_uids() == {1001, 1002}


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
                           False, True, False, "active", "wayland", 1, "sddm", "KDE")
    background = replace(session, active=False, state="online")
    sessions = Mock()
    sessions.for_user.return_value = (session,)
    sessions.verify_plasma_compositor.side_effect = [replace(background, locked=True), background, background]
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
        sessions.lock.assert_called_once_with(session.session_id, timeout_seconds=3)
        locker = policy_path.parent / "system.kdeglobals"
        initial = locker.stat().st_mtime_ns
        policy.set_enabled(1001, True)  # An unchanged pass does not restart the idle timer.
        assert locker.stat().st_mtime_ns == initial
        policy.set_enabled(1001, False)
        assert locker.stat().st_mtime_ns >= initial + 1_000_000
        # The fresh observation after a switch can also find the desktop unlocked.
        sessions.for_user.return_value = (replace(session, locked=True),)
        policy.set_enabled(1001, True)
    assert observed == [True, False, True]
    assert [call.args for call in verify.call_args_list] == [
        (1234, 1001, policy_path.parent), (1234, 1001, None), (1234, 1001, policy_path.parent),
    ]
    assert [call.args[0] for call in sessions.verify_plasma_compositor.call_args_list] == [
        session, session, replace(session, locked=True),
    ]
    sessions.lock.assert_called_once_with(session.session_id, timeout_seconds=3)


def test_enabling_a_second_child_invalidates_cached_globals_even_on_retry(policy_path):
    policy = plasma_policy.PlasmaPolicy(Mock())
    policy.set_enabled(1001, True)
    locker = policy_path.parent / "system.kdeglobals"
    initial = locker.stat().st_mtime_ns
    with patch.object(plasma_policy.os, "utime", side_effect=InterruptedError):
        with pytest.raises(InterruptedError):
            policy.set_enabled(1002, True)
    # setfacl already succeeded. KConfig still needs a distinct millisecond
    # timestamp, even for two changes in the same clock tick.
    with patch.object(plasma_policy, "time_ns", return_value=initial):
        policy.set_enabled(1002, True)
    assert locker.stat().st_mtime_ns >= initial + 1_000_000
    assert policy.owned_uids() == {1001, 1002}


def test_locker_startup_can_wait_only_after_protected_sign_in(policy_path, sddm_hooks):
    sddm_hooks.touch()
    session = SessionState("/org/freedesktop/login1/session/plasma", "plasma", 1001,
                           False, True, False, "active", "wayland", 10_000_000, "sddm", "KDE")
    sessions = LogindSessions(None)
    sessions.for_user, sessions.find = Mock(), Mock()
    sessions._read_session = Mock(return_value=(session, "seat0"))
    sessions._plasma_compositor_matches = Mock(return_value=True)
    sessions.verify_plasma_compositor = Mock(wraps=sessions.verify_plasma_compositor)
    transport, bus = Mock(), Mock()
    transport.live_child_bus.side_effect = lambda *_args, **_kwargs: nullcontext((bus, lambda: 3))
    policy = plasma_policy.PlasmaPolicy(Mock(), sessions=sessions, transport=transport)
    missing = GLib.Error.new_literal(Gio.dbus_error_quark(), "no owner", Gio.DBusError.NAME_HAS_NO_OWNER)
    owner = GLib.Variant("(s)", (":1.3",))
    pid = GLib.Variant("(u)", (1234,))
    bus.call_sync.side_effect = missing
    with patch.object(plasma_policy, "monotonic", return_value=9) as clock:
        # Enabling limits on an existing desktop requires a live reload,
        # even if the desktop itself is only a second old.
        retained = replace(session, started_monotonic=8_000_000)
        sessions.for_user.return_value = (retained,)
        sessions.find.return_value = retained
        with pytest.raises(GLib.Error):
            policy.set_enabled(1001, True)

        sessions.for_user.return_value = ()
        policy.set_enabled(1001, True)
        clock.return_value = 11
        # Another sign-in and a pass before logind reports an active
        # desktop leave the first child's protection in place.
        policy.set_enabled(1002, True)
        policy.set_enabled(1001, True)
        sessions.for_user.return_value = (session,)
        sessions.find.return_value = session
        policy.set_enabled(1001, True)
        clock.return_value = 10 + plasma_policy.LOCKER_STARTUP_SECONDS
        with pytest.raises(GLib.Error):
            policy.set_enabled(1001, True)

        bus.call_sync.side_effect = [owner, pid, GLib.Variant("()", ())]
        with (
            patch.object(plasma_policy, "verified_compositor", return_value=nullcontext()) as verify,
            patch("oh_no_parent_control.adapters.native_lock_active", return_value=False),
        ):
            policy.set_enabled(1001, True)
        verify.assert_called_once_with(1234, 1001, policy_path.parent)
        sessions.verify_plasma_compositor.assert_called_once_with(session, 1234, timeout_seconds=3)
        assert bus.call_sync.call_args.args[:4] == (":1.3", "/ScreenSaver", "org.kde.screensaver", "configure")

        # Even a confirmed exit after PID lookup requires independent
        # evidence of sign-out. A live desktop still needs a reload.
        bus.call_sync.side_effect = [owner, pid, owner, pid]
        with patch.object(plasma_lock, "_pin", return_value=5), patch.object(plasma_lock, "select") as kernel:
            kernel.poll.return_value.poll.return_value = [(5, kernel.POLLIN)]
            with pytest.raises(ProcessLookupError):
                policy.set_enabled(1001, False)
            sessions.find.return_value = None
            policy.set_enabled(1001, False)

        # The owner can also exit between name and PID lookup during sign-out.
        bus.call_sync.side_effect = [owner, missing]
        sessions.find.reset_mock()
        sessions.find.return_value = replace(session, state="closing", active=False)
        policy.set_enabled(1001, False)
        sessions.find.assert_called_once_with(session.path, timeout_seconds=3)

        # A desktop can start closing while logind checks the seat and
        # session. Never send configure to an unverified compositor.
        sessions._plasma_compositor_matches.return_value = False
        closing = replace(session, state="closing", active=False)
        sessions._read_session.return_value = (closing, "seat0")
        sessions.find.side_effect = [session, closing]
        bus.call_sync.reset_mock()
        bus.call_sync.side_effect = [owner, pid, owner, pid]
        with patch.object(plasma_policy, "verified_compositor", return_value=nullcontext()):
            with pytest.raises(plasma_lock.PlasmaSessionMismatch):
                policy.set_enabled(1001, True)
            policy.set_enabled(1001, True)
        assert [call.args[3] for call in bus.call_sync.call_args_list] == [
            "GetNameOwner", "GetConnectionUnixProcessID",
        ] * 2
