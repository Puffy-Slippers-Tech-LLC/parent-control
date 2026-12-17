"""Runtime startup ordering on the established, independently owned private bus."""

from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timezone
import json
from io import BytesIO
import logging
import threading
import time
from types import SimpleNamespace
from unittest import mock
from zipfile import ZipFile

import pytest
from gi.repository import Gio, GLib

from oh_no_parent_control.logs import DailyLogWriter
from oh_no_parent_control.logs import BrokerFileHandler
from common.oh_no_parent_control_ui.diagnostic_bundle import validate_bundle
from common.oh_no_parent_control_ui.diagnostic_events import encode, event
from common.oh_no_parent_control_ui.reboot import product_reboot_required
from oh_no_parent_control.adapters import AccountsService
from oh_no_parent_control.config import validate
from oh_no_parent_control.core import AccessDenied, BackendFailure, Broker, RecoveryPending, SessionState, UserAccount
from oh_no_parent_control.execution_policy import FapolicydPolicy
from oh_no_parent_control.grant_store import FixedGrant, GrantRecord, GrantStore, PauseIntent, SavedBalance
from oh_no_parent_control.service import Service, ServiceDependencies
from tests.support.broker import Accounts, Authorizer, Extensions, Preferences, RunningApps, SignedOut, TimerUsage
from tests.support.configuration import valid_config
from tests.support.dbus import (
    RecordingAccounts, RecordingBroker, broker_service, call, close_connection, open_bus,
    release_name, request_name, spin_until,
)


@pytest.mark.parametrize('markers', (
    {'reboot-required': '', 'reboot-required.pkgs': 'oh-no-parent-control\n'},
    {'oh-no-parent-control-child-trust-reboot': ''},
    {'oh-no-parent-control-reboot-required': 'reboot\n'},
), ids=('fresh-install', 'trust-upgrade', 'fedora'))
def test_pending_reboot_exports_customer_evidence_over_private_bus(
        dbusmock_system, dbusmock_session, tmp_path, markers):
    run = tmp_path / 'run'
    run.mkdir()
    for name, contents in markers.items():
        (run / name).write_text(contents)
    with broker_service(dbusmock_system, dbusmock_session, tmp_path,
                        diagnostics_only=product_reboot_required(run)) as harness:
        handler = BrokerFileHandler(harness.writer)
        logger = logging.getLogger('onpc')
        old_level = logger.level
        logger.setLevel(logging.INFO)
        logger.addHandler(handler)
        try:
            for method, signature in (('ListManagedUsers', '(a(uss))'),
                                      ('GetOwnAccount', '(uss)'),
                                      ('ListApprovers', '(a(uss))')):
                with pytest.raises(GLib.Error) as caught:
                    call(harness.client, method, None, signature)
                assert Gio.DBusError.get_remote_error(caught.value).endswith('.Error.RebootRequired')
            assert call(harness.client, 'ListKioskUsers', None, '(a(uss))').unpack() == (
                [(1100, '[Child user]', '')],)
            assert call(harness.client, 'GetChildLanguageContext',
                        GLib.Variant('(u)', (1100,)), '(ss)').unpack() == ('', 'zh_CN.UTF-8')
            call(harness.client, 'LogEvent', GLib.Variant('(sss)', (
                'parent', 'WARNING', encode(event('parent.startup-check', {
                    'outcome': 'reboot-required', 'elapsed_ms': 25})))), '()')
            reply = call(harness.client, 'ExportDiagnosticLogs', None, '(ay)')
            data = bytes(reply.unpack()[0])
            validate_bundle(data)
            with ZipFile(BytesIO(data)) as archive:
                report = ''.join(archive.read(name).decode() for name in archive.namelist())
            assert 'product installation or upgrade requires reboot' in report
            assert 'outcome=reboot-required elapsed_ms=25' in report
            assert 'broker ready' not in report
            assert harness.accounts.sync_count == 0
            operations = [name for name, _args in harness.broker.calls]
            assert operations.count('authorize_diagnostic_export') == 2
            assert not set(operations) & {'refresh_enabled_extensions',
                'clear_live_session_runtime_caps', 'observe_grants', 'list_managed_users'}
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)


