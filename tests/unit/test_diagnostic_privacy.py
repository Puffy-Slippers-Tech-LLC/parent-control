"""Exercise the privacy boundary before storage and again before transport."""

import ast
import errno
from datetime import datetime, timedelta
from io import BytesIO
import json
import logging
import os
from pathlib import Path
from zipfile import ZipFile, ZipInfo
from zoneinfo import ZoneInfo

import pytest

from common.oh_no_parent_control_ui import diagnostic_events as events
from common.oh_no_parent_control_ui.diagnostic_bundle import build_bundle, validate_bundle
from common.oh_no_parent_control_ui.errors import ErrorReport
from oh_no_parent_control.logs import DailyLogWriter, BrokerFileHandler
from oh_no_parent_control.grant_diagnostics import GrantDiagnostics
from oh_no_parent_control.extension_manager import _stderr_reason, ExtensionManager
from oh_no_parent_control.adapters import AccountsService
from oh_no_parent_control.app_termination import AppTerminationError, RunningAppTerminator
from oh_no_parent_control.core import AccessDenied, BackendFailure, RollbackFailure
from oh_no_parent_control.service import Service, BUS_NAME
from gi.repository import GLib
from types import SimpleNamespace
from unittest.mock import Mock
from tests.support.broker import make_broker

def _journal_output(rows):
    """journalctl lists the newest matches first when --grep meets --lines."""
    return "\n".join(json.dumps(row) for row in reversed(rows))


SECRET = "Child Name /home/private-user/private-file private@example.test secret-token"


def test_plasma_login_export_keeps_verified_denials_separate_from_station_failures(tmp_path, caplog, monkeypatch):
    from common.oh_no_parent_control_ui.diagnostic_report import read_report
    from oh_no_parent_control import dependency_diagnostics as dependency

    uid = 987654
    base = {"_UID": "0", "_TRANSPORT": "syslog", "__REALTIME_TIMESTAMP": "1793400000000000"}
    station = dict(base, _EXE="/usr/bin/python3.14", _COMM="oh-no-parent-co",
                   SYSLOG_IDENTIFIER="oh-no-parent-control-login-check",
                   MESSAGE="onpc.pam kiosk identity stage=account outcome=unavailable reason=plasma-route")
    denial = dict(base, _EXE="/usr/libexec/plasmalogin-helper", MESSAGE=(
        "pam_unix(plasmalogin:auth): authentication failure; logname= uid=0 euid=0 tty= ruser= "
        "rhost=private-host  user=private-child"))
    account = dict(base, _EXE="/usr/bin/python3.14", MESSAGE=(
        "onpc.session-limit account outcome=denied-no-time service=plasmalogin target=[Child user]"))
    sign_in = [denial, account,
               dict(denial, _EXE="/home/private-user/plasmalogin-helper"),
               dict(denial, MESSAGE=denial["MESSAGE"].replace("plasmalogin", "gdm-password"))]
    query = Mock(side_effect=[_journal_output([station]), _journal_output(sign_in), ""])
    monkeypatch.setattr(dependency, "_query", query)
    lookup = Mock(return_value=SimpleNamespace(pw_uid=uid))
    monkeypatch.setattr(dependency.pwd, "getpwnam", lookup)
    with caplog.at_level("INFO"):
        dependency.collect_kiosk_admission_diagnostics()
        dependency.collect_sign_in_diagnostics({uid: "child"})
    lookup.assert_called_once_with("private-child")

    writer = DailyLogWriter(tmp_path / "logs")
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    with ZipFile(BytesIO(validate_bundle(writer.snapshot()))) as archive:
        logs, _ = read_report(archive)
        exported = [row for rows in logs.values() for row in rows]
        text = "".join(archive.read(name).decode() for name in archive.namelist())
    sign_in = [row["fields"] for row in exported if row["event"] == "sign-in.journal"]
    assert [(row["service"], row["role"], row["step"], row["outcome"]) for row in sign_in] == [
        ("plasmalogin", "child", "password", "wrong-credential"),
        ("plasmalogin", "child", "account", "denied-no-time")]
    station = next(row["fields"] for row in exported if row["event"] == "kiosk.admission-journal")
    assert {key: station[key] for key in ("source", "stage", "outcome", "reason")} == {
        "source": "identity", "stage": "account", "outcome": "unavailable", "reason": "plasma-route"}
    assert next(row["fields"] for row in exported if row["event"] == "sign-in.collection") == {
        "outcome": "partial", "count": 2, "rejected_count": 2}
    for identity in ("private", str(uid), "/usr/", "pam_unix", "plasmalogin-helper", "rhost="):
        assert identity not in text and identity not in caplog.text


def test_shell_query_and_owner_recheck_remain_distinct_in_export(tmp_path, caplog, monkeypatch):
    from contextlib import nullcontext
    from gi.repository import Gio
    from common.oh_no_parent_control_ui.diagnostic_report import read_report
    from oh_no_parent_control import extension_manager as module

    manager = ExtensionManager()
    owner = (SECRET, ":1.987654")
    connection = Mock()
    remaining = Mock()
    clock = Mock()
    monkeypatch.setattr(manager, "_live_session_address", lambda _: SECRET)
    monkeypatch.setattr(manager, "_live_child_bus", lambda *_: nullcontext((connection, None, remaining)))
    monkeypatch.setattr(manager, "_bus_shell_identity", lambda *_: owner)
    monkeypatch.setattr(manager, "_shell_owner", Mock(side_effect=[None, owner]))
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic_ns=clock))
    caplog.set_level(logging.INFO)

    # A spent budget can prevent the owner check from completing after a timeout.
    remaining.side_effect = [7.5, TimeoutError(SECRET)]
    clock.side_effect = [0, 7_500_000_000]
    connection.call_sync.side_effect = GLib.Error.new_literal(
        Gio.io_error_quark(), SECRET, Gio.IOErrorEnum.TIMED_OUT)
    with pytest.raises(TimeoutError):
        manager._runtime_state(Mock(), shell_owner=owner)
    # A reply from a departed owner still cannot verify the extension.
    remaining.side_effect = [1.5, 1.25]
    clock.side_effect = [0, 25_000_000]
    connection.call_sync.side_effect = None
    with pytest.raises(module.ChildExtensionSessionLost):
        manager._runtime_state(Mock(), shell_owner=owner)
    # A call rejected by the same Shell must retain its original cause.
    remaining.side_effect = [1.0, 0.9]
    clock.side_effect = [0, 2_000_000]
    rejected = Gio.DBusError.new_for_dbus_error("org.freedesktop.DBus.Error.InvalidArgs", SECRET)
    connection.call_sync.side_effect = rejected
    with pytest.raises(RuntimeError) as failure:
        manager._runtime_state(Mock(), shell_owner=owner)
    assert failure.value.__cause__ is rejected
    assert connection.call_sync.call_count == 3

    writer = DailyLogWriter(tmp_path)
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    with ZipFile(BytesIO(validate_bundle(writer.snapshot()))) as archive:
        logs, _ = read_report(archive)
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert [row["fields"] for rows in logs.values() for row in rows
            if row["event"] == "extension-manager.runtime-query"] == [
        dict(outcome="timeout", timeout_ms=7500, elapsed_ms=7500, owner_check="unverified"),
        dict(outcome="reply", timeout_ms=1500, elapsed_ms=25, owner_check="changed"),
        dict(outcome="invalid-argument", timeout_ms=1000, elapsed_ms=2, owner_check="same")]
    for private in owner:
        assert private not in exported and private not in caplog.text


