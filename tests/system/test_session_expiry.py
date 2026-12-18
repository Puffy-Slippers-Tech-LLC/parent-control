"""Real GDM expiry and live GNOME recovery in the guarded installed guest."""

import os

import pytest

pytestmark = [pytest.mark.system, pytest.mark.guest_mutating]


def test_kiosk_expiry_graphical_runtime(record_testsuite_property):
    from system_graphical_expiry import verify
    verify(record_testsuite_property)


def test_usage_reader_failure_recovery(record_testsuite_property):
    from system_session_expiry import verify_usage_reader_recovery
    verify_usage_reader_recovery(record_testsuite_property)


def test_foreground_revocation(record_testsuite_property):
    from system_graphical_expiry import verify_foreground_revoke
    verify_foreground_revoke(record_testsuite_property)


def test_expiry_during_pending_approval(record_testsuite_property):
    from system_graphical_expiry import verify_pending_approval
    verify_pending_approval(record_testsuite_property)


def test_policy_changes_before_expiry(record_testsuite_property):
    from system_graphical_expiry import verify_policy_order
    verify_policy_order(record_testsuite_property)


def test_session_replacement_before_expiry(record_testsuite_property):
    from system_graphical_expiry import verify_session_replacement
    verify_session_replacement(record_testsuite_property)


def test_broker_crash_before_expiry(record_testsuite_property):
    from system_graphical_expiry import verify_broker_crash
    verify_broker_crash(record_testsuite_property)


def test_broker_stop_before_expiry(record_testsuite_property):
    from system_graphical_expiry import verify_broker_stop
    verify_broker_stop(record_testsuite_property)


def test_broker_stall_before_expiry(record_testsuite_property):
    from system_graphical_expiry import verify_broker_stall
    verify_broker_stall(record_testsuite_property)


def test_timer_replacement_before_expiry(record_testsuite_property):
    from system_graphical_expiry import verify_timer_replacement
    verify_timer_replacement(record_testsuite_property)


def test_secure_lock_completion(record_testsuite_property):
    from system_graphical_expiry import verify_lock_completion
    verify_lock_completion(record_testsuite_property)


def test_transient_lock_recovery(record_testsuite_property):
    from system_graphical_expiry import verify_lock_retry
    verify_lock_retry(record_testsuite_property)


def test_persistent_lock_outage(record_testsuite_property):
    from system_graphical_expiry import verify_lock_outage
    verify_lock_outage(record_testsuite_property)


@pytest.fixture
def plasma_desktop(record_testsuite_property, capfd):
    from system_assertions import validation_stage
    from system_graphical_expiry import CHILD_DESKTOP_READY, wait_for_desktop

    def enter(step):
        with validation_stage('plasma', step, record=record_testsuite_property), capfd.disabled():
            wait_for_desktop(CHILD_DESKTOP_READY, 'ONPC-PLASMA-SESSION ' + step, timeout=660)

    return enter


def test_plasma_session_bus_policy(record_testsuite_property, plasma_desktop):
    from system_plasma_session_policy import verify
    verify(record_testsuite_property, plasma_desktop)


def test_plasma_expiry_recovery(record_testsuite_property, plasma_desktop):
    from system_plasma_expiry import verify_plasma_expiry_recovery
    verify_plasma_expiry_recovery(record_testsuite_property, plasma_desktop)


def test_sddm_station_recovery(record_testsuite_property, plasma_desktop):
    from system_sddm_station import verify
    verify(record_testsuite_property, plasma_desktop)


def test_plasma_replacement_timer_recovery(record_testsuite_property):
    from system_plasma_replacement import verify
    verify(record_testsuite_property)


def test_plasma_panel_activation_recovery(record_testsuite_property, plasma_desktop):
    from system_plasma_panel import verify
    verify(record_testsuite_property, plasma_desktop)


_plasma_expiry_focuses = os.environ.get('ONPC_PLASMA_EXPIRY_FOCUSES', '').split(',')

if 'test_plasma_broker_stop' in _plasma_expiry_focuses:
    # Explicit installed qualification only. Keep the full case and its ID.
    def test_plasma_broker_stop(record_testsuite_property, plasma_desktop):
        from system_plasma_expiry import verify_plasma_expiry_recovery
        verify_plasma_expiry_recovery(record_testsuite_property, plasma_desktop, focus='broker-stop')


if 'test_plasma_confirmation_retry' in _plasma_expiry_focuses:
    def test_plasma_confirmation_retry(record_testsuite_property, plasma_desktop):
        from system_plasma_expiry import verify_plasma_expiry_recovery
        verify_plasma_expiry_recovery(record_testsuite_property, plasma_desktop, focus='confirmation-retry')


def test_saved_time_lock_before_capture(record_testsuite_property):
    import system_guest as guest
    from system_saved_time_lock import verify
    phase = os.environ['ONPC_SYSTEM_PHASE']
    guest.require(phase in ('saved-time-lock', 'saved-time-lock-ordinary'),
                  'pause-capture:unexpected-phase')
    verify(record_testsuite_property, raw=phase == 'saved-time-lock')