@pytest.mark.parametrize('unrelated', (False, True), ids=('no-reboot', 'unrelated-reboot'))
def test_other_reboots_leave_frontend_startup_available(
        dbusmock_system, dbusmock_session, tmp_path, unrelated):
    run = tmp_path / 'run'
    run.mkdir()
    if unrelated:
        (run / 'reboot-required').touch()
        (run / 'reboot-required.pkgs').write_text('linux-image-generic\nlibc6\n')
    with broker_service(dbusmock_system, dbusmock_session, tmp_path,
                        diagnostics_only=product_reboot_required(run)) as harness:
        for method, signature in (('ListManagedUsers', '(a(uss))'),
                                  ('GetOwnAccount', '(uss)'),
                                  ('ListApprovers', '(a(uss))')):
            assert call(harness.client, method, None, signature).unpack()
        assert harness.accounts.sync_count == 1


@pytest.mark.parametrize('name', ['Other Client.AppImage', 'Other,Client.AppImage'])
def test_bad_wildcard_directory_keeps_broker_available_and_recovers(
        dbusmock_system, dbusmock_session, tmp_path, monkeypatch, name):
    directory = tmp_path / 'apps'
    directory.mkdir()
    other = directory / name
    other.write_bytes(b'other')
    other.chmod(0o755)
    pattern = f'{directory}/Lunar Client-*.AppImage'
    preferences = mock.Mock()
    preferences.load.return_value = {'apps': {'lunar.desktop': {
        'state': 'permanent', 'patterns': [pattern],
        'targets': [str(directory / 'Lunar Client-1.AppImage')],
    }}}
    policy = FapolicydPolicy(tmp_path / 'policy.rules', tolerate_rule_errors=True)
    monkeypatch.setattr(policy, '_reload', lambda: None)
    accounts = AccountsService(object(), policy, preferences)
    monkeypatch.setattr(accounts, 'list_users', lambda: (
        UserAccount(1100, 'child', '[Child user]', False, False, True),))
    monkeypatch.setattr(accounts, 'get_filter', lambda _uid: (False, ('/usr/bin/game',)))
    monkeypatch.setattr(RecordingAccounts, 'sync_execution_policy',
                        lambda _self: accounts.sync_execution_policy())
    monkeypatch.setattr(RecordingAccounts, 'get_policy_warnings',
                        lambda _self, uid: accounts.get_policy_warnings(uid))
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        assert call(harness.client, 'ListManagedUsers', None, '(a(uss))').unpack()[0]
        assert call(harness.client, 'GetPolicyWarnings', GLib.Variant('(u)', (1100,)),
                    '(as)').unpack() == (['lunar.desktop'],)
        assert 'path=/usr/bin/game' in policy._rules_path.read_text()
        assert f'dir={directory}/' not in policy._rules_path.read_text()
        # Target authorization must run before any warning is disclosed.
        harness.broker.behaviors['get_preferences'] = AccessDenied('denied')
        with pytest.raises(GLib.Error) as denied:
            call(harness.client, 'GetPolicyWarnings', GLib.Variant('(u)', (1100,)), '(as)')
        assert Gio.dbus_error_get_remote_error(denied.value).endswith('.Error.AccessDenied')
        del harness.broker.behaviors['get_preferences']
        # Ordinary operations stay available and the next rescan retries the
        # original version wildcard, without any preference rewrite.
        assert call(harness.client, 'SetParentControl',
                    GLib.Variant('(ubu)', (1100, True, 60)), '(s)').unpack()[0]
        other.rename(directory / 'Other.AppImage')
        harness.service._sync_execution_policy_after_signal()
        assert call(harness.client, 'GetPolicyWarnings', GLib.Variant('(u)', (1100,)),
                    '(as)').unpack() == ([],)
        assert f'deny_syslog perm=execute uid=1100 : dir={directory}/' in policy._rules_path.read_text()
        preferences.save.assert_not_called()