def test_monitor_signal_and_probe_failure_are_private_and_survive_export(tmp_path, caplog, monkeypatch):
    from oh_no_parent_control import extension_monitor as module

    with monkeypatch.context() as patch:
        patch.setattr(module.threading.Thread, "start", lambda _thread: None)
        monitor = module.ExtensionMonitor(Mock(), Mock(), Mock())
    watch = module._Watch(1001, connection=Mock(), shell_present=True)
    monitor.watches[1001] = watch
    monkeypatch.setattr(monitor, "_schedule", Mock())
    monkeypatch.setattr(monitor, "_retry", Mock())
    caplog.set_level(logging.INFO)
    monitor._signal(watch, "properties-signal", GLib.Variant("(sa{sv}as)", (
        module.INTERFACE, {"UserExtensionsEnabled": GLib.Variant("b", False),
                           SECRET: GLib.Variant("s", SECRET)}, [SECRET])))
    # Untrusted property values cannot become truthy switch observations.
    monitor._signal(watch, "properties-signal", GLib.Variant("(sa{sv}as)", (
        module.INTERFACE, {"UserExtensionsEnabled": GLib.Variant("s", SECRET)}, [])))
    oversized = Mock()
    oversized.get_size.return_value = 65537
    monitor._signal(watch, "properties-signal", oversized)
    oversized.unpack.assert_not_called()
    monitor.broker.extension_reconciliation_busy.return_value = False
    monkeypatch.setattr(monitor, "_call", Mock(side_effect=[({},), (True,)]))
    monitor._check(watch)
    rows = [events.decode(record.onpc_payload) for record in caplog.records]
    assert [row["fields"] for row in rows if row["event"] == "extension-manager.switch-signal"] == [
        {"global_enabled": False}]
    assert [row["fields"] for row in rows if row["event"] == "extension-manager.probe-failed"] == [
        {"stage": "validate-state"}]
    monitor._retry.assert_called_once_with(watch)
    monitor.manager.set_enabled.assert_not_called()
    # Failed diagnostics must still schedule the normal observation.
    monkeypatch.setattr(module.LOG, "info", Mock(side_effect=RuntimeError(SECRET)))
    monitor._signal(watch, "properties-signal", GLib.Variant("(sa{sv}as)", (
        module.INTERFACE, {"UserExtensionsEnabled": GLib.Variant("b", True)}, [])))
    assert monitor._schedule.call_count == 4
    writer = DailyLogWriter(tmp_path / "logs")
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    with ZipFile(BytesIO(validate_bundle(writer.snapshot()))) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert "extension-manager.switch-signal" in exported
    assert "extension-manager.probe-failed" in exported
    assert "diagnostic.rejected" not in exported
    assert SECRET not in exported and SECRET not in caplog.text


def test_recovery_contention_and_transitions_survive_export_without_private_data(tmp_path, caplog, monkeypatch):
    from contextlib import nullcontext
    from oh_no_parent_control import extension_monitor as monitor_module
    from oh_no_parent_control.core import Busy

    broker = make_broker()
    broker._accounts.extension = (0, 0)
    broker._preferences.values[1001]["parent_control_enabled"] = True
    with monkeypatch.context() as patch:
        patch.setattr(monitor_module.threading.Thread, "start", lambda _thread: None)
        monitor = monitor_module.ExtensionMonitor(broker, Mock(), Mock())
    watch = monitor_module._Watch(1001, connection=Mock(), shell_present=True)
    monitor.watches[1001] = watch
    monitor.manager.command_budget.return_value = nullcontext()
    watch.hint = "extension-signal"
    info = {"state": 2, "enabled": False, "name": SECRET, "error": SECRET}
    monkeypatch.setattr(monitor, "_observe", lambda _watch: (info, False))
    emit = monitor_module.LOG.info
    def record_after_recovery(*args, **kwargs):
        assert not broker._request_lock.locked()
        emit(*args, **kwargs)
    monkeypatch.setattr(monitor_module.LOG, "info", record_after_recovery)
    caplog.set_level(logging.INFO)
    # Recovery starts while holding the real broker transaction slot. A child
    # preparation races it; diagnostic collection must not admit the child.
    def recover(*_args, **_kwargs):
        with pytest.raises(Busy):
            broker.prepare_own_session(1001)
    monitor.manager.set_enabled.side_effect = recover
    monitor._check(watch)
    assert broker.prepare_own_session(1001) is False
    monitor._reconcile(watch, {"state": 1, "enabled": True}, True)
    count = len(caplog.records)
    monitor._reconcile(watch, {"state": 1, "enabled": True}, True)
    assert len(caplog.records) == count  # Healthy observations do not spam.
    # The public selection detail can change before state/global changes. Keep
    # it distinct from the global switch, without querying private list values.
    monitor._reconcile(watch, {"state": 1, "enabled": False}, True)
    monitor._reconcile(watch, {"state": 1, "enabled": SECRET}, True)
    rows = [events.decode(record.onpc_payload) for record in caplog.records]
    busy = next(row["fields"] for row in rows if row["event"] == "core.transaction-busy")
    assert busy["requested"] == "session-prepare"
    assert busy["holder"] == "extension-monitor" and busy["holder_known"]
    assert busy["elapsed_ms"] >= 0
    states = [row["fields"] for row in rows if row["event"] == "extension-manager.monitor-state"]
    assert [(row["previous_state"], row["state"], row["global_enabled"]) for row in states] == [
        (0, 2, False), (2, 1, True)]
    decisions = [row["fields"]["outcome"] for row in rows if row["event"] == "extension-manager.monitor-decision"]
    assert decisions == ["started", "accepted", "unchanged"]
    selections = [row["fields"] for row in rows if row["event"] == "extension-manager.monitor-selection"]
    assert [row["change"] for row in selections] == [
        "first-observation", "global-and-selection", "product-selection", "product-selection"]
    assert [(row["previous_selected"], row["selected"]) for row in selections] == [
        ("unknown", "false"), ("false", "true"), ("true", "false"), ("false", "unknown")]
    assert selections[0]["previous_global"] == "unknown"
    assert selections[1]["previous_global"] == "false" and selections[1]["global_enabled"]
    writer = DailyLogWriter(tmp_path / "logs")
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    with ZipFile(BytesIO(validate_bundle(writer.snapshot()))) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert "core.transaction-busy" in exported and "monitor-state" in exported
    assert "diagnostic.rejected" not in exported
    assert SECRET not in exported and SECRET not in caplog.text
    # Check the actual fixture identity in fields, excluding incidental digits
    # in timestamps and elapsed durations in the rendered archive.
    assert 1001 not in [value for row in rows for value in row["fields"].values()]


def test_logging_failure_cannot_change_recovery_or_busy_outcome(monkeypatch):
    from oh_no_parent_control import core, extension_monitor as monitor_module
    from oh_no_parent_control.core import Busy

    broker = make_broker()
    broker._accounts.extension = (0, 0)
    assert broker._acquire_request_lock("extension-monitor")
    with monkeypatch.context() as patch:
        patch.setattr(core.LOG, "info", Mock(side_effect=RuntimeError(SECRET)))
        with pytest.raises(Busy):
            broker.prepare_own_session(1001)
    broker._release_request_lock()
    assert broker.prepare_own_session(1001) is False
    with monkeypatch.context() as patch:
        patch.setattr(monitor_module.threading.Thread, "start", lambda _thread: None)
        monitor = monitor_module.ExtensionMonitor(broker, Mock(), Mock())
    monkeypatch.setattr(monitor_module.LOG, "info", Mock(side_effect=RuntimeError(SECRET)))
    watch = monitor_module._Watch(987654)
    monitor._reconcile(watch, {"state": 2}, False)
    monitor.manager.set_enabled.assert_called_once_with(987654, True, recover_global_switch=True)
    # Unknown holder remains explicitly unknown instead of borrowing old data.
    assert broker._request_lock.acquire(blocking=False)
    try:
        with pytest.raises(Busy):
            broker.prepare_own_session(1001)
    finally:
        broker._request_lock.release()


@pytest.mark.parametrize("instance", ["ubuntu", "classic"])
def test_shell_crash_and_extension_candidates_survive_export_without_identifiers(tmp_path, caplog, monkeypatch, instance):
    from oh_no_parent_control import dependency_diagnostics as dependency
    from oh_no_parent_control.extension_manager import UUID

    uid = 987654
    base = {"_UID": str(uid), "_TRANSPORT": "journal", "__REALTIME_TIMESTAMP": "1793400000000000"}
    unit = f"org.gnome.Shell@{instance}.service"
    shell = {**base, "_EXE": "/usr/bin/gnome-shell", "_SYSTEMD_USER_UNIT": unit}
    manager = {**base, "_EXE": "/usr/lib/systemd/systemd", "_COMM": "systemd"}
    # Equal timestamp precision must not reorder errors after the crash. Error
    # volume must not evict the actual crash/recovery witnesses either.
    rows = [{**shell, "_SYSTEMD_USER_UNIT": "org.gnome.Shell@user.service",
             "MESSAGE": "JS ERROR: Extension private@example.test: " + SECRET}] * 24 + [
        {**shell, "MESSAGE": "JS ERROR: Extension " + UUID + ": " + SECRET},
        {**manager, "MESSAGE": f"{unit}: Main process exited, code=dumped, status=11/SEGV"},
        {**manager, "MESSAGE": "Started org.gnome.Shell-disable-extensions.service - Disable GNOME Shell extensions after failure."},
        {**manager, "MESSAGE": "org.gnome.Shell-disable-extensions.service: Deactivated successfully."},
        {**shell, "_EXE": "/home/private-child/fake", "MESSAGE": "JS ERROR: Extension " + UUID + ": " + SECRET},
    ]
    query = Mock(return_value=_journal_output(rows))
    monkeypatch.setattr(dependency, "_query", query)
    with caplog.at_level("INFO"):
        dependency.collect_gnome_shell_diagnostics([uid])
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    markers = [row["fields"] for row in decoded if row["event"] == "extension-manager.shell-journal"]
    assert len(markers) == 20
    assert {row["candidate"] for row in markers} == {"our-extension", "other-extension", "none"}
    assert any(row["reason"] == "shell-exited" and row["exit_kind"] == "dumped" and row["exit_status"] == 11 for row in markers)
    assert [row["reason"] for row in markers] == ["extension-error"] * 17 + [
        "shell-exited", "disable-service-started", "disable-service-completed"]
    assert decoded[-1]["fields"] == {"count": 20, "outcome": "partial"}
    scan = next(row["fields"] for row in decoded if row["event"] == "extension-manager.shell-history-scan")
    assert scan == dict(matched_count=29, projected_count=28, rejected_count=1,
                        clipped_count=8, limit_reached=False)
    writer = DailyLogWriter(tmp_path / "logs")
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    with ZipFile(BytesIO(validate_bundle(writer.snapshot()))) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    for forbidden in (SECRET, UUID, unit, "private@example.test", str(uid), "/home/private-child/fake"):
        assert forbidden not in exported and forbidden not in caplog.text
    assert "disable-service-started" in exported


