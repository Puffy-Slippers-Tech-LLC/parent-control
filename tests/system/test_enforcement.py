"""Installed launch assertions; execute only through the guarded VM controller."""

import pytest

from system_enforcement import (
    broker_save_failure_recovery,
    native_policy_transition, native_probe_lifecycle, native_probe_storage_lifecycle,
    observe_catalog, partial_termination_retry, provision_catalog, provision_native,
)
from system_assertions import validation_stage

pytestmark = [pytest.mark.system, pytest.mark.guest_mutating]


def test_broker_save_failure_recovery(record_testsuite_property):
    """Retain prior child policy after a real storage fault, then retry."""
    broker_save_failure_recovery(record_testsuite_property)


def test_partial_app_termination_retry(record_testsuite_property):
    """Preserve real partial app closure and fail-closed state, then retry."""
    partial_termination_retry(record_testsuite_property)


def _named_entry(record, capfd, history):
    """Ask the runner for one named guarded child entry and wait for its receipt."""
    from system_graphical_expiry import CHILD_DESKTOP_READY, wait_for_desktop

    def enter(operation):
        with validation_stage(history, operation, record=record), capfd.disabled():
            wait_for_desktop(CHILD_DESKTOP_READY, 'ONPC-PLASMA-SESSION ' + operation, timeout=1020)
    return enter


def test_broker_retries_app_blocks_after_entry(record_testsuite_property, capfd):
    """Sign in, then unlock the same desktop, with panel retries refused."""
    from system_entry_retry import entry_retry

    enter = _named_entry(record_testsuite_property, capfd, 'entry-retry')
    entry_retry(record_testsuite_property, lambda kind: enter('retry-child-' + kind))


def test_desktop_entry_ordering(record_testsuite_property, capfd):
    """Close a pinned app before the first usable input on fresh entry and return."""
    from system_entry_ordering import entry_ordering

    entry_ordering(record_testsuite_property, _named_entry(record_testsuite_property, capfd, 'entry-ordering'))


def test_gnome_lock_at_zero(record_testsuite_property, capfd):
    """Record what a child's processes may do to its locked GNOME desktop at zero, then end that lock as root."""
    from system_gnome_lock import verify

    verify(record_testsuite_property, _named_entry(record_testsuite_property, capfd, 'gnome-lock'))


