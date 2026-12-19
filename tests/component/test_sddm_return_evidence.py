"""Plasma greeter entry evidence over a private logind and broker bus."""

from concurrent.futures import ThreadPoolExecutor
import os
import time

import pytest
from gi.repository import GLib

from oh_no_parent_control import greeter_return
from tests.support.dbus import broker_service, call, plasma_display as display, spin_until


STATION_UID = 1003
STATION = "oh-no-parent-control"


@pytest.fixture
def sddm_display(display, sddm_hooks):
    sddm_hooks.touch()
    return display


def observe(harness, service="sddm-greeter", *, daemon=None):
    args = GLib.Variant("(su)", (service, os.getpid() if daemon is None else daemon))
    return call(harness.client, "ObserveGreeter", args, "(b)").unpack()


def lookup(harness, helper_started, service="sddm", *, daemon=None):
    args = GLib.Variant("(ussut)", (
        1002, "child", service, os.getpid() if daemon is None else daemon, helper_started,
    ))
    return call(harness.client, "GetGreeterReturn", args, "(usst)").unpack()


def fresh_start(harness, helper_started, uid, name, service="sddm"):
    args = GLib.Variant("(ussut)", (uid, name, service, os.getpid(), helper_started))
    return call(harness.client, "VerifyFreshStart", args, "(b)").unpack()


def boot_ns():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


@pytest.mark.parametrize("service", ["sddm", "plasmalogin"])
def test_return_evidence_survives_only_its_own_observation(
        display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch, plasma_hooks, request, service):
    manager, other = plasma_hooks if service == "sddm" else reversed(plasma_hooks)
    hooks = request.getfixturevalue(f"{service}_hooks")
    add, _, _ = display
    add("c0", "seat0", 500, service, state="closing")  # Neither manager reuses a signed-out desktop.
    add("c1", "seat0", 1000, service)
    cmdline = tmp_path / "cmdline"
    prefix = f"{service}-helper\0--socket\0/run/socket\0--id\0".encode() + b"1\0"
    greeter_args = prefix + f"--start\0greeter\0--user\0{manager.greeter_account}\0".encode()
    if service == "sddm":
        greeter_args += b"--display-server\0kwin_wayland --drm\0"
    cmdline.write_bytes(greeter_args + b"--greeter\0")
    helper_started = 0

    def helper_origin(expected_manager):
        assert expected_manager is manager
        return tmp_path, os.getpid(), helper_started

    monkeypatch.setattr(greeter_return, "_helper_origin", helper_origin)
    with (broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness,
          ThreadPoolExecutor(max_workers=1) as worker):
        def invoke(function, *args):
            result = worker.submit(function, harness.client, *args)
            spin_until(result.done)
            return result.result()

        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 1002)
        with pytest.raises(GLib.Error, match="AccessDenied"):
            observe(harness, manager.greeter_service)
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert observe(harness, manager.greeter_service) == (False,)  # Its own hook is missing.
        hooks.touch()
        assert observe(harness, manager.greeter_service, daemon=1) == (False,)
        assert not invoke(greeter_return.observe_greeter, manager.greeter_service, "child")
        cmdline.write_bytes(greeter_args)
        with pytest.raises(ValueError, match="unverified Plasma helper arguments"):
            invoke(greeter_return.observe_greeter, manager.greeter_service, manager.greeter_account)
        cmdline.write_bytes(greeter_args + b"--greeter\0")
        assert invoke(greeter_return.observe_greeter, manager.greeter_service, manager.greeter_account)
        helper_started = boot_ns()
        cmdline.write_bytes(prefix + b"--user\0child\0")
        assert invoke(greeter_return.verified_return, 1002, "child", service) == greeter_return.VerifiedReturn(
            1002, service, "c1", 1000)
        with pytest.raises(ValueError, match="unverified Plasma helper arguments"):
            invoke(greeter_return.verified_return, 1002, "other-child", service)
        other.hooks.touch()
        assert fresh_start(harness, helper_started, 1004, "new-child", other.services[0]) == (False,)
        assert lookup(harness, helper_started, service, daemon=1) == (0, "", "", 0)
        start = prefix + b"--start\0/usr/libexec/plasma-dbus-run-session-if-needed /usr/bin/startplasma-wayland\0"
        cmdline.write_bytes(start + b"--user\0child\0")
        assert invoke(greeter_return.verified_return, 1002, "child", service) is None
        assert not invoke(greeter_return.verify_fresh_start, 1002, "child", service)
        cmdline.write_bytes(start + b"--user\0new-child\0")
        assert invoke(greeter_return.verify_fresh_start, 1004, "new-child", service)
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert lookup(harness, helper_started, service) == (0, "", "", 0)
        assert observe(harness, manager.greeter_service) == (True,)
        assert lookup(harness, helper_started, service) == (0, "", "", 0)
        assert lookup(harness, boot_ns(), service) == (1002, service, "c1", 1000)
        # A later ListSessions reply with the same ID and path cannot hide a
        # different start time, even before a removal comes through the bus.
        add("c1", "seat0", 1500, service)
        assert lookup(harness, boot_ns(), service) == (0, "", "", 0)