@pytest.mark.parametrize("instance", ["user", "classic"])
def test_shell_failure_trigger_and_disable_service_outcomes_are_closed_and_queryable(tmp_path, caplog, monkeypatch, instance):
    import re
    from oh_no_parent_control import dependency_diagnostics as dependency

    uid = 987654
    base = {"_UID": str(uid), "_TRANSPORT": "journal", "__REALTIME_TIMESTAMP": "1793400000000000",
            "_EXE": "/usr/lib/systemd/systemd", "_COMM": "systemd"}
    label = "org.gnome.Shell-disable-extensions.service - Disable GNOME Shell extensions after failure"
    unit = f"org.gnome.Shell@{instance}.service"
    messages = [
        (f"{unit}: Failed with result 'core-dump'.", "shell", "failed", "core-dump"),
        (f"{unit}: Triggering OnFailure= dependencies.", "shell", "on-failure", "none"),
        (f"{unit}: Deactivated successfully.", "shell", "deactivated", "success"),
        (f"Starting {label}...", "disable-service", "starting", "none"),
        (f"{label} was skipped because of an unmet condition check "
         f"(ConditionPathExists=/run/user/{uid}/gnome-shell-disable-extensions).",
         "disable-service", "skipped", "condition"),
        ("org.gnome.Shell-disable-extensions.service: Failed with result 'exit-code'.",
         "disable-service", "failed", "exit-code"),
        ("org.gnome.Shell-disable-extensions.service: Failed with result 'private-result'.",
         "disable-service", "failed", "other"),
    ]
    rows = [{**base, "MESSAGE": message} for message, *_expected in messages]
    rows.extend([
        {**base, "MESSAGE": "org.gnome.Shell-disable-extensions.service: Main process exited, code=exited, status=1/FAILURE"},
        {**base, "_EXE": SECRET, "MESSAGE": messages[0][0]},
        {**base, "MESSAGE": messages[0][0], "__REALTIME_TIMESTAMP": SECRET},
    ])
    query = Mock(return_value=_journal_output(rows))
    monkeypatch.setattr(dependency, "_query", query)
    with caplog.at_level("INFO"):
        dependency.collect_gnome_shell_diagnostics([uid])
    command = query.call_args.args[0]
    pattern = next(arg.removeprefix("--grep=") for arg in command if arg.startswith("--grep="))
    assert all(re.match(pattern, row["MESSAGE"]) for row in rows)
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    lifecycle = [row["fields"] for row in decoded if row["event"] == "extension-manager.shell-lifecycle"]
    assert [(row["unit"], row["action"], row["result"]) for row in lifecycle] == [row[1:] for row in messages]
    exits = [row["fields"] for row in decoded if row["event"] == "extension-manager.shell-journal"]
    assert exits[0]["reason"] == "disable-service-exited" and exits[0]["exit_status"] == 1
    scan = next(row["fields"] for row in decoded if row["event"] == "extension-manager.shell-history-scan")
    assert scan == dict(matched_count=10, projected_count=8, rejected_count=2,
                        clipped_count=0, limit_reached=False)
    writer = DailyLogWriter(tmp_path / "logs")
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    with ZipFile(BytesIO(validate_bundle(writer.snapshot()))) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert "shell-lifecycle" in exported and "diagnostic.rejected" not in exported
    for forbidden in (SECRET, unit, str(uid), "private-result", "/run/user/"):
        assert forbidden not in exported and forbidden not in caplog.text
    # Newly retained normal shutdowns must not displace the causal crash.
    caplog.clear()
    crash = {**base, "MESSAGE": f"{unit}: Main process exited, code=dumped, status=11/SEGV"}
    shutdown = {**base, "MESSAGE": f"{unit}: Deactivated successfully."}
    query.return_value = _journal_output([crash] + [shutdown] * 20)
    with caplog.at_level("INFO"):
        dependency.collect_gnome_shell_diagnostics([uid])
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    retained = [row for row in decoded if row["event"] in {
        "extension-manager.shell-journal", "extension-manager.shell-lifecycle"}]
    assert len(retained) == 20
    assert retained[0]["fields"]["reason"] == "shell-exited"
    assert retained[0]["fields"]["exit_status"] == 11
    assert decoded[-1]["fields"] == {"count": 20, "outcome": "partial"}


def test_shell_history_budget_and_unavailable_are_explicit(caplog, monkeypatch):
    from oh_no_parent_control import dependency_diagnostics as dependency

    query = Mock(side_effect=TimeoutError(SECRET))
    monkeypatch.setattr(dependency, "_query", query)
    monkeypatch.setattr(dependency.time, "monotonic", Mock(side_effect=[0, 0, 6]))
    with caplog.at_level("INFO"):
        dependency.collect_gnome_shell_diagnostics([1001, 1002])
    rows = [events.decode(record.onpc_payload)["fields"] for record in caplog.records]
    assert rows == [{"outcome": "unavailable", "count": 0}, {"outcome": "budget-exhausted", "count": 0}]
    assert query.call_count == 1
    assert SECRET not in caplog.text


def test_each_child_history_links_to_its_settings_snapshot(caplog, monkeypatch):
    from oh_no_parent_control import dependency_diagnostics as dependency
    from tests.support.broker import Preferences

    preferences, manager = Preferences(), ExtensionManager()
    preferences.save(1001, {**preferences.load(1001), "parent_control_enabled": True})
    preferences.save(1002, {**preferences.load(1002), "parent_control_enabled": False})
    monkeypatch.setattr(manager, "_account", lambda uid: (SimpleNamespace(pw_uid=uid), None))
    monkeypatch.setattr(manager, "_session_transport", lambda _account: "offline")

    def read_setting(account, args, **_kwargs):
        return SimpleNamespace(stdout=("true" if account.pw_uid == 1001 else "false")
                               if args[3] == "disable-user-extensions" else "[]")

    def journal(command, *_args, **_kwargs):
        if "_UID=1002" in command:
            return ""
        return json.dumps({"_UID": "1001", "_TRANSPORT": "journal", "_EXE": "/usr/lib/systemd/systemd",
                           "_COMM": "systemd", "__REALTIME_TIMESTAMP": "1793400000000000",
                           "MESSAGE": "org.gnome.Shell@ubuntu.service: Main process exited, code=dumped, status=11/SEGV"})

    monkeypatch.setattr(manager, "_run_command", read_setting)
    monkeypatch.setattr(dependency, "_query", journal)
    with caplog.at_level("INFO"):
        make_broker(preferences=preferences, extensions=manager).collect_extension_diagnostics()
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    snapshots = {row["fields"]["saved_control"]: row for row in decoded
                 if row["event"] == "extension-manager.diagnostic-snapshot"}
    crash = next(row for row in decoded if row["event"] == "extension-manager.shell-journal")
    assert crash["operation"] == snapshots["on"]["operation"] != snapshots["off"]["operation"]
    assert snapshots["on"]["fields"]["global_disabled"] == "true"
    assert snapshots["off"]["fields"]["global_disabled"] == "false"
    assert {row["operation"] for row in decoded if row["event"] == "extension-manager.shell-history"} == {
        snapshots["on"]["operation"], snapshots["off"]["operation"]}


class PrivateError(Exception):
    def __str__(self):
        raise AssertionError("Exception text must not be inspected")