@pytest.mark.parametrize('fault', [None, 'policy', 'extensions', 'caps', 'registration', 'log'])
def test_startup_witness_tracks_real_publication_and_required_failures(
        dbusmock_system, dbusmock_session, tmp_path, monkeypatch, caplog, fault):
    monkeypatch.setenv('INVOCATION_ID', 'a' * 32)
    client = open_bus(dbusmock_system.address)
    intervals = {}
    original_register = Service.register

    def unpublished():
        with pytest.raises(GLib.Error) as caught:
            call(client, 'ListManagedUsers', None, '(a(uss))')
        assert Gio.dbus_error_get_remote_error(caught.value) == (
            'org.freedesktop.DBus.Error.UnknownMethod')

    def phase(name, result):
        def run(_self):
            start = time.monotonic_ns()
            unpublished()
            intervals[name] = (start, time.monotonic_ns())
            if fault == name:
                raise RuntimeError('private-startup-canary')
            return result
        return run

    def register(service):
        unpublished()
        intervals['registration'] = (time.monotonic_ns(),)
        original_register(service)
        intervals['registration'] += (time.monotonic_ns(),)

    monkeypatch.setattr(RecordingAccounts, 'sync_execution_policy', phase('policy', None))
    monkeypatch.setattr(RecordingBroker, 'refresh_enabled_extensions', phase('extensions', ()))
    monkeypatch.setattr(RecordingBroker, 'clear_live_session_runtime_caps', phase('caps', ()))
    monkeypatch.setattr(Service, 'register', register)
    if fault == 'registration':
        monkeypatch.setattr(Gio.DBusConnection, 'register_object_with_closures2',
                            lambda *_args: 0)
    if fault == 'log':
        def fail_write(*_args, **_kwargs):
            raise OSError('private-startup-canary')
        monkeypatch.setattr(DailyLogWriter, 'write', fail_write)
    try:
        if fault in ('policy', 'extensions', 'registration'):
            with pytest.raises(RuntimeError):
                with broker_service(dbusmock_system, dbusmock_session, tmp_path):
                    pytest.fail('failed startup became ready')
            assert not list((tmp_path / 'logs' / 'broker').iterdir())
            assert set(intervals) == {
                'policy': {'policy'}, 'extensions': {'policy', 'extensions'},
                'registration': {'policy', 'extensions', 'caps', 'registration'},
            }[fault]
        else:
            with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
                assert call(client, 'ListManagedUsers', None, '(a(uss))').unpack()[0]
                files = list((harness.writer.root / 'broker').iterdir())
                if fault == 'log':
                    assert not files
                    assert 'private-startup-canary' not in caplog.text
                witness = call(client, 'GetStartupTimings', None, '(a{st})').unpack()[0]
                assert set(witness) == {
                    'started_ns', 'policy_ready_ns', 'extensions_ready_ns',
                    'caps_attempted_ns', 'register_started_ns', 'register_finished_ns'}
                times = [witness[key] for key in (
                    'started_ns', 'policy_ready_ns', 'extensions_ready_ns',
                    'caps_attempted_ns', 'register_started_ns', 'register_finished_ns')]
                assert times == sorted(times)
                assert times[0] <= intervals['policy'][0]
                for name, index in (('policy', 1), ('extensions', 2), ('caps', 3)):
                    assert intervals[name][1] <= times[index]
                assert intervals['registration'][0] <= times[4] <= times[5]
                assert times[5] <= intervals['registration'][1]
                assert 'private-startup-canary' not in json.dumps(witness)
            if fault == 'caps':
                assert 'runtime caps error_type=RuntimeError' in caplog.text
            assert 'private-startup-canary' not in caplog.text
    finally:
        close_connection(client)


@pytest.mark.parametrize('invocation', ['', 'private-startup-canary'])
def test_startup_does_not_log_invalid_invocation_or_require_systemd(
        dbusmock_system, dbusmock_session, tmp_path, monkeypatch, invocation):
    monkeypatch.setenv('INVOCATION_ID', invocation)
    with broker_service(dbusmock_system, dbusmock_session, tmp_path) as harness:
        witness = call(harness.client, 'GetStartupTimings', None, '(a{st})').unpack()[0]
        assert 'invocation_id' not in witness
        assert 'bus_owner' not in witness
        assert 'pid' not in witness
        assert 'private-startup-canary' not in json.dumps(witness)


