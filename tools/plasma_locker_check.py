#!/usr/bin/python3 -I
"""Bind native locker authentication to the current logind session and policy."""

import os
import sys
import syslog
import time

from gi.repository import Gio, GLib

sys.path.extend(("/usr/lib/oh-no-parent-control", "/usr/lib/oh-no-parent-control/broker"))
from common.oh_no_parent_control_ui.diagnostic_events import check_failure  # noqa: E402
from oh_no_parent_control.adapters import LogindSessions  # noqa: E402


BROKER_NAME = "com.puffyslippers.OhNoParentControl1"
BROKER_PATH = "/com/puffyslippers/OhNoParentControl1"
ENTRY_TIMEOUT_MS = 120_000


def locker_identity(sessions, uid, pid):
    session = sessions.locker_session(uid, pid, timeout_seconds=5.0)
    if session is None or session.uid != uid:
        raise ValueError("unverified locker session")
    return session.service, session.session_id, session.started_monotonic


def verify_attempt(uid, pid):
    connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    sessions = LogindSessions(connection)
    identity = locker_identity(sessions, uid, pid)
    # Standard descriptors connect to the native root helper only. The helper
    # pins its peer and terminates this process when the attempt disconnects.
    os.write(1, b"R")
    if os.read(0, 1) != b"P":
        return 1
    if locker_identity(sessions, uid, pid) != identity:
        raise ValueError("locker session changed during authentication")

    deadline = time.clock_gettime_ns(time.CLOCK_BOOTTIME) + ENTRY_TIMEOUT_MS * 1_000_000
    allowed, = connection.call_sync(
        BROKER_NAME, BROKER_PATH, BROKER_NAME, "EnterLockedDesktop",
        GLib.Variant("(usstut)", (uid, *identity, pid, deadline)), GLib.VariantType.new("(b)"),
        Gio.DBusCallFlags.NONE, ENTRY_TIMEOUT_MS, None,
    ).unpack()
    if time.clock_gettime_ns(time.CLOCK_BOOTTIME) >= deadline:
        raise TimeoutError("locker entry timed out")
    if type(allowed) is not bool:
        raise ValueError("invalid locker policy reply")
    os.write(1, b"A" if allowed else b"D")
    return 0


def main():
    if os.getuid() != 0 or os.geteuid() != 0 or len(sys.argv) != 4:
        return 1
    service = sys.argv[3]
    try:
        uid, pid = (int(value) for value in sys.argv[1:3])
        if not 0 < uid <= 0xFFFFFFFF or not 1 < pid <= 0xFFFFFFFF:
            return 1
        return verify_attempt(uid, pid)
    except Exception as error:  # Any failure refuses. Name its cause.
        syslog.syslog(syslog.LOG_WARNING, f"onpc.plasma-locker check service={service} {check_failure(error)}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