@pytest.mark.parametrize("failure,stage,cause_type,os_error", [
    ("flatpak-exit", "flatpak-termination", "other", "none"),
    ("flatpak-timeout", "flatpak-termination", "TimeoutExpired", "none"),
    ("native-permission", "native-termination", "PermissionError", "permission-denied"),
    ("native-malformed", "native-termination", "other", "none"),
    ("catalog", "application-identity", "other", "none"),
])
def test_termination_failure_survives_broker_translation_and_customer_export(
        tmp_path, monkeypatch, caplog, failure, stage, cause_type, os_error):
    """Exercise the failed request/rollback path, without live apps or OS writes."""
    import subprocess

    proc = tmp_path / "proc"
    uid = os.getuid()
    proc.mkdir()
    process = proc / "60579"
    process.mkdir()
    # Invalid ownership input must be diagnosed without exporting its contents.
    (process / "status").write_text("Uid:\t" + SECRET + "\n")
    runtime = tmp_path / "runtime"
    (runtime / str(uid) / ".flatpak").mkdir(parents=True)
    terminator = RunningAppTerminator(proc_root=proc, runtime_root=runtime)
    identity = SimpleNamespace(pw_uid=uid, pw_gid=1101, pw_dir=SECRET)
    monkeypatch.setattr(terminator, "_identity", lambda _uid: identity)
    terminator._pidfd_send_signal = Mock()
    descriptors = []

    def pin(_pid, _flags):
        if failure == "native-permission":
            raise PermissionError(errno.EPERM, SECRET, SECRET)
        fd = os.open("/dev/null", os.O_RDONLY)
        descriptors.append(fd)
        return fd

    monkeypatch.setattr(terminator, "_pidfd_open", pin)

    def flatpak(_command, **kwargs):
        if failure == "flatpak-timeout":
            raise subprocess.TimeoutExpired([SECRET], 5, output=SECRET, stderr=SECRET)
        kwargs["stdout"].write(SECRET.encode())
        return SimpleNamespace(returncode=1)

    def catalog(_uid):
        raise PrivateError(SECRET)

    broker = make_broker(running_apps=terminator)
    targets = ("org.example.Game",) if failure.startswith("flatpak") else ("/private/game",)
    desired = (False, targets)
    caplog.set_level(logging.INFO)
    with monkeypatch.context() as scoped:
        scoped.setattr("oh_no_parent_control.app_termination.subprocess.run", flatpak)
        if failure == "catalog":
            # Preflight succeeds; the second catalogue lookup fails at commit.
            lookups = iter(((), None))

            def changing_catalog(uid):
                result = next(lookups)
                return result if result is not None else catalog(uid)

            scoped.setattr(terminator, "_application_catalog", changing_catalog)
            # The approval caller owns preflight before entering _apply.
            broker._preflight_blocked_apps(uid, targets, ())
        with events.operation() as operation:
            with pytest.raises(BackendFailure, match="account update failed"):
                broker._apply(uid, {"daily_time_limit_minutes": 60}, desired,
                              (123456, 60), "e17d2f81-4a96-47cd-a0aa-1b4b871bdd72", (),
                              admit=lambda: True)
    # The strict filter remains and no new grant is published after failure.
    assert broker._accounts.filter == desired
    assert broker._accounts.extension == (1, 2)
    terminator._pidfd_send_signal.assert_not_called()
    for fd in descriptors:
        with pytest.raises(OSError):
            os.fstat(fd)
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    failure_events = [value for value in decoded if value["event"] == "app-termination.failure"]
    assert len(failure_events) == 1
    assert failure_events[0]["fields"] == {
        "stage": stage, "cause_type": cause_type, "os_error": os_error}
    assert failure_events[0]["operation"] == operation
    faults = [value for value in decoded if value["event"] == "runtime.fault"]
    assert any(value["fields"]["source"] == "app-termination"
               and value["fields"]["line"] > 0 for value in faults)
    names = [value["event"] for value in decoded]
    assert names.index("app-termination.failure") < names.index("core.040")
    commands = [value for value in decoded if value["event"] == "app-termination.flatpak-command"]
    assert [value["fields"] for value in commands] == (
        [{"command": "ps", "exit_code": 1}] if failure == "flatpak-exit" else [])

    writer = DailyLogWriter(tmp_path / "logs")
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        assert not record.args and not record.exc_info
        handler.emit(record)
    bundle = writer.snapshot()
    validate_bundle(bundle)
    with ZipFile(BytesIO(bundle)) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert "blocked-app operation failed stage=" + stage in exported
    assert "source=app-termination" in exported
    for private in (SECRET, "60579", "/private/game", "1101", "123456"):
        assert private not in exported
        assert private not in caplog.text


@pytest.mark.parametrize("operation,stage", [("preflight", "preflight"),
                                           ("has_running", "running-query")])
def test_termination_discovery_failures_never_format_private_errors(
        monkeypatch, caplog, operation, stage):
    terminator = RunningAppTerminator()

    def fail(_uid):
        raise PrivateError(SECRET)

    monkeypatch.setattr(terminator, "_identity", fail)
    with pytest.raises(PrivateError):
        getattr(terminator, operation)(1001, (), ())
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    assert decoded[0]["fields"] == {
        "stage": stage, "cause_type": "other", "os_error": "none"}
    assert SECRET not in caplog.text


@pytest.mark.parametrize("capture", [False, True])
@pytest.mark.parametrize("code,expected", [(0, 0), (1, 1), (-9, -9), (999999, 256), (SECRET, 256)])
def test_flatpak_exit_status_projection_never_logs_arguments_or_output(
        monkeypatch, caplog, capture, code, expected):
    terminator = RunningAppTerminator()

    def run(_command, **kwargs):
        if capture:
            kwargs["stdout"].write(SECRET.encode())
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr("oh_no_parent_control.app_termination.subprocess.run", run)
    caplog.set_level(logging.INFO)
    terminator._run_flatpak(SimpleNamespace(pw_uid=1001, pw_gid=1101, pw_dir=SECRET),
                            ["ps" if capture else "kill", SECRET], capture=capture)
    value = events.decode(caplog.records[-1].onpc_payload)
    assert value["fields"] == {"command": "ps" if capture else "kill", "exit_code": expected}
    assert SECRET not in caplog.text


def test_visible_exception_chain_survives_customer_export_without_private_data(tmp_path, caplog):
    import subprocess

    try:
        try:
            raise subprocess.CalledProcessError(-9, [SECRET], output=SECRET, stderr=SECRET)
        except subprocess.CalledProcessError as cause:
            raise BackendFailure(SECRET) from cause
    except BackendFailure as error:
        with events.operation() as operation:
            events.record_exception(error)
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    causes = [value for value in decoded if value["event"] == "runtime.failure-cause"]
    assert [(value["fields"]["depth"], value["fields"]["link"],
             value["fields"]["error_type"], value["fields"]["exit_code"])
            for value in causes] == [(0, "self", "BackendFailure", 256),
                                    (1, "cause", "CalledProcessError", -9)]
    assert all(value["operation"] == operation for value in decoded)
    assert decoded[-2]["fields"] == {"count": 2, "end": "complete"}
    assert decoded[-1]["event"] == "runtime.fault"
    writer = DailyLogWriter(tmp_path / "logs")
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    with ZipFile(BytesIO(validate_bundle(writer.snapshot()))) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert "link=cause" in exported and "exit_code=-9" in exported
    assert SECRET not in exported and SECRET not in caplog.text


@pytest.mark.parametrize("remaining", [False, True])
def test_flatpak_post_kill_verification_records_remaining_count_without_instance_identity(
        tmp_path, monkeypatch, caplog, remaining):
    runtime = tmp_path / "runtime"
    (runtime / "1001" / ".flatpak").mkdir(parents=True)
    terminator = RunningAppTerminator(runtime_root=runtime)
    identity = SimpleNamespace(pw_uid=1001, pw_gid=1101, pw_dir=SECRET)
    monkeypatch.setattr(terminator, "preflight", lambda *_args: None)
    monkeypatch.setattr(terminator, "_identity", lambda _uid: identity)
    instance = (("60579", "app/org.example.Game/x86_64/stable"),)
    observations = iter((instance, instance if remaining else ()))
    monkeypatch.setattr(terminator, "_flatpak_instances", lambda _identity: next(observations))
    kill = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(terminator, "_run_flatpak", kill)
    caplog.set_level(logging.INFO)
    if remaining:
        with pytest.raises(AppTerminationError, match="still running"):
            terminator.terminate(1001, ("org.example.Game",), ())
    else:
        assert terminator.terminate(1001, ("org.example.Game",), ()) == 1
    kill.assert_called_once_with(identity, ["kill", "60579"], capture=False)
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    assert [value["fields"]["stage"] for value in decoded
            if value["event"] == "app-termination.flatpak-stage"] == [
                "discover", "terminate", "verify"]
    assert next(value["fields"] for value in decoded
                if value["event"] == "app-termination.flatpak-verification") == {
                    "selected_count": 1, "remaining_count": int(remaining)}
    assert "60579" not in caplog.text and SECRET not in caplog.text


@pytest.mark.parametrize("shape,count,end", [("cycle", 2, "cycle"),
                                            ("long", 9, "limit"),
                                            ("hidden", 1, "complete"),
                                            ("context", 2, "complete")])
