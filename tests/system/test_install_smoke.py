"""Execute only in the guarded VM via make check-system, never on the host."""

from functools import cache
import json
import os
import pwd

import pytest

import system_guest as guest
from system_assertions import session_limits, validation_stage, verify_package_readiness

pytestmark = [pytest.mark.system, pytest.mark.guest_mutating]


@pytest.fixture(autouse=True)
def require_isolated_guest():
    guest.guard()
    guest.enable_diagnostics()


@pytest.fixture(scope='module')
def before_install():
    return json.loads((guest.PAYLOAD / 'before.json').read_text())


@pytest.fixture(scope='module')
def installed_readiness(record_testsuite_property, before_install):
    # Each pytest invocation handles one phase. Guarded test bodies share only
    # the unchanged readiness observation, not the kiosk's mutations or results.
    @cache
    def check(*, reboot_required):
        outcomes = guest.installed(reboot_required=reboot_required, package_boot=not reboot_required)
        if 'fedora_kde' in before_install:
            guest.verify_fedora_kde_install(before_install, reboot_required=reboot_required)
        record_testsuite_property('onpc.installed.initial-service-state',
                                  json.dumps(outcomes, sort_keys=True))

    return check


def test_installed_package(installed_readiness, before_install):
    verify_package_readiness(installed_readiness)
    if 'fedora_kde' in before_install:
        # The first transaction must have made Malcontent available to
        # AccountsService already, and the station must stay unrestricted.
        from system_kiosk_accounts import NAME, resolve
        station = pwd.getpwnam(NAME)
        resolve(station)
        guest.require(session_limits(station.pw_uid)[0] == 0, 'fedora-kde:station-time-limit')


def test_enforcement_startup_failure_recovery(record_testsuite_property):
    from system_enforcement_startup import exercise
    guest.require(os.environ['ONPC_SYSTEM_PHASE'] == 'enforcement-startup',
                  'enforcement-startup:test-phase')
    exercise(record_testsuite_property)


def test_broker_policy_startup_failure_recovery(record_testsuite_property):
    from system_enforcement_startup import verify_broker_reconciliation
    guest.require(os.environ['ONPC_SYSTEM_PHASE'] == 'broker-startup',
                  'broker-startup:test-phase')
    verify_broker_reconciliation(record_testsuite_property)


def test_previous_package_policy_preservation(record_testsuite_property):
    from system_previous_upgrade import prepare, verify_updated, verify_reboot
    phase = os.environ['ONPC_SYSTEM_PHASE']
    guest.require(phase in ('previous-policy', 'installed', 'rebooted'),
                  'previous-upgrade:test-phase')
    {'previous-policy': prepare, 'installed': verify_updated, 'rebooted': verify_reboot}[
        phase](record_testsuite_property)


def test_saved_grant_update(record_testsuite_property, capfd):
    from system_graphical_expiry import CHILD_DESKTOP_READY, wait_for_desktop
    from system_saved_grant_update import prepare, verify_updated, verify_reboot
    phase = os.environ['ONPC_SYSTEM_PHASE']
    guest.require(phase in ('previous-policy', 'installed', 'rebooted'),
                  'saved-grant-update:test-phase')

    def request_entry():
        with capfd.disabled():
            wait_for_desktop(CHILD_DESKTOP_READY, 'ONPC-FIXTURE-DESKTOP-ENTRY', timeout=660)

    if phase == 'installed':
        verify_updated(record_testsuite_property)
    else:
        {'previous-policy': prepare, 'rebooted': verify_reboot}[phase](
            record_testsuite_property, request_entry)


def test_trusted_native_upgrade_fixtures(record_testsuite_property):
    from system_trusted_fixtures import qualify
    guest.require(os.environ['ONPC_SYSTEM_PHASE'] == 'trusted-fixtures',
                  'trusted-fixtures:test-phase')
    qualify(record_testsuite_property)


@pytest.fixture
def plasma_step(capfd):
    """Ask the controller for one guarded step at the Plasma greeter or desktop."""
    def enter(step):
        from system_graphical_expiry import CHILD_DESKTOP_READY, wait_for_desktop
        with capfd.disabled():
            wait_for_desktop(CHILD_DESKTOP_READY, 'ONPC-PLASMA-SESSION ' + step, timeout=660)

    return enter


def test_first_configuration_interruption_retry(record_testsuite_property, plasma_step):
    from system_first_configure import exercise, verify_reboot
    if os.environ['ONPC_SYSTEM_PHASE'] == 'first-configure':
        exercise(record_testsuite_property)
        return
    guest.require(os.environ['ONPC_SYSTEM_PHASE'] == 'first-configure-rebooted', 'first-configure:test-phase')
    verify_reboot(record_testsuite_property, plasma_step)


def test_plasma_native_pam_refresh(record_testsuite_property, plasma_step):
    from system_plasma_native_update import verify_native_updates
    guest.require(os.environ['ONPC_SYSTEM_PHASE'] == 'plasma-native-refresh', 'plasma-native-update:test-phase')
    verify_native_updates(record_testsuite_property, plasma_step)


@pytest.mark.parametrize('variant', ['plain', 'distro-profile', 'administrator-override',
                                   'pending-vendor'])
def test_pam_environment_installation_variants(variant, record_testsuite_property):
    from system_pam_variants import exercise, verify_reboot, remove, verify_removed_reboot
    phase = os.environ['ONPC_SYSTEM_PHASE']
    if phase == f'pam-{variant}':
        exercise(record_testsuite_property, variant)
    elif phase == f'pam-{variant}-rebooted':
        verify_reboot(record_testsuite_property, variant)
    elif phase == f'pam-{variant}-configured-rebooted':
        remove(record_testsuite_property, variant)
    else:
        guest.require(phase == f'pam-{variant}-removed-rebooted', 'pam-variants:test-phase')
        verify_removed_reboot(record_testsuite_property, variant)


def test_kiosk_account_classification_survives_reboot(
        record_testsuite_property, installed_readiness, before_install):
    phase = os.environ['ONPC_SYSTEM_PHASE']
    guest.require(phase in ('installed', 'rebooted'), 'kiosk-accounts:test-phase')
    pending = phase == 'installed'
    with validation_stage('kiosk-accounts', 'installed-readiness', record=record_testsuite_property):
        verify_package_readiness(installed_readiness)
    if 'fedora_kde' in before_install:
        from system_kiosk_accounts import verify_fresh_plasma_account
        with validation_stage('kiosk-accounts', 'classification', record=record_testsuite_property):
            verify_fresh_plasma_account(pending=pending, record=record_testsuite_property)
        return
    from system_kiosk_accounts import exercise, verify_reboot
    from system_kiosk_admission import verify as verify_admission, verify_gates
    from system_kiosk_confinement import verify_session_composition

    rules_before = guest.execution_rule_state() if pending else None
    if pending:
        # Routing mutations precede the retained-metadata witness. Subsequent
        # gate observations must preserve the exact cache saved for reboot.
        with validation_stage('kiosk-accounts', 'admission', record=record_testsuite_property):
            verify_admission(record_testsuite_property)
    action = exercise if pending else verify_reboot
    with validation_stage('kiosk-accounts', 'classification', record=record_testsuite_property):
        action(record_testsuite_property)
    verify_gates(record_testsuite_property)
    verify_session_composition(record_testsuite_property)
    if pending:
        guest.verify_reboot_gate()
        guest.require(guest.execution_rule_state() == rules_before,
                      'kiosk-accounts:policy-changed-before-reboot')