def test_restart_readiness_follows_live_desktop_pairings_without_a_plasma_panel(
        dbusmock_system, tmp_path, monkeypatch, sddm_hooks):
    from oh_no_parent_control import desktops

    sddm_hooks.touch()
    display_manager = tmp_path / "display-manager.service"
    display_manager.symlink_to(tmp_path / "sddm.service")
    monkeypatch.setattr(desktops, "DISPLAY_MANAGER_UNIT", display_manager)
    accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
    accounts.sync_execution_policy = mock.Mock()
    for uid in (1001, 1002):
        preferences.save(uid, {**preferences.load(uid), "parent_control_enabled": True})
    plasma = SessionState("/org/freedesktop/login1/session/plasma", "plasma", 1001,
                          False, False, True, "online", "wayland", 1, "sddm", "KDE")
    gnome = replace(plasma, path="/org/freedesktop/login1/session/gnome", session_id="gnome",
                    uid=1002, service="gdm-password", desktop="ubuntu")

    def sessions_for_user(uid, *, timeout_seconds):
        return tuple(session for session in (plasma, gnome) if uid in (None, session.uid))

    # The previous service left rules behind. A failed activation of the
    # Plasma child's rule must prevent the restarted service from publishing.
    policy = mock.Mock()
    policy.owned_uids.return_value = {1001, 1002}
    policy.set_enabled.side_effect = RuntimeError("policy reload failed")
    handback = []

    def take_over():
        assert extensions.recoveries == [1002]
        handback.append("takeover")

    recover_grants = Broker.recover_grants_at_startup

    def recover_after_takeover(broker):
        handback.append("recovery")
        recover_grants(broker)

    monkeypatch.setattr(Broker, "recover_grants_at_startup", recover_after_takeover)
    with ExitStack() as owned:
        server = open_bus(dbusmock_system.address)
        owned.callback(close_connection, server)
        request_name(server)
        owned.callback(release_name, server)
        client = open_bus(dbusmock_system.address)
        owned.callback(close_connection, client)
        admin = open_bus(dbusmock_system.address)
        owned.callback(close_connection, admin)
        config = validate(valid_config())
        kiosk_name = client.get_unique_name()
        dependencies = ServiceDependencies(
            credentials=SimpleNamespace(uid=lambda sender: 991 if sender == kiosk_name else 1003,
                                        alive=lambda _sender: True),
            accounts=accounts, config_loader=lambda: config, authorizer=Authorizer(),
            preferences=preferences, extensions=extensions, timer_usage=TimerUsage(),
            application_catalog=None, running_apps=RunningApps(), plasma_policy=policy,
            grant_store=GrantStore(tmp_path / "grants"), take_over_plasma_expiry=take_over,
            sessions=SimpleNamespace(for_user=sessions_for_user,
                                     policy_sessions=lambda **bounds: sessions_for_user(None, **bounds),
                                     preparing_for_sleep_or_shutdown=lambda **_timeout: False),
            policy_rescan_interval_seconds=None,
        )
        log_writer = DailyLogWriter(tmp_path / "logs")
        with pytest.raises(BackendFailure, match="system-bus policy could not be applied"):
            Service(server, log_writer, dependencies=dependencies)
        assert handback == []
        policy.set_enabled.assert_called_once_with(1001, True)
        with pytest.raises(GLib.Error) as unregistered:
            call(client, "ListKioskUsers", None, "(a(uss))")
        assert Gio.dbus_error_get_remote_error(unregistered.value) == "org.freedesktop.DBus.Error.UnknownMethod"
        assert extensions.recoveries == []

        policy.set_enabled.reset_mock(side_effect=True)
        service = Service(server, log_writer, dependencies=dependencies)
        owned.callback(service.close)
        service.register()
        assert handback == ["takeover", "recovery"]
        assert policy.set_enabled.call_args_list == [mock.call(1001, True), mock.call(1002, False)]
        assert extensions.recoveries == [1002]
        users, = call(client, "ListKioskUsers", None, "(a(uss))").unpack()
        assert {uid for uid, _label, _icon in users} == {1001, 1002}
        for uid in (1001, 1002):
            assert call(admin, "RecoverChildExtension", GLib.Variant("(u)", (uid,)), "(b)").unpack() == (True,)
        assert extensions.recoveries == [1002, 1002]