def test_exception_chain_bounds_and_visible_context_never_format_errors(caplog, shape, count, end):
    error = PrivateError(SECRET)
    if shape in {"cycle", "long"}:
        following = PrivateError(SECRET)
        error.__cause__ = following
        if shape == "cycle":
            following.__cause__ = error
        else:
            for _ in range(12):
                following.__cause__ = PrivateError(SECRET)
                following = following.__cause__
    else:
        error.__context__ = PrivateError(SECRET)
        error.__suppress_context__ = shape == "hidden"
    events.record_exception(error)
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    causes = [value for value in decoded if value["event"] == "runtime.failure-cause"]
    assert len(causes) == count
    assert [value["fields"]["depth"] for value in causes] == list(range(count))
    if shape == "context":
        assert causes[-1]["fields"]["link"] == "context"
    assert decoded[-2]["fields"] == {"count": count, "end": end}
    assert SECRET not in caplog.text


@pytest.mark.parametrize("errno_value,category", [(errno.EROFS, "read-only"),
                                               (errno.ENOSPC, "resource-limit"),
                                               (errno.EAFNOSUPPORT, "address-family-unavailable"),
                                               (999999, "other")])
def test_os_failure_categories_discard_messages_and_paths(caplog, errno_value, category):
    events.record_exception(OSError(errno_value, SECRET, SECRET))
    value = events.decode(caplog.records[0].onpc_payload)
    assert value["fields"]["os_error"] == category
    assert SECRET not in caplog.text


def test_failed_provenance_collection_cannot_prevent_rollback(monkeypatch, caplog):
    broker = make_broker()
    primary = PermissionError(errno.EPERM, SECRET, SECRET)
    broker._running_apps.error = primary

    def fail_provenance(_error):
        raise PrivateError(SECRET)

    monkeypatch.setattr(events, "_record_exception", fail_provenance)
    desired = (False, ("org.example.Game",))
    with pytest.raises(BackendFailure) as caught:
        broker._apply(1001, {"daily_time_limit_minutes": 60}, desired,
                      (123456, 60), "e17d2f81-4a96-47cd-a0aa-1b4b871bdd72", (),
                      admit=lambda: True)
    assert caught.value.__cause__ is primary
    assert broker._accounts.extension == (1, 2)
    assert broker._accounts.filter == desired
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    assert any(value["event"] == "runtime.failure-unavailable" for value in decoded)
    assert SECRET not in caplog.text


@pytest.mark.parametrize("broken", ["metadata", "sink"])
def test_termination_diagnostics_cannot_replace_the_original_exception(monkeypatch, caplog, broken):
    class UnreadableCause(PrivateError):
        def __getattribute__(self, name):
            if name == "__cause__":
                raise PrivateError(SECRET)
            return super().__getattribute__(name)

    primary = UnreadableCause(SECRET) if broken == "metadata" else PrivateError(SECRET)
    terminator = RunningAppTerminator()

    def fail_identity(_uid):
        raise primary

    def fail_sink(*_args, **_kwargs):
        raise PrivateError(SECRET)

    monkeypatch.setattr(terminator, "_identity", fail_identity)
    if broken == "sink":
        monkeypatch.setattr(events.EventLogger, "_emit", fail_sink)
    with pytest.raises(type(primary)) as caught:
        terminator.preflight(1001, (), ())
    assert caught.value is primary
    if broken == "metadata":
        assert events.decode(caplog.records[-1].onpc_payload)["event"] == "runtime.failure-unavailable"
    assert SECRET not in caplog.text


def test_primary_failure_is_retained_before_rollback_replaces_it(monkeypatch, caplog):
    broker = make_broker()
    broker._running_apps.error = PermissionError(errno.EPERM, SECRET, SECRET)

    def fail_rollback(_uid, _value):
        raise OSError(errno.EROFS, SECRET, SECRET)

    monkeypatch.setattr(broker._accounts, "set_extension", fail_rollback)
    with pytest.raises(RollbackFailure) as caught:
        broker._apply(1001, {"daily_time_limit_minutes": 60},
                      (False, ("org.example.Game",)), (123456, 60),
                      "e17d2f81-4a96-47cd-a0aa-1b4b871bdd72", (), admit=lambda: True)
    events.record_exception(caught.value)
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    rollback = next(index for index, value in enumerate(decoded)
                    if value["event"] == "core.040")
    assert any(value["event"] == "runtime.failure-cause"
               and value["fields"]["os_error"] == "permission-denied"
               for value in decoded[:rollback])
    assert any(value["event"] == "runtime.failure-cause"
               and value["fields"]["os_error"] == "read-only"
               for value in decoded[rollback:])
    # The caller still receives the unchanged rollback failure, whose explicit
    # cause replaces the primary failure. The pre-rollback record preserves it.
    assert broker._accounts.extension == (1, 2)
    assert SECRET not in caplog.text


@pytest.mark.parametrize("worker,method,arguments", [
    ("_request_worker", "request_access", (991, SECRET, 1001, 1003, 60, False)),
    ("_request_own_worker", "request_own_access", (1001, SECRET, 1003, 60, False)),
    ("_transaction_worker", "prepare_own_session", ("PrepareOwnSession", 1001)),
    ("_transaction_worker", "set_preferences", ("SetPreferences", 1003, 1001, {})),
])
@pytest.mark.parametrize("failure", ["backend", "unexpected", "denied"])
def test_async_failure_provenance_precedes_reply_without_logging_normal_denial(
        monkeypatch, caplog, worker, method, arguments, failure):
    service = Service.__new__(Service)
    replies = []

    def fail(*_args):
        if failure == "denied":
            raise AccessDenied("administrator access is required")
        try:
            raise PermissionError(errno.EACCES, SECRET, SECRET)
        except PermissionError as cause:
            if failure == "backend":
                raise BackendFailure("backend unavailable") from cause
            raise PrivateError(SECRET) from cause

    service.broker = SimpleNamespace(**{method: fail})

    def queue_reply(callback, *args):
        replies.append((args, tuple(caplog.records)))

    monkeypatch.setattr(GLib, "idle_add", queue_reply)
    with events.operation() as dispatch:
        getattr(service, worker)(Mock(), *arguments)
    assert len(replies) == 1
    assert replies[0][0][1] == BUS_NAME + ".Error." + (
        "AccessDenied" if failure == "denied" else "BackendFailure" if failure == "backend" else "Failed")
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    causes = [value for value in decoded if value["event"] == "runtime.failure-cause"]
    if failure == "denied":
        assert causes == []
    else:
        assert causes[-1]["fields"]["os_error"] == "permission-denied"
        assert any(events.decode(record.onpc_payload)["event"] == "runtime.failure-cause"
                   for record in replies[0][1])
        assert all(value["operation"] == dispatch > 0 for value in decoded)
    assert SECRET not in caplog.text


def test_pending_reboot_cause_survives_customer_export_without_machine_identity(tmp_path, caplog):
    writer = DailyLogWriter(tmp_path)
    handler = BrokerFileHandler(writer)
    with caplog.at_level('WARNING'):
        events.get_logger('service').warning('service.diagnostics-only')
    for record in caplog.records:
        handler.emit(record)
    data = writer.snapshot()
    validate_bundle(data)
    with ZipFile(BytesIO(data)) as archive:
        report = ''.join(archive.read(name).decode() for name in archive.namelist())
    assert 'product installation or upgrade requires reboot' in report
    assert 'only diagnostics and kiosk presentation reads are available' in report
    assert 'diagnostic.rejected' not in report
    with pytest.raises(ValueError):
        events.event('service.diagnostics-only', {'private': SECRET})