def test_fresh_start_requires_evidence_that_no_session_was_selected(
        sddm_display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch):
    add, remove, _ = sddm_display
    (tmp_path / "cmdline").write_bytes(
        b"sddm-helper\0--socket\0/run/socket\0--id\0" + b"1\0--user\0child\0--start\0plasma\0")
    helper_started = 0
    monkeypatch.setattr(greeter_return, "_helper_origin", lambda _manager: (tmp_path, os.getpid(), helper_started))
    with (broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness,
          ThreadPoolExecutor(max_workers=1) as worker):
        def verified():
            result = worker.submit(greeter_return.verify_fresh_start, harness.client, 1002, "child", "sddm")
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
        add("unknown", "seat1", 2000, "")
        assert not verified()  # An unknown live service cannot rule out a competing desktop.
        assert observe(harness) == (True,)
        helper_started = boot_ns()
        assert not verified()  # It cannot be excluded from the original candidates either.
        add("unknown", "seat1", 2000, "sddm")  # Only the service changed.
        assert lookup(harness, helper_started) == (0, "", "", 0)
        assert observe(harness) == (True,)
        assert lookup(harness, boot_ns()) == (1002, "sddm", "unknown", 2000)


@pytest.mark.parametrize("startup_service", ["sddm", None, "login"])
def test_older_desktop_on_another_seat_does_not_replace_the_selected_one(
        sddm_display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch, startup_service):
    add, remove, _ = sddm_display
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


@pytest.mark.parametrize("name", [greeter_return.DISPLAY, greeter_return.LOGIN])
def test_owner_change_invalidates_the_observation_even_if_the_owner_returns(
        sddm_display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch, name):
    add, _, cycle_owner = sddm_display
    add("desktop", "seat0", 1000)
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert observe(harness) == (True,)
        assert lookup(harness, boot_ns()) == (1002, "sddm", "desktop", 1000)
        cycle_owner(name)
        # The daemon, connection and session are the same. Only the name
        # changes while the broker is waiting for the next PAM attempt.
        assert lookup(harness, boot_ns()) == (0, "", "", 0)
        assert observe(harness) == (True,)
        assert lookup(harness, boot_ns()) == (1002, "sddm", "desktop", 1000)


@pytest.fixture
def station_identity(monkeypatch):
    monkeypatch.setattr(greeter_return.config, "load",
                        lambda _path: greeter_return.config.Configuration(kiosk_uid=STATION_UID))


def test_station_can_finish_signing_out_after_greeter_opens(
        sddm_display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch, station_identity):
    add, remove, _ = sddm_display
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

        # A removal with the station's ID and a different path is unexpected.
        add("station", "seat0", 2500, uid=STATION_UID, name=STATION, desktop=STATION)
        assert observe(harness) == (True,)
        remove("station", reported_path=greeter_return.LOGIN_PATH + "/session/wrong")
        assert lookup(harness, boot_ns()) == (0, "", "", 0)


@pytest.mark.parametrize("uid,name,desktop", [
    (1004, STATION, STATION),
    (STATION_UID, "alias", STATION),
    (STATION_UID, STATION, "KDE"),
])
def test_other_sddm_sessions_still_invalidate_return_evidence_on_removal(
        sddm_display, dbusmock_system, dbusmock_session, tmp_path, monkeypatch, station_identity,
        uid, name, desktop):
    add, remove, _ = sddm_display
    add("other", "seat1", 500, uid=uid, name=name, desktop=desktop)
    add("desktop", "seat0", 1000)
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        monkeypatch.setattr(harness.service.credentials, "uid", lambda _: 0)
        assert observe(harness) == (True,)
        assert lookup(harness, boot_ns()) == (1002, "sddm", "desktop", 1000)
        remove("other")
        assert lookup(harness, boot_ns()) == (0, "", "", 0)