def test_firefox_hard_block_at_desktop_entry(record_testsuite_property, capfd):
    """Exercise the stock Ubuntu/Kubuntu browser offline, through a real child sign-in."""
    import json
    from pathlib import Path
    import pwd
    import time
    import system_guest as guest
    from system_assertions import accepted, account_states
    from system_caller import PersistentCaller
    from system_enforcement import (
        FIREFOX, GECKODRIVER, firefox_launch, firefox_processes, open_firefox,
        recover_firefox_at_entry, sign_out, signed_out_services, user_service, wait_for_firefox,
    )
    from system_graphical_expiry import CHILD_DESKTOP_READY, wait_for, wait_for_desktop
    from system_saved_time_lock import approve

    guest.guard()
    guest.enable_diagnostics()
    child = pwd.getpwnam('onpc-child-riley')
    other = pwd.getpwnam('onpc-child-jordan')
    parent = pwd.getpwnam('onpc-parent-jamie').pw_uid
    uid = child.pw_uid
    kiosk = json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid']
    manager = Path('/etc/systemd/system/display-manager.service').resolve(strict=True).name
    guest.require(manager in ('sddm.service', 'gdm.service', 'gdm3.service'), 'firefox:display-manager')
    plasma = manager == 'sddm.service'
    peers = account_states((other.pw_uid, parent))
    desktop = 'firefox_firefox.desktop'
    routes = ('firefox', 'snap-run', 'browser')

    def stage(name):
        return validation_stage('firefox', name, record=record_testsuite_property)

    with signed_out_services(other), PersistentCaller(parent) as admin:
        def request(method, signature='(u)', *args):
            # Plasma can take the transaction lock after a settings change.
            # Only Busy confirms that the broker declined the call before writing.
            def attempt():
                reply = admin.call(method, signature, (uid, *args))
                return None if reply.get('error') == guest.BUS + '.Error.Busy' else reply

            reply = wait_for(attempt, 'firefox:busy:' + method, timeout=30)
            return accepted(reply, category='firefox:' + method)

        def preferences():
            return json.loads(request('GetPreferences')[0])

        def approve_soft_apps():
            with PersistentCaller(kiosk) as station:
                approve(station, {'parent': parent, 'child': uid}, allow_soft=True)
            approved = account_states((uid,))[uid]
            grant = approved[3]
            guest.require(grant[0] <= time.time() < sum(grant) and approved[4] == [False, [FIREFOX]],
                          'firefox:active-grant-and-hard-filter')
            return approved

        def save_firefox(state):
            prefs = preferences()
            prefs['apps'][desktop] = dict(state=state, targets=[FIREFOX], patterns=[],
                                          user_saved_match_rule=False)
            request('SetPreferences', '(us)', json.dumps(prefs))

        with signed_out_services(child):
            with stage('positive-controls'):
                original = request('GetPreferences')[0]
                prefs = json.loads(original)
                guest.require(not prefs['apps'] and not prefs['parent_control_enabled'], 'firefox:clean-policy')
                targets = [row[4] for row in request('ListApplications')[0] if row[0] == desktop]
                guest.require(targets == [[FIREFOX]], 'firefox:catalog')
                for route in (*routes, 'driver'):
                    firefox_launch(child, route, allowed=True)

            with stage('strict'):
                request('SetParentControl', '(ubu)', True, 0)
                original_minutes = prefs['daily_time_limit_minutes']
                prefs = preferences()
                # The second real command shares the Snap but has no desktop file.
                # Give it a test policy ID so a package-wide denial cannot pass.
                prefs['apps'] = {
                    key: dict(state=state, targets=[target], patterns=[], user_saved_match_rule=False)
                    for key, state, target in ((desktop, 'permanent', FIREFOX),
                                               ('onpc-driver.desktop', 'conditional', GECKODRIVER))}
                request('SetPreferences', '(us)', json.dumps(prefs))
                guest.require(preferences()['apps'] == prefs['apps'], 'firefox:policy-readback')
                firefox_launch(child, 'firefox', allowed=False)
                firefox_launch(child, 'driver', allowed=False)

            with stage('station-approval'):
                approved = approve_soft_apps()
                guest.require(approved[1:3] == (2, 0), 'firefox:zero-daily-time')
                firefox_launch(child, 'firefox', allowed=False)
                firefox_launch(child, 'driver', allowed=True)

            with stage('entry-repair'):
                # This restarts the broker, so it must precede the real sign-in:
                # SDDM's greeter is trusted only by the broker that saw it start.
                recover_firefox_at_entry(child, 'sddm' if plasma else None)
                guest.require(account_states((uid,))[uid] == approved and time.time() < sum(approved[3])
                              and not request('GetPolicyWarnings')[0], 'firefox:grant-or-policy-changed')
                firefox_launch(child, 'firefox', allowed=False)
                firefox_launch(child, 'driver', allowed=True)

            with stage('desktop-approval'):
                # Settings stay locked while soft-app time runs. Daily time lets
                # the child stay signed in once that time is revoked.
                request('RevokeOneTimeGrant')
                request('SetParentControl', '(ubu)', True, 600)
                approve_soft_apps()

        with stage('password-sign-in'), capfd.disabled():
            wait_for_desktop(CHILD_DESKTOP_READY, 'ONPC-FIXTURE-DESKTOP-ENTRY', timeout=780)

        with stage('signed-in-launches'):
            for route in routes:
                firefox_launch(child, route, allowed=False)
            for route in ('menu', 'link'):
                open_firefox(child, route, allowed=False)
            firefox_launch(child, 'driver', allowed=True)
            firefox_launch(other, 'firefox', allowed=True)

        with stage('revocation'):
            request('RevokeOneTimeGrant')
            firefox_launch(child, 'driver', allowed=False)
            firefox_launch(child, 'firefox', allowed=False)

        with stage('running-app-closure'):
            guest.run([*user_service(other), FIREFOX, '--headless'])
            peer_browser = wait_for_firefox(other)
            save_firefox('allowed')
            open_firefox(child, 'menu', allowed=True)
            save_firefox('permanent')
            wait_for(lambda: not firefox_processes(child), 'firefox:still-open-after-block', timeout=30)
            guest.require(peer_browser <= firefox_processes(other).keys(), 'firefox:peer-browser-closed')
            for route in ('menu', 'link'):
                open_firefox(child, route, allowed=False)

        with stage('restoration'):
            request('SetParentControl', '(ubu)', False, original_minutes)
            request('SetPreferences', '(us)', original)
            guest.require(request('GetPreferences')[0] == original and account_states(peers) == peers,
                          'firefox:restoration-or-peer-mismatch')
            firefox_launch(child, 'firefox', allowed=True)
            firefox_launch(child, 'driver', allowed=True)
            sign_out(child, plasma=plasma)


def run_checks(record, checks):
    """Keep each finite check's evidence and original failure within its group."""
    for stage, check in checks:
        def observed(key, value):
            record(f'{key}.{stage}', value)
        with validation_stage('enforcement-check', stage, record=record):
            check(observed)


def test_kiosk_execution_confinement(record_testsuite_property):
    """Run every finite enforcement validation on one prepared live guest."""
    run_checks(record_testsuite_property, (
        ('kiosk-integration', _kiosk_execution_confinement),
        ('native-command-policy', _native_command_policy_is_uid_scoped),
        ('native-probe-lifecycle', _native_probe_systemd_lifecycle),
        ('pattern-and-launcher-retention', _native_future_pattern_is_uid_scoped),
        ('offline-expiry-and-pam', _kiosk_expiry_installed_runtime),
    ))