@pytest.mark.parametrize("marker,reason", [
    ("failed to commit changes to dconf: org.freedesktop.DBus.Error.ServiceUnknown", "dconf-service-missing"),
    ("failed to commit changes to dconf: org.freedesktop.DBus.Error.Spawn.ExecFailed", "dconf-service-start-failed"),
    ("failed to commit changes to dconf: Permission denied", "dconf-access-denied"),
    ("failed to commit changes to dconf: Read-only file system", "dconf-read-only"),
    ("failed to commit changes to dconf:", "dconf-commit-failed"),
    ("Using the 'memory' GSettings backend", "settings-memory-backend"),
    ("The key is not writable", "settings-not-writable"),
    ("No such schema", "settings-schema-missing"),
    ("dconf will not work properly", "dconf-runtime-unavailable"),
    ("dbus-daemon[987654]: Failed to start message bus: Cannot acquire AVC netlink fd: "
     "Address family not supported by protocol\n"
     "dbus-run-session: dbus-daemon exited with code 1\n"
     "failed to commit changes to dconf: Could not connect: No such file or directory", "dconf-commit-failed"),
    ("dbus-run-session: dbus-daemon exited with code 1", "other"),
    ("", "other"),
])
def test_gnome_warning_projection_never_exports_stderr(tmp_path, caplog, marker, reason):
    raw = marker + " " + SECRET
    assert _stderr_reason(raw) == reason
    assert _stderr_reason(None) is None
    assert _stderr_reason(" \n") is None
    writer = DailyLogWriter(tmp_path)
    handler = BrokerFileHandler(writer)
    with caplog.at_level("INFO"):
        ExtensionManager._log_stderr(raw, "set", "offline", {
            "tool": "gsettings", "key": "enabled-extensions"})
    for record in caplog.records:
        assert SECRET not in record.getMessage()
        assert SECRET not in events.record_payload(record)
        handler.emit(record)
    bundle = writer.snapshot()
    validate_bundle(bundle)
    with ZipFile(BytesIO(bundle)) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert SECRET not in exported
    assert "reason=" + reason in exported
    assert "987654" not in exported
    if "dbus-run-session: dbus-daemon exited with code" in marker:
        cause = ("selinux-netlink-family-unavailable" if "Cannot acquire AVC netlink fd" in marker
                 else "startup-failed")
        assert "session bus startup failed" in exported
        assert "reason=" + cause in exported
    else:
        assert "session bus startup failed" not in exported


def test_unknown_values_never_enter_a_logrecord(caplog):
    caplog.set_level(logging.INFO)
    logger = events.get_logger("parent")
    logger.info(SECRET)
    logger.info("parent.022", private=SECRET)
    logger.warning("parent.004", error_type=SECRET)
    for record in caplog.records:
        assert SECRET not in record.getMessage()
        assert not record.args
        assert not record.exc_info
        assert SECRET not in events.record_payload(record)
    assert events.error_code(PrivateError()) == "other"
    report = ErrorReport.capture("Parent App", PrivateError(), SECRET, SECRET)
    assert SECRET not in repr(report)
    assert "other" in report.message


@pytest.mark.parametrize("stage", ["find-user", "get-all"])
@pytest.mark.parametrize("greeter", [False, True])
def test_account_identity_mismatch_is_diagnosable_without_private_data(
        tmp_path, monkeypatch, caplog, stage, greeter):
    """A bad ordinary NSS candidate must still abort both public list methods."""
    accounts = AccountsService(object())
    candidate_uid = 60577
    monkeypatch.setattr("oh_no_parent_control.adapters.pwd.getpwall", lambda: [
        SimpleNamespace(pw_uid=candidate_uid, pw_shell="/bin/bash",
                        pw_name="gdm-greeter" if greeter else SECRET,
                        pw_dir=SECRET, pw_gecos=SECRET)])

    def call(_connection, _name, _path, _interface, method, *_args, **_kwargs):
        if method == "FindUserById":
            # Return the wrong object in the first variant, or contradictory
            # UID metadata in the second. Neither identity may enter logs.
            return GLib.Variant("(o)", (
                "/org/freedesktop/Accounts/User42" if stage == "find-user"
                else "/org/freedesktop/Accounts/User60577",))
        assert method == "GetAll"
        return GLib.Variant("(a{sv})", ({
            "Uid": GLib.Variant("t", 61234),
            "UserName": GLib.Variant("s", "gdm-greeter" if greeter else SECRET),
            "AccountType": GLib.Variant("i", 0),
            "SystemAccount": GLib.Variant("b", False),
            "LocalAccount": GLib.Variant("b", True),
            "RealName": GLib.Variant("s", SECRET),
            "IconFile": GLib.Variant("s", SECRET),
        },))

    monkeypatch.setattr("oh_no_parent_control.adapters._call", call)
    service = Service.__new__(Service)
    service.credentials = SimpleNamespace(uid=lambda _sender: 0)
    service.broker = SimpleNamespace(
        list_managed_users=lambda _uid: accounts.list_users(),
        list_approvers=lambda _uid: accounts.list_users())
    caplog.set_level(logging.INFO)
    for method in ("ListManagedUsers", "ListApprovers"):
        invocation = Mock()
        service._method_call(None, SECRET, None, None, method, None, invocation)
        invocation.return_value.assert_not_called()
        invocation.return_dbus_error.assert_called_once_with(
            BUS_NAME + ".Error.Failed", "service failure")

    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    mismatches = [e for e in decoded if e["event"] == "adapters.account-object-mismatch"]
    assert [e["fields"] for e in mismatches] == [{"stage": stage}] * 2
    contexts = [e for e in decoded if e["event"] == "adapters.account-object-context"]
    if stage == "find-user":
        assert [e["fields"] for e in contexts] == [{
            "object_shape": "uid-path", "requested_uid_match": "mismatch",
            "object_uid_match": "mismatch",
            "account_role": "display-manager-greeter" if greeter else "other"}] * 2
    else:
        assert contexts == []
    failures = [e for e in decoded if e["event"] == "adapters.account-enumeration-failed"]
    assert [e["fields"] for e in failures] == [{
        "stage": "account-lookup", "error_type": "RuntimeError",
        "candidate": "display-manager-greeter" if greeter else "other"}] * 2
    faults = [e for e in decoded if e["event"] == "runtime.fault"]
    assert all(e["fields"]["source"] == "adapters" and e["fields"]["line"] > 0
               for e in faults)
    assert len(faults) == 2
    # Each failure shares its dispatch operation, without a person/session key.
    for method in ("ListManagedUsers", "ListApprovers"):
        dispatch = next(e for e in decoded if e["event"] == "service.006"
                        and e["fields"]["method"] == method)
        grouped = [e["event"] for e in decoded if e["operation"] == dispatch["operation"]]
        assert "adapters.account-object-mismatch" in grouped
        assert "adapters.account-enumeration-failed" in grouped
        assert "runtime.fault" in grouped

    writer = DailyLogWriter(tmp_path)
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    bundle = writer.snapshot()
    validate_bundle(bundle)
    with ZipFile(BytesIO(bundle)) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert "object-path-uid-mismatch" in exported
    assert "stage=" + stage in exported
    expected_candidate = "display-manager-greeter" if greeter else "other"
    assert "candidate=" + expected_candidate in exported
    for private in (SECRET, "60577", "61234", "User42", "gdm-greeter"):
        assert private not in exported
        assert private not in caplog.text


@pytest.mark.parametrize("stage", ["nss", "account-lookup"])
def test_account_enumeration_never_formats_errors(monkeypatch, caplog, stage):
    accounts = AccountsService(object())

    def fail(*_args):
        raise PrivateError(SECRET)

    monkeypatch.setattr("oh_no_parent_control.adapters.pwd.getpwall", fail if stage == "nss"
                        else lambda: [SimpleNamespace(pw_uid=1001, pw_shell="/bin/bash",
                                                      pw_name=SECRET)])
    monkeypatch.setattr(accounts, "get_user", fail)
    with pytest.raises(PrivateError):
        accounts.list_users()
    value = events.decode(caplog.records[-1].onpc_payload)
    assert value["fields"] == {"stage": stage, "candidate": "other", "error_type": "other"}
    assert SECRET not in caplog.text


def test_deleted_account_remains_skipped_with_safe_evidence(monkeypatch, caplog):
    accounts = AccountsService(object())
    monkeypatch.setattr("oh_no_parent_control.adapters.pwd.getpwall", lambda: [
        SimpleNamespace(pw_uid=1001, pw_shell="/bin/bash", pw_name=SECRET)])

    def deleted(_uid):
        raise GLib.Error(SECRET)

    monkeypatch.setattr(accounts, "get_user", deleted)
    assert accounts.list_users() == ()
    value = events.decode(caplog.records[-1].onpc_payload)
    assert value["event"] == "adapters.account-enumeration-skipped"
    assert value["fields"] == {"candidate": "other", "error_type": "Error"}
    assert SECRET not in caplog.text


def test_greeter_exclusion_exports_role_only(tmp_path, monkeypatch, caplog):
    accounts = AccountsService(object())
    monkeypatch.setattr("oh_no_parent_control.adapters.pwd.getpwall", lambda: [
        SimpleNamespace(pw_uid=60578, pw_shell="/bin/bash", pw_name=SECRET,
                        pw_dir=SECRET, pw_gecos=SECRET)])
    lookup = Mock(side_effect=AssertionError("Greeter lookup must not be reached"))
    monkeypatch.setattr(accounts, "get_user", lookup)
    caplog.set_level(logging.INFO)
    assert accounts.list_users() == ()
    lookup.assert_not_called()
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    assert [(value["event"], value["fields"]) for value in decoded] == [
        ("adapters.greeter-candidates-excluded", {})]
    writer = DailyLogWriter(tmp_path)
    handler = BrokerFileHandler(writer)
    for record in caplog.records:
        handler.emit(record)
    bundle = writer.snapshot()
    validate_bundle(bundle)
    with ZipFile(BytesIO(bundle)) as archive:
        exported = "".join(archive.read(name).decode() for name in archive.namelist())
    assert "reserved greeter UID range" in exported
    for private in (SECRET, "60578", "gdm-greeter"):
        assert private not in exported
        assert private not in caplog.text


