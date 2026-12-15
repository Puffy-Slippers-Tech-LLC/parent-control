"""Carry active Plasma desktop expiry through a broker service stop."""

from __future__ import annotations

import os
import signal
import sys
import time

from common.oh_no_parent_control_ui.diagnostic_events import (
    configure_console, operation_scope, record_exception, run_cli,
)
from common.oh_no_parent_control_ui.reboot import product_reboot_required

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from . import config
from .adapters import BROKER_NAME, AccountsService, LogindSessions, TimerUsage, name_has_owner
from .core import BackendFailure, Broker, SESSION_LOCK_TIMEOUT_SECONDS, SessionOwnerChanged, emit_backend_failure
from .desktops import desktop_pairing, needs_logind_protection
from .preferences import PreferenceStore

RECHECK_SECONDS = 5
STARTUP_SECONDS = 15


def _begin_watch(wait):
    """Retry the initial snapshot, keeping the first logind owner we obtain."""
    deadline = time.monotonic() + STARTUP_SECONDS
    connection = sessions = None

    def remaining():
        return min(SESSION_LOCK_TIMEOUT_SECONDS, deadline - time.monotonic())

    while True:
        try:
            if connection is None:
                connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            # Wait for the outgoing broker, even during a combined restart.
            # Its successor stops us before recovering grants or recording use.
            # A manual start beside a healthy broker must leave it alone.
            if name_has_owner(connection, BROKER_NAME, timeout_ms=max(1, int(remaining() * 1000))):
                if wait(min(1, remaining())) or remaining() <= 0:
                    return None
                continue
            if sessions is None:
                sessions = LogindSessions(connection).pin(timeout_seconds=remaining())
            else:
                sessions.verify_owner(timeout_seconds=remaining())
            current = sessions.for_user(None, timeout_seconds=remaining(), skip_vanished=True)
            break
        except SessionOwnerChanged:
            return None
        except (GLib.Error, OSError, RuntimeError) as error:
            record_exception(error)
            if remaining() <= 0:
                raise
            if wait(min(1, remaining())):
                return None

    watched = {
        session.path: session for session in current
        if session.active and not session.remote and session.state == "active"
        and (pairing := desktop_pairing(session.service, session.desktop, session.kind)) is not None
        and pairing.protects_logind and pairing.broker_enforces_expiry
    }
    if not watched:
        return None
    preferences = PreferenceStore()
    broker = Broker(lambda: config.load(config.CONFIG_PATH), None,
                    AccountsService(connection, preferences=preferences), preferences,
                    timer_usage=TimerUsage(connection), sessions=sessions)
    return broker, watched


@operation_scope
def _apply_deadlines(broker, watched, *, retrying_lock):
    try:
        return broker.apply_usable_time(watched=watched, retrying_lock=retrying_lock)
    except BackendFailure as error:
        emit_backend_failure(error, original=error.__cause__)
        record_exception(error)
        return broker.expiry_lock_retry_delay()


def main() -> int:
    configure_console()
    if os.geteuid() != 0:
        raise PermissionError("desktop expiry requires root")
    if not needs_logind_protection() or product_reboot_required():
        return 0

    loop = GLib.MainLoop()
    stopped = False

    def stop():
        nonlocal stopped
        stopped = True
        loop.quit()
        return GLib.SOURCE_REMOVE

    for signum in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signum, stop)

    def wait(delay):
        timer = GLib.timeout_source_new(max(50, int(delay * 1000)))
        timer.set_callback(lambda *_: loop.quit())
        timer.attach(None)
        try:
            loop.run()
        finally:
            timer.destroy()
        return stopped

    watch = _begin_watch(wait)
    if watch is None:
        return 0
    broker, watched = watch
    retrying_lock = False
    while watched and not stopped:
        delay = _apply_deadlines(broker, watched, retrying_lock=retrying_lock)
        retrying_lock = broker.expiry_lock_retry_delay() is not None
        if watched:
            wait(RECHECK_SECONDS if delay is None else min(RECHECK_SECONDS, delay))
    return 0


if __name__ == "__main__":
    sys.exit(run_cli(main, failure_component="broker"))