def _kiosk_execution_confinement(record_testsuite_property):
    # Stable ID 267 now observes the selected session composition. Reachable
    # escape attempts remain separate pending engineering obligations.
    from system_kiosk_confinement import verify_session_composition
    from system_kiosk_admission import (PLASMA_SERVICES, display_service,
                                        verify as verify_admission, verify_plasma_admission)
    from system_kiosk_scope import verify as verify_scope
    plasma = ((('plasma-admission', verify_plasma_admission),)
              if display_service() in PLASMA_SERVICES else ())
    run_checks(record_testsuite_property, (
        ('session-composition', verify_session_composition),
        ('login-admission', verify_admission),
        *plasma,
        ('integration-scope', verify_scope),
    ))


def _native_command_policy_is_uid_scoped(record_testsuite_property):
    from system_caller import PersistentCaller
    native_accounts = provision_native()

    def catalog(record):
        provision_catalog(native_accounts)
        observe_catalog(native_accounts, record, caller=caller)

    with PersistentCaller(native_accounts['parent']) as caller:
        run_checks(record_testsuite_property, (
            ('command-policy', lambda record: native_policy_transition(
                native_accounts, record, caller=caller)),
            ('whitespace-policy', lambda record: native_policy_transition(
                provision_native('whitespace'), record, variant='whitespace', caller=caller)),
            ('selected-child-catalog', catalog),
        ))


def _native_probe_systemd_lifecycle(record_testsuite_property):
    # One continuous scenario also proves a settled refusal permits a fresh
    # independent generation; retain each stage's distinct evidence.
    from system_probe_sandbox import native_probe_broker_sandbox
    run_checks(record_testsuite_property, (
        ('refusal', lambda record: native_probe_lifecycle(record, refuse_admission=True)),
        ('after-refusal', native_probe_lifecycle),
        ('broker-storage', native_probe_storage_lifecycle),
        ('broker-sandbox', native_probe_broker_sandbox),
        ('lost-sender', lambda record: native_probe_lifecycle(record, lose_sender=True)),
        ('fresh-after-loss', native_probe_lifecycle),
    ))


def _native_future_pattern_is_uid_scoped(record_testsuite_property):
    """Keep pattern growth and missing-launcher persistence in one finite case."""
    from system_caller import PersistentCaller
    accounts = provision_native('pattern')
    with PersistentCaller(accounts['parent']) as caller:
        run_checks(record_testsuite_property, (
            ('future-pattern', lambda record: native_policy_transition(
                accounts, record, variant='pattern', caller=caller)),
            ('missing-launcher', lambda record: native_policy_transition(
                provision_native('retention'), record, variant='retention', caller=caller)),
        ))


def _kiosk_expiry_installed_runtime(record_testsuite_property):
    import json
    import re
    import system_guest as guest
    from system_kiosk_admission import PLASMA_SERVICES, display_service
    from system_session_expiry import verify_offline_recovery, verify_pam_scopes

    guest.guard()

    def record_backend(stage):
        # An earlier native fixture can fail to restore policy after losing
        # fapolicyd. Observe this case's entry/exit without restarting it,
        # refreshing trust, or replacing the original setup failure.
        previous_returncode = guest.commands.last_returncode
        observation = {'read': 'unavailable'}
        try:
            raw = guest.commands.run([
                'systemctl', 'show', 'fapolicyd.service',
                '--property=ActiveState,Result,MainPID,ExecMainStatus,ExecMainExitTimestampMonotonic'],
                timeout=3, check=False, merge_stderr=False).decode('ascii')
            observation['read'] = 'read' if guest.commands.last_returncode == 0 else 'failed'
            fields = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
            for key, allowed in (
                    ('ActiveState', ('active', 'inactive', 'failed', 'activating',
                                     'deactivating', 'reloading')),
                    ('Result', ('success', 'exit-code', 'signal', 'core-dump',
                                'timeout', 'watchdog', 'start-limit-hit', 'oom-kill'))):
                value = fields.get(key)
                observation[key] = value if value in allowed else 'unknown'
            for key in ('MainPID', 'ExecMainStatus', 'ExecMainExitTimestampMonotonic'):
                value = fields.get(key, '')
                if re.fullmatch(r'[0-9]{1,20}', value) and int(value) < 2 ** 64:
                    if key == 'MainPID':
                        observation['process_present'] = int(value) > 0
                    else:
                        observation[key] = int(value)
        except Exception:
            # Diagnostic errors and raw output must not reach assertions.
            observation['read'] = 'unavailable'
        finally:
            guest.commands.last_returncode = previous_returncode
        try:
            record_testsuite_property('onpc.expiry.backend.' + stage,
                                      json.dumps(observation, sort_keys=True))
        except Exception:
            pass

    # A signed-out child needs the GNOME extension on the GDM route only.
    if display_service() not in PLASMA_SERVICES:
        record_backend('before-offline-recovery')
        try:
            verify_offline_recovery(record_testsuite_property)
        finally:
            record_backend('after-offline-recovery')
    verify_pam_scopes(record_testsuite_property)