@pytest.mark.parametrize("reply", [None, {}, {"Uid": "private"}, {"Uid": -1}])
def test_rejected_account_context_is_bounded_and_unknown_on_read_failure(
        monkeypatch, caplog, reply):
    accounts = AccountsService(object())
    calls = []

    def call(*_args, **kwargs):
        calls.append(kwargs)
        if reply is None:
            raise PrivateError(SECRET)
        return SimpleNamespace(unpack=lambda: (reply,))

    monkeypatch.setattr("oh_no_parent_control.adapters._call", call)
    accounts._log_account_object_context(1001, "/org/freedesktop/Accounts/private")
    assert calls == [{"timeout": 1000}]
    value = events.decode(caplog.records[-1].onpc_payload)
    assert value["fields"] == {
        "object_shape": "other", "requested_uid_match": "unknown",
        "object_uid_match": "unknown", "account_role": "unknown"}
    assert SECRET not in caplog.text


@pytest.mark.parametrize("event_id,definition", list(events.CATALOG.items()))
def test_every_catalog_field_rejects_arbitrary_text(event_id, definition):
    def example(spec):
        if spec["type"] == "enum":
            return spec["values"][0]
        return {"bool": False, "int": spec.get("min", 0), "number": spec.get("min", 0),
                "version": "1.2", "request": "e17d2f81-4a96-47cd-a0aa-1b4b871bdd72",
                "commit": "0123456789abcdef0123456789abcdef01234567",
                "local-timestamp": "2026-09-11T16:16:21.123-07:00"}[spec["type"]]
    values = {key: example(spec) for key, spec in definition["fields"].items()}
    events.decode(events.encode(events.event(event_id, values)))
    assert events.describe(events.event(event_id, values)).isascii()
    with pytest.raises(ValueError):
        events.event(event_id, {**values, "private": SECRET})
    for key in values:
        with pytest.raises(ValueError):
            events.event(event_id, {**values, key: SECRET})


def test_foreign_logging_tracebacks_and_formatters_are_never_used(tmp_path):
    writer = DailyLogWriter(tmp_path)
    handler = BrokerFileHandler(writer)
    record = logging.LogRecord(SECRET, logging.ERROR, SECRET, 1, SECRET, (SECRET,),
                               (PrivateError, PrivateError(), None))
    handler.emit(record)
    bundle = writer.snapshot()
    validate_bundle(bundle)
    with ZipFile(BytesIO(bundle)) as archive:
        assert SECRET not in "".join(archive.read(name).decode() for name in archive.namelist())
        assert "Unclassified runtime log suppressed" in "".join(
            archive.read(name).decode() for name in archive.namelist() if name.endswith(".log"))


def test_bundle_rejects_extra_fields_text_and_raw_logs():
    valid = build_bundle([])
    with ZipFile(BytesIO(valid)) as archive:
        payload = {name: archive.read(name) for name in archive.namelist()}
    for name in ("report.txt", "manifest.json", "events.jsonl", "private.log"):
        changed = {**payload, name: SECRET.encode()}
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            for member, data in changed.items():
                archive.writestr(member, data)
        with pytest.raises(ValueError):
            validate_bundle(output.getvalue())


@pytest.mark.parametrize("health", (["timer"], [], "timer", 1))
def test_manifest_rejects_non_mapping_health(health):
    with pytest.raises(ValueError):
        build_bundle([], health=health)


@pytest.mark.parametrize("value", (10**1000, float("inf"), float("nan"), True))
def test_numeric_validation_cannot_raise_unbounded_conversion_errors(value):
    with pytest.raises(ValueError):
        events._field({"type": "number", "min": 0, "max": 100}, value)


def test_zip_metadata_and_trailing_bytes_are_never_forwarded():
    clean = build_bundle([])
    with ZipFile(BytesIO(clean)) as archive:
        payload = {name: archive.read(name) for name in archive.namelist()}
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.comment = SECRET.encode()
        for name, data in payload.items():
            entry = ZipInfo(name, date_time=(2026, 9, 11, 20, 0, 44))
            entry.comment = SECRET.encode()
            entry.extra = b"\x99\x99" + len(SECRET).to_bytes(2, "little") + SECRET.encode()
            archive.writestr(entry, data)
    annotated = output.getvalue() + SECRET.encode()
    assert validate_bundle(annotated) == clean


def test_fault_locations_do_not_use_traceback_paths_or_unknown_modules(caplog):
    try:
        raise PrivateError(SECRET)
    except PrivateError as error:
        events.record_exception(error)
    record = events.decode(caplog.records[-1].onpc_payload)
    assert record["fields"] == {"error_type": "other", "source": "other", "line": 0}
    assert SECRET not in caplog.text


@pytest.mark.parametrize("remote,category", [
    ("org.freedesktop.login1.NoSuchSession", "no-session"),
    ("org.freedesktop.DBus.Error.UnknownObject", "unknown-object"),
    ("org.freedesktop.DBus.Error.UnknownInterface", "unknown-interface"),
    ("org.freedesktop.DBus.Error.UnknownMethod", "unknown-method"),
    ("org.freedesktop.DBus.Error.NoReply", "no-reply"),
    ("org.freedesktop.DBus.Error.ServiceUnknown", "service-unknown"),
    ("org.freedesktop.MalcontentTimer1.Child.Error.Busy", "busy"),
    ("org.freedesktop.MalcontentTimer1.Parent.Error.Busy", "busy"),
    ("org.freedesktop.MalcontentTimer1.Error.Busy", "other"),
    ("org.freedesktop.MalcontentTimer1.Child.Error.IdentifyingUser", "other"),
    ("org.freedesktop.MalcontentTimer1.Parent.Error.IdentifyingUser", "other"),
    ("com.puffyslippers.OhNoParentControl1.Error.RebootRequired", "reboot-required"),
    ("com.puffyslippers.OhNoParentControl1.Error.BackendFailure", "backend-failure"),
    ("com.puffyslippers.OhNoParentControl1.Error.AccessDenied", "access-denied"),
    ("private.remote.Error", "other"),
])
def test_gio_failure_categories_preserve_cause_depth_without_remote_text(caplog, remote, category):
    from gi.repository import Gio

    cause = Gio.DBusError.new_for_dbus_error(remote, SECRET)
    wrapped = RuntimeError(SECRET)
    wrapped.__cause__ = cause
    events.record_exception(wrapped)
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    details = [value["fields"] for value in decoded if value["event"] == "runtime.failure-gio"]
    assert details == ([] if category == "other" else [{"depth": 1, "category": category}])
    assert decoded[-1]["event"] == "runtime.fault"
    assert SECRET not in caplog.text
    assert remote not in caplog.text


@pytest.mark.parametrize("name,category", [
    ("TIMED_OUT", "timeout"), ("CANCELLED", "cancelled"),
    ("PERMISSION_DENIED", "access-denied"), ("NOT_FOUND", "not-found"),
    ("NO_SPACE", "resource-limit"), ("READ_ONLY", "read-only"),
])
def test_gio_io_failure_categories_do_not_read_message_or_path(caplog, name, category):
    from gi.repository import Gio, GLib

    error = GLib.Error.new_literal(Gio.io_error_quark(), SECRET, getattr(Gio.IOErrorEnum, name))
    events.record_exception(error)
    decoded = [events.decode(record.onpc_payload) for record in caplog.records]
    assert any(value["event"] == "runtime.failure-gio" and value["fields"] == {
        "depth": 0, "category": category} for value in decoded)
    assert SECRET not in caplog.text


def test_noop_write_cannot_explain_a_later_external_change(caplog):
    caplog.set_level(logging.INFO)
    tracker = GrantDiagnostics()
    now = datetime.fromisoformat("2026-09-11T16:16:21-07:00")
    grant = (int(now.timestamp()), 300)
    tracker.observe(1, grant, now, 0)
    tracker.wrote(1, grant)
    tracker.observe(1, grant, now, 0)
    tracker.observe(1, (0, 0), now, 0)
    tracker.observe(1, grant, now, 0)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"]["source"] == "external"


def test_clock_divergence_reports_direction_without_wall_time(caplog):
    caplog.set_level(logging.INFO)
    tracker = GrantDiagnostics()
    now = datetime.fromisoformat("2026-09-11T16:16:21-07:00")
    tracker.observe(1, (0, 0), now, 10)
    tracker.observe(1, (0, 0), now + timedelta(seconds=301), 11)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"] == {
        "direction": "forward", "seconds": 300}
    assert str(int(now.timestamp())) not in caplog.text