def test_startup_recovers_available_children_and_a_status_read_retries_an_outage(
        dbusmock_system, tmp_path, monkeypatch):
    accounts, preferences = Accounts(), Preferences()
    for uid in (1001, 1002):
        preferences.save(uid, {**preferences.load(uid), "parent_control_enabled": True,
                               "daily_time_limit_minutes": 0})
    monkeypatch.setattr(accounts, "sync_execution_policy", lambda: None, raising=False)
    config = validate(valid_config())
    now = datetime(2026, 9, 3, tzinfo=timezone.utc)
    source = (int(now.timestamp()) - 60, 300)
    destination = (source[0], 60)
    store = GrantStore(tmp_path / "grants")
    intent = PauseIntent(source, destination, SavedBalance(240))
    records = {
        uid: store.write(GrantRecord(uid, name, fixed=FixedGrant(source), intent=intent))
        for uid, name in ((1001, "child"), (1002, "other"))
    }
    outage = True

    def read_extension(uid, *, deadline=None):
        if uid == 1002 and outage:
            raise TimeoutError("native grant temporarily unavailable")
        return destination

    monkeypatch.setattr(accounts, "get_extension", read_extension)
    started, release = threading.Event(), threading.Event()
    with ExitStack() as owned:
        server = open_bus(dbusmock_system.address)
        owned.callback(close_connection, server)
        request_name(server)
        owned.callback(release_name, server)
        client = open_bus(dbusmock_system.address)
        owned.callback(close_connection, client)
        dependencies = ServiceDependencies(
            credentials=SimpleNamespace(uid=lambda _sender: 0, alive=lambda _sender: True),
            accounts=accounts, config_loader=lambda: config, authorizer=Authorizer(),
            preferences=preferences, extensions=Extensions(), timer_usage=TimerUsage(),
            application_catalog=None, running_apps=RunningApps(), now=lambda: now,
            grant_store=store, sessions=SignedOut(), policy_rescan_interval_seconds=None,
        )
        service = Service(server, DailyLogWriter(tmp_path / "logs", now=lambda: now),
                          dependencies=dependencies)
        owned.callback(service.close)
        assert store.load(1001, "child") == replace(
            records[1001], revision=records[1001].revision + 1,
            fixed=FixedGrant(destination, ended_by_pause=True, credit_seconds=0),
            saved=intent.saved, intent=None,
        )
        assert store.load(1002, "other") == records[1002]
        service.register()
        assert call(client, "GetTimeStatus", GLib.Variant("(uu)", (1001, 0)),
                    "(uuuu)").unpack() == (0, 0, 0, 0)

        recover = service.broker.recover_grant

        def hold_worker(uid):
            started.set()
            assert release.wait(3)
            return recover(uid)

        worker = mock.Mock(side_effect=hold_worker)
        monkeypatch.setattr(service.broker, "recover_grant", worker)
        try:
            for _ in range(6):
                with pytest.raises(GLib.Error) as pending:
                    call(client, "GetGrantStatus", GLib.Variant("(uu)", (1002, 0)), "(ttuuuuustubub)")
                assert Gio.dbus_error_get_remote_error(pending.value) == RecoveryPending.dbus_name
                assert started.wait(3)
            worker.assert_called_once_with(1002)
            assert store.load(1002, "other") == records[1002]
            outage = False
        finally:
            release.set()
        spin_until(lambda: store.load(1002, "other").intent is None)
        assert store.load(1002, "other").saved == intent.saved
        worker.assert_called_once_with(1002)


@pytest.mark.parametrize("ends_in", (-10, 2), ids=("overdue at startup", "due soon"))
def test_the_policy_pass_ends_soft_app_time_without_waiting_for_its_interval(
        dbusmock_system, tmp_path, monkeypatch, ends_in):
    accounts, preferences = Accounts(), Preferences()
    preferences.save(1001, {**preferences.load(1001), "parent_control_enabled": True})
    monkeypatch.setattr(accounts, "sync_execution_policy", lambda: None, raising=False)
    config = validate(valid_config())
    started = int(time.time())
    accounts.extension = grant = (started - 60, 600)
    accounts.filter = soft_apps_allowed = (False, ("org.example.Game",))
    store = GrantStore(tmp_path / "grants")
    store.write(GrantRecord(1001, "child", fixed=FixedGrant(grant, started + ends_in, credit_seconds=600)))
    with ExitStack() as owned:
        server = open_bus(dbusmock_system.address)
        owned.callback(close_connection, server)
        dependencies = ServiceDependencies(
            credentials=SimpleNamespace(uid=lambda _sender: 0, alive=lambda _sender: True),
            accounts=accounts, config_loader=lambda: config, authorizer=Authorizer(),
            preferences=preferences, extensions=Extensions(), timer_usage=TimerUsage(),
            application_catalog=None, running_apps=RunningApps(), grant_store=store, sessions=SignedOut(),
        )
        service = Service(server, DailyLogWriter(tmp_path / "logs"), dependencies=dependencies)
        owned.callback(service.close)
        if ends_in > 0:
            assert accounts.filter == soft_apps_allowed
        service.register()
        # The pass's interval is 30 seconds.
        spin_until(lambda: accounts.filter == (False, ("/usr/bin/game", "org.example.Game")),
                   timeout=max(ends_in, 0) + 5)
        assert store.load(1001, "child").fixed.grant == accounts.extension == grant
