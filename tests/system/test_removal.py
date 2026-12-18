"""One real remove/reinstall/purge history in the guarded guest."""

import os

import pytest

import system_guest as guest
from system_assertions import verify_package_readiness
from system_removal import (remove, removed_rebooted, reinstalled_rebooted,
                            purged_rebooted, purge_reinstalled_rebooted,
                            aborted_cleanup_rollback_retry, rollback_rearmed_rebooted,
                            interrupted_finalization_retry, finalization_retry_rebooted,
                            ownership_refusal_retry, ownership_retry_rebooted,
                            identity_filesystem_refusal_retry,
                            identity_filesystem_retry_rebooted,
                            rpm_posterase_recovery, rpm_posterase_reinstalled_rebooted)
from system_removal_ownership import OWNERSHIP_GROUPS
from system_removal_identity import IDENTITY_FILESYSTEM_GROUPS

pytestmark = [pytest.mark.system, pytest.mark.guest_mutating]


def _package_readiness_phase():
    """Keep installation witnesses and preparation under this history's ID."""
    if os.environ['ONPC_SYSTEM_PHASE'] not in ('installed', 'rebooted'):
        return False
    guest.guard()
    guest.enable_diagnostics()
    verify_package_readiness(guest.installed)
    return True


def test_remove_reboot_reinstall(record_testsuite_property, capfd):
    if _package_readiness_phase():
        return
    phase = os.environ['ONPC_SYSTEM_PHASE']

    def enter(step):
        # The controller performs guarded SDDM password entry for this step.
        from system_graphical_expiry import CHILD_DESKTOP_READY, wait_for_desktop
        with capfd.disabled():
            wait_for_desktop(CHILD_DESKTOP_READY, 'ONPC-PLASMA-SESSION ' + step, timeout=660)

    if phase in ('removed-rebooted', 'reinstalled-rebooted', 'purged-rebooted'):
        {'removed-rebooted': removed_rebooted, 'reinstalled-rebooted': reinstalled_rebooted,
         'purged-rebooted': purged_rebooted}[phase](record_testsuite_property, enter)
        return
    {'removal': remove, 'purge-reinstalled-rebooted': purge_reinstalled_rebooted}[phase](
        record_testsuite_property)


def test_aborted_cleanup_rollback_retry(record_testsuite_property):
    if _package_readiness_phase():
        return
    {'rollback': aborted_cleanup_rollback_retry,
     'rollback-rearmed-rebooted': rollback_rearmed_rebooted}[
         os.environ['ONPC_SYSTEM_PHASE']](record_testsuite_property)


def test_rpm_posterase_recovery(record_testsuite_property):
    if _package_readiness_phase():
        return
    {'rpm-posterase': rpm_posterase_recovery,
     'rpm-posterase-reinstalled-rebooted': rpm_posterase_reinstalled_rebooted}[
         os.environ['ONPC_SYSTEM_PHASE']](record_testsuite_property)


@pytest.mark.parametrize('variant', ['denial-publication', 'account-finalization'])
def test_interrupted_finalization_retry(record_testsuite_property, variant):
    if _package_readiness_phase():
        return
    {variant: interrupted_finalization_retry,
     variant + '-retry-rebooted': finalization_retry_rebooted}[
         os.environ['ONPC_SYSTEM_PHASE']](record_testsuite_property, variant)


@pytest.mark.parametrize('variant', tuple(OWNERSHIP_GROUPS))
def test_ownership_refusal_retry(record_testsuite_property, variant):
    if _package_readiness_phase():
        return
    phase = os.environ['ONPC_SYSTEM_PHASE']
    variants = OWNERSHIP_GROUPS[variant]
    for index, current in enumerate(variants):
        if phase == (current if index == 0 else current + '-reinstalled-rebooted'):
            ownership_refusal_retry(record_testsuite_property, current,
                                    continue_after=variants[index - 1] if index else None)
            return
        if phase == current + '-retry-rebooted':
            ownership_retry_rebooted(record_testsuite_property, current,
                next_variant=variants[index + 1] if index + 1 < len(variants) else None)
            return
    raise AssertionError('ownership:unselected-phase')


@pytest.mark.parametrize('variant', tuple(IDENTITY_FILESYSTEM_GROUPS))
def test_identity_filesystem_refusal_retry(record_testsuite_property, variant):
    if _package_readiness_phase():
        return
    phase = os.environ['ONPC_SYSTEM_PHASE']
    variants = IDENTITY_FILESYSTEM_GROUPS[variant]
    for index, current in enumerate(variants):
        if phase == (current if index == 0 else current + '-reinstalled-rebooted'):
            identity_filesystem_refusal_retry(record_testsuite_property, current,
                continue_after=variants[index - 1] if index else None)
            return
        if phase == current + '-retry-rebooted':
            identity_filesystem_retry_rebooted(record_testsuite_property, current,
                next_variant=variants[index + 1] if index + 1 < len(variants) else None)
            return
    raise AssertionError('identity-filesystem:unselected-phase')