def test_grant_check_excludes_suspend_from_clock_divergence(monkeypatch, caplog):
    from oh_no_parent_control import core
    broker = make_broker()
    now = broker._now()
    broker._now = Mock(side_effect=[now, now + timedelta(hours=1), now + timedelta(hours=2)])
    boot = Mock(side_effect=[10, 3610, 3611])
    monkeypatch.setattr(core.time, "clock_gettime", boot)
    for _ in range(3):
        broker._observe_grant(1001, 0, 0)
    assert boot.call_args.args == (core.time.CLOCK_BOOTTIME,)
    assert caplog.text.count("clocks diverged") == 1 and "seconds=3599" in caplog.text


def test_background_observation_does_not_lock_approvals_or_publish_stale_reads(monkeypatch, caplog):
    broker = make_broker()
    reads = []

    def read_grant(uid):
        reads.append(uid)
        # A real transaction can start and finish while diagnostics wait for
        # AccountsService. Its revision makes the old reply unusable.
        assert broker._acquire_request_lock()
        broker._request_lock.release()
        return (0, 0)

    monkeypatch.setattr(broker._accounts, "get_extension", read_grant)
    with caplog.at_level("INFO"):
        broker.observe_grants()
    assert reads
    assert not any('"grant.observed-timed"' in record.onpc_payload for record in caplog.records)


def test_background_observation_skips_an_active_transaction(monkeypatch):
    broker = make_broker()
    reads = []
    monkeypatch.setattr(broker._accounts, "list_users", lambda: reads.append(True) or [])
    assert broker._acquire_request_lock()
    try:
        broker.observe_grants()
    finally:
        broker._request_lock.release()
    assert not reads


def test_external_grant_and_verified_write_have_distinct_evidence(caplog):
    caplog.set_level(logging.INFO)
    tracker = GrantDiagnostics()
    now = datetime.fromisoformat("2026-09-11T16:16:21-07:00")
    uid = 1098765
    tracker.observe(uid, (0, 0), now, 0)
    later = now + timedelta(seconds=8)
    until_midnight = 27811
    grant = (int(later.timestamp()), until_midnight)
    tracker.observe(uid, grant, later, 8)
    extension = (grant[0], grant[1] + 6)
    tracker.wrote(uid, extension)
    tracker.observe(uid, extension, later, 8)
    observed = [events.decode(record.onpc_payload) for record in caplog.records
                if record.onpc_payload and '"grant.observed-timed"' in record.onpc_payload]
    assert [record["fields"]["source"] for record in observed] == [
        "unknown", "external", "our-app"]
    assert observed[1]["fields"]["ends_at_midnight"] is True
    assert observed[2]["fields"]["remaining"] == 27817
    assert str(uid) not in caplog.text
    assert str(grant[0]) not in caplog.text
    assert observed[1]["fields"]["observed_at"] == later.astimezone().isoformat(timespec="milliseconds")


@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("microsecond", [0, 349000, 999999])
def test_external_midnight_expiry_uses_absolute_seconds(caplog, offset, microsecond):
    caplog.set_level(logging.INFO)
    tracker = GrantDiagnostics()
    now = datetime.fromisoformat("2026-09-12T12:48:10-07:00").replace(microsecond=microsecond)
    tracker.observe(1, (0, 0), now, 0)
    grant = (int(now.timestamp()), 40310 + offset)
    tracker.observe(1, grant, now, 0)
    tracker.observe(1, grant, now + timedelta(seconds=2), 2)
    records = [events.decode(record.onpc_payload) for record in caplog.records]
    assert records[-1]["fields"]["ends_at_midnight"] is (offset == 0)
    summaries = [record for record in records if record["event"] == "grant.external-rest-of-day"]
    assert len(summaries) == int(offset == 0)
    if summaries:
        assert summaries[0]["fields"]["remaining"] == 40310
        assert "click and authentication not observed" in events.describe(summaries[0])


@pytest.mark.parametrize("source", ["initial", "our-app", "uncertain"])
def test_midnight_grant_does_not_invent_external_approval(caplog, source):
    caplog.set_level(logging.INFO)
    tracker = GrantDiagnostics()
    now = datetime.fromisoformat("2026-09-12T12:48:10.349-07:00")
    grant = (int(now.timestamp()), 40310)
    if source != "initial":
        tracker.observe(1, (0, 0), now, 0)
    if source == "our-app":
        tracker.wrote(1, grant)
    elif source == "uncertain":
        tracker.write_started(1)
    tracker.observe(1, grant, now, 0)
    assert not any('"grant.external-rest-of-day"' in record.onpc_payload for record in caplog.records)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"]["ends_at_midnight"] is True


@pytest.mark.parametrize("day,hours", [("2026-03-08", 23), ("2026-11-01", 25)])
def test_midnight_observation_across_daylight_saving_transition(caplog, day, hours):
    caplog.set_level(logging.INFO)
    tracker = GrantDiagnostics()
    now = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("America/Los_Angeles"), microsecond=349000)
    tracker.observe(1, (0, 0), now, 0)
    grant = (int(now.timestamp()), hours * 3600)
    tracker.observe(1, grant, now, 0)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"]["ends_at_midnight"] is True
    tracker.observe(1, (0, 0), now + timedelta(days=1), hours * 3600)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"]["ends_at_midnight"] is False


def test_ambiguous_write_never_becomes_external_and_verified_write_recovers(caplog):
    caplog.set_level(logging.INFO)
    tracker = GrantDiagnostics()
    now = datetime.fromisoformat("2026-09-11T16:16:21-07:00")
    tracker.observe(1, (0, 0), now, 0)
    tracker.write_started(1)
    # The call timed out, but the service can still apply its write later.
    tracker.observe(1, (1, 300), now, 0)
    tracker.observe(1, (2, 300), now, 0)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"]["source"] == "unknown"
    tracker.wrote(1, (2, 300))
    tracker.observe(1, (2, 300), now, 0)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"]["source"] == "our-app"


def test_evicted_or_restarted_baseline_is_unknown(caplog):
    caplog.set_level(logging.INFO)
    tracker = GrantDiagnostics()
    now = datetime.fromisoformat("2026-09-11T16:16:21-07:00")
    for uid in range(129):
        tracker.observe(uid, (0, 0), now, 0)
    tracker.observe(0, (1, 300), now, 0)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"]["source"] == "unknown"
    assert len(tracker._observed) == 128


def test_broker_write_logs_our_app_only_after_readback(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    broker = make_broker()
    broker._write_extension(1001, (1, 300))
    fields = events.decode(caplog.records[-1].onpc_payload)["fields"]
    assert fields["source"] == "our-app"
    monkeypatch.setattr(broker._accounts, "get_extension", lambda uid: (2, 300))
    with pytest.raises(Exception, match="extension verification failed"):
        broker._write_extension(1001, (3, 300))
    broker._observe_grant(1001, 2, 300)
    assert events.decode(caplog.records[-1].onpc_payload)["fields"]["source"] == "unknown"


@pytest.mark.parametrize("value", [
    "2026-09-11T16:16:21.123", "2026-09-11T16:16:21.123Z",
    "2026-02-30T16:16:21.123-07:00", SECRET,
])
def test_local_timestamp_rejects_missing_offset_and_invalid_text(value):
    with pytest.raises(ValueError):
        events._field({"type": "local-timestamp"}, value)


def test_product_log_calls_use_catalog_events():
    root = Path(__file__).resolve().parents[2]
    files = []
    for directory in ("broker/oh_no_parent_control", "parent/oh_no_parent_control_parent",
                      "kiosk/oh_no_parent_control_kiosk", "common/oh_no_parent_control_ui"):
        files.extend((root / directory).glob("*.py"))
    checked = 0
    for path in files:
        if path.name == "diagnostic_events.py":
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if (node.func.attr == "getLogger" and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "logging"):
                # Root handlers are configured at process entry; named logger
                # creation belongs exclusively to the validating event API.
                assert not node.args and not node.keywords, path
            if node.func.attr not in {"debug", "info", "warning", "error", "critical", "exception"}:
                continue
            direct = (isinstance(node.func.value, ast.Call)
                      and isinstance(node.func.value.func, ast.Name)
                      and node.func.value.func.id == "get_logger")
            named = isinstance(node.func.value, ast.Name) and node.func.value.id in {"LOG", "logging"}
            if not direct and not named:
                continue
            assert direct or node.func.value.id == "LOG", path
            assert node.func.attr != "exception", path
            assert isinstance(node.args[0], ast.Constant), path
            definition = events.CATALOG[node.args[0].value]
            assert len(node.args) == 1, path
            assert {item.arg for item in node.keywords} == set(definition["fields"]), path
            checked += 1
    assert checked > 250
