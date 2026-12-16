"""Stock SDDM return evidence over a private logind and broker bus."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
import time

import pytest
from gi.repository import Gio, GLib

from oh_no_parent_control import sddm_return
from tests.support.dbus import (
    DBUS_INTERFACE, DBUS_NAME, DBUS_PATH, broker_service, call, close_connection, open_bus, spin_until,
)


STATION_UID = 1003
STATION = "oh-no-parent-control"


@pytest.fixture
def display(dbusmock_system, sddm_hooks):
    sddm_hooks.touch()
    with ExitStack() as owned:
        connection = open_bus(dbusmock_system.address)
        owned.callback(close_connection, connection)
        for name in (sddm_return.LOGIN, sddm_return.DISPLAY):
            reply = connection.call_sync(
                DBUS_NAME, DBUS_PATH, DBUS_INTERFACE, "RequestName", GLib.Variant("(su)", (name, 0)),
                GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 3000, None,
            )
            assert reply.unpack() == (1,)
        sessions = {}
        details = {}
        ending = []

        def register(path, xml, method):
            node = Gio.DBusNodeInfo.new_for_xml(xml)
            identifier = connection.register_object_with_closures2(path, node.interfaces[0], method, None, None)
            assert identifier
            owned.callback(connection.unregister_object, identifier)

        def list_sessions(_connection, _sender, _path, _interface, _method, _args, invocation):
            listed = sorted(sessions.values())
            while ending:
                remove(ending.pop())
            invocation.return_value(GLib.Variant("(a(susso))", (listed,)))

        register(sddm_return.LOGIN_PATH, """<node><interface name='org.freedesktop.login1.Manager'>
          <method name='ListSessions'><arg type='a(susso)' direction='out'/></method>
          </interface></node>""", list_sessions)

        def seats(_connection, _sender, _path, _interface, _method, args, invocation):
            assert args.unpack() == (sddm_return.DISPLAY, "Seats")
            invocation.return_value(GLib.Variant("(v)", (GLib.Variant("ao", [
                "/org/freedesktop/DisplayManager/Seat0", "/org/freedesktop/DisplayManager/Seat1",
            ]),)))

        register(sddm_return.DISPLAY_PATH, """<node><interface name='org.freedesktop.DBus.Properties'>
          <method name='Get'><arg type='s' direction='in'/><arg type='s' direction='in'/>
          <arg type='v' direction='out'/></method></interface></node>""", seats)

        def add(session_id, seat, started, service="sddm", state="online", *,
                uid=1002, name="child", desktop="KDE"):
            path = f"{sddm_return.LOGIN_PATH}/session/{session_id}"
            sessions[session_id] = (session_id, uid, name, seat, path)
            already_registered = session_id in details
            details[session_id] = (started, service, state, desktop)
            if already_registered:
                return

            def properties(_connection, _sender, _path, _interface, _method, _args, invocation):
                if session_id not in sessions:
                    invocation.return_dbus_error("org.freedesktop.login1.NoSuchSession", "session ended")
                    return
                started, service, state, desktop = details[session_id]
                uid = sessions[session_id][1]
                invocation.return_value(GLib.Variant("(a{sv})", ({
                    "Id": GLib.Variant("s", session_id), "Service": GLib.Variant("s", service),
                    "Class": GLib.Variant("s", "user"), "Desktop": GLib.Variant("s", desktop),
                    "State": GLib.Variant("s", state), "Type": GLib.Variant("s", "wayland"),
                    "TimestampMonotonic": GLib.Variant("t", started), "Remote": GLib.Variant("b", False),
                    "User": GLib.Variant("(uo)", (uid, f"/org/freedesktop/login1/user/_{uid}")),
                },)))

            register(path, """<node><interface name='org.freedesktop.DBus.Properties'>
              <method name='GetAll'><arg type='s' direction='in'/><arg type='a{sv}' direction='out'/>
              </method></interface></node>""", properties)

        def remove(session_id, *, while_listing=False):
            if while_listing:
                ending.append(session_id)
                return
            *_, path = sessions.pop(session_id)
            connection.emit_signal(None, sddm_return.LOGIN_PATH, sddm_return.LOGIN + ".Manager",
                                   "SessionRemoved", GLib.Variant("(so)", (session_id, path)))

        yield add, remove


def observe(harness):
    return call(harness.client, "ObserveSddmReturn", GLib.Variant("(u)", (os.getpid(),)), "(b)").unpack()


def lookup(harness, helper_started):
    args = GLib.Variant("(ussut)", (1002, "child", "sddm", os.getpid(), helper_started))
    return call(harness.client, "GetSddmReturn", args, "(usst)").unpack()


def fresh_start(harness, helper_started, uid, name):
    args = GLib.Variant("(ussut)", (uid, name, "sddm", os.getpid(), helper_started))
    return call(harness.client, "VerifySddmFreshStart", args, "(b)").unpack()


def boot_ns():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def test_return_evidence_survives_only_its_own_observation(
        display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch):
    add, _ = display
    add("c0", "seat0", 500, state="closing")  # SDDM never returns to a signed-out desktop.
    add("c1", "seat0", 1000)
    cmdline = tmp_path / "cmdline"
    arguments = b"sddm-helper\0--socket\0/run/socket\0--id\0" + b"1\0--user\0child\0"
    cmdline.write_bytes(arguments)
    helper_started = 0
    monkeypatch.setattr(sddm_return, "_helper_origin", lambda: (tmp_path, os.getpid(), helper_started))
    with (broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness,
          ThreadPoolExecutor(max_workers=1) as worker):
        def invoke(function, *args):
            result = worker.submit(function, harness.client, *args)
            spin_until(result.done)
            return result.result()

        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 1002)
        with pytest.raises(GLib.Error, match="AccessDenied"):
            observe(harness)
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert invoke(sddm_return.observe_greeter)
        helper_started = boot_ns()
        assert invoke(sddm_return.verified_return, 1002, "child", "sddm") == sddm_return.VerifiedReturn(
            1002, "sddm", "c1", 1000)
        with pytest.raises(ValueError, match="unverified SDDM helper arguments"):
            invoke(sddm_return.verified_return, 1002, "other-child", "sddm")
        cmdline.write_bytes(arguments + b"--start\0plasma\0")
        assert invoke(sddm_return.verified_return, 1002, "child", "sddm") is None
        assert not invoke(sddm_return.verify_fresh_start, 1002, "child", "sddm")
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert lookup(harness, helper_started) == (0, "", "", 0)
        assert observe(harness) == (True,)
        assert lookup(harness, helper_started) == (0, "", "", 0)
        assert lookup(harness, boot_ns()) == (1002, "sddm", "c1", 1000)


def test_fresh_start_requires_evidence_that_no_session_was_selected(
        display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch):
    add, remove = display
    (tmp_path / "cmdline").write_bytes(
        b"sddm-helper\0--socket\0/run/socket\0--id\0" + b"1\0--user\0child\0--start\0plasma\0")
    helper_started = 0
    monkeypatch.setattr(sddm_return, "_helper_origin", lambda: (tmp_path, os.getpid(), helper_started))
    with (broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness,
          ThreadPoolExecutor(max_workers=1) as worker):
        def verified():
            result = worker.submit(sddm_return.verify_fresh_start, harness.client, 1002, "child", "sddm")
            spin_until(result.done)
            return result.result()

        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        # SDDM returns to none of these: the desktop just signed out of, its
        # service manager and a console login that ends during the snapshot.
        add("ended", "seat0", 500, state="closing")
        add("manager", "seat0", 600, "systemd-user")
        add("console", "seat0", 700, "login")
        remove("console", while_listing=True)
        assert observe(harness) == (True,)
        helper_started = boot_ns()
        assert verified()
        remove("manager")
        assert verified()
        # SDDM may retain an old --start argument while selecting this session.
        # logind can give it an ID whose earlier removal changed nothing.
        remove("ended")
        add("ended", "seat1", 1000)
        helper_started = boot_ns()
        assert not verified()
        remove("ended")
        assert not verified()  # The missing selected session does not make this fresh.
        assert observe(harness) == (True,)
        assert not verified()  # An earlier helper cannot use the later greeter's snapshot.
        helper_started = boot_ns()
        assert verified()


@pytest.mark.parametrize("startup_service", ["sddm", None, "login"])
def test_older_desktop_on_another_seat_does_not_replace_the_selected_one(
        display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch, startup_service):
    add, remove = display
    # SDDM chooses the first online session. The second entry predates PAM
    # in both histories and would pass a lookup limited to the current list.
    if startup_service:
        add("chosen", "seat0", 2000, startup_service)
    add("older", "seat1", 1000)
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert observe(harness) == (True,)
        if startup_service == "login":
            remove("chosen")  # logind can recycle an old ID under a new service.
        if startup_service != "sddm":
            add("chosen", "seat0", 2000)
        helper_started = boot_ns()
        assert lookup(harness, helper_started) == (0, "", "", 0)
        remove("chosen")
        assert lookup(harness, helper_started) == (0, "", "", 0)
        # A new greeter can see the sole remaining desktop. Overlapping
        # helpers from the earlier greeter cannot inherit its observation.
        assert observe(harness) == (True,)
        assert lookup(harness, helper_started) == (0, "", "", 0)
        assert lookup(harness, boot_ns()) == (1002, "sddm", "older", 1000)


@pytest.fixture
def station_identity(monkeypatch):
    monkeypatch.setattr(sddm_return.config, "load",
                        lambda _path: sddm_return.config.Configuration(kiosk_uid=STATION_UID))


def test_station_can_finish_signing_out_after_greeter_opens(
        display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch, station_identity):
    add, remove = display
    add("station", "seat0", 500, uid=STATION_UID, name=STATION, desktop=STATION)
    add("desktop", "seat0", 1000)
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert observe(harness) == (True,)
        remove("station", while_listing=True)
        assert lookup(harness, boot_ns()) == (1002, "sddm", "desktop", 1000)
        assert fresh_start(harness, boot_ns(), 1004, "another-child") == (True,)
        assert fresh_start(harness, boot_ns(), STATION_UID, "alias") == (False,)
        assert fresh_start(harness, boot_ns(), 1004, STATION) == (False,)

        # Reusing the station's ID does not hide a competing desktop.
        add("station", "seat1", 2000)
        assert lookup(harness, boot_ns()) == (0, "", "", 0)
        remove("station")
        assert lookup(harness, boot_ns()) == (0, "", "", 0)


@pytest.mark.parametrize("uid,name,desktop", [
    (1004, STATION, STATION),
    (STATION_UID, "alias", STATION),
    (STATION_UID, STATION, "KDE"),
])
def test_other_sddm_sessions_still_invalidate_return_evidence_on_removal(
        display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch, station_identity,
        uid, name, desktop):
    add, remove = display
    add("other", "seat1", 500, uid=uid, name=name, desktop=desktop)
    add("desktop", "seat0", 1000)
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert observe(harness) == (True,)
        assert lookup(harness, boot_ns()) == (1002, "sddm", "desktop", 1000)
        remove("other")
        assert lookup(harness, boot_ns()) == (0, "", "", 0)
