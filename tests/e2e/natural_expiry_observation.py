"""TIME04: submitted child work and one measured natural-expiry deadline."""
from dataclasses import asdict
import math
import time

from accessible_ui import countdown_seconds, work_saved_texts
from countdown import CountdownSample
from private_artifacts import require
from ui_observations import AppActivityObservation, compare_app_activity
import watch_activity


# Predeclared engineering test bounds, not changes to product timing promises.
# One-second scheduling retains TIME04's existing sampling precision. A sample
# completing more than 15 seconds after the previous completion is missed and
# fails, including transport outages; no new deadline is granted on recovery.
SAMPLE_INTERVAL_SECONDS = 1
MAX_SAMPLE_GAP_SECONDS = 15
# Match TIME04's existing upper-end-plus-15 observation allowance.
LOCK_OBSERVATION_SECONDS = 15
# Input challenges and peer isolation are functional verification, not expiry
# latency measurements. Allow slow navigation/transport without adding sleeps.
# Each complete sequence gets one original deadline, never a budget per retry.
LOCK_VERIFICATION_SECONDS = 180
# Recovery includes the complete guarded GDM return, two recipient proofs,
# authentication, original-window input and independent work readback. Those
# transport stages share this finite original recovery clock; this is not a
# product lock-effect allowance.
RECOVERY_SECONDS = 300
# Foreground-revocation engineering consumers declare this bound before input.
# It is deliberately explicit so a mismatch requires a behavior decision.
FOREGROUND_REVOCATION_RESPONSE_SECONDS = 15
# Leave both TIME04's ten-second quiet margin and one whole bounded read before
# expiry, since the engineering transport has no panel seconds to recheck.
ACTIVITY_CUTOFF_SECONDS = 10 + MAX_SAMPLE_GAP_SECONDS


def engineering_deadline(triggered_at, budget):
    """Anchor an observation/outage budget once to its original trigger."""
    require(type(triggered_at) in (int, float) and math.isfinite(triggered_at)
            and budget in (LOCK_OBSERVATION_SECONDS,
                           LOCK_VERIFICATION_SECONDS, RECOVERY_SECONDS,
                           FOREGROUND_REVOCATION_RESPONSE_SECONDS),
            'natural-expiry:engineering-budget')
    return triggered_at + budget


def _engineering_read(ui, guard, operation, *, deadline, boot_sha256, previous_completed):
    """A late completed read fails even when it happens to find a lock."""
    guard()
    started = time.monotonic()
    require(started < deadline and started - previous_completed <= MAX_SAMPLE_GAP_SECONDS,
            'natural-expiry:engineering-missed-sample')
    value = ui.observe('child-natural-expiry-engineering-' + operation)['natural_expiry']
    completed = time.monotonic()
    guard()
    require(ui.boot_proof == boot_sha256, 'natural-expiry:wrong-boot')
    require(completed < deadline, 'natural-expiry:engineering-deadline')
    require(completed - previous_completed <= MAX_SAMPLE_GAP_SECONDS,
            'natural-expiry:engineering-missed-sample')
    return value, completed


def await_engineering_expiry(ui, guard, activity, *, expiry_at, boot_sha256):
    """Use original work until a panel-independent lock, on the original clock.

    The caller owns fixture readiness, the real entitlement, transport and VM
    lease. ``expiry_at`` is the already established absolute controller monotonic
    expiry, never the time this observer or a retry begins. Only native lock
    input and its independent result can establish protection afterward.
    """
    require(type(activity) is AppActivityObservation, 'natural-expiry:engineering-entry')
    deadline = engineering_deadline(expiry_at, LOCK_OBSERVATION_SECONDS)
    previous_completed = time.monotonic()
    actions = 0
    session = None
    operation = 'observe'
    with watch_activity.operation('Observing natural expiry independently of the child panel'):
        while True:
            value, completed = _engineering_read(ui, guard, operation, deadline=deadline,
                boot_sha256=boot_sha256, previous_completed=previous_completed)
            session = session or value['session_sha256']
            require(value['session_sha256'] == session, 'natural-expiry:session-changed')
            actions += int(value['acted'])
            if value['state'] == 'locked':
                require(completed >= expiry_at, 'natural-expiry:premature-lock')
                return {'lock': value['lock'], 'session_sha256': session,
                        'expiry_at': expiry_at, 'observed_monotonic': completed,
                        'activity_actions': actions}
            compare_app_activity(AppActivityObservation.from_value(value['activity']), activity)
            previous_completed = completed
            # Stop mutations before zero using the original controller clock;
            # panel values and observer retries cannot extend usable input.
            operation = ('activity' if completed + SAMPLE_INTERVAL_SECONDS
                         < expiry_at - ACTIVITY_CUTOFF_SECONDS else 'observe')
            guard()
            require(time.monotonic() + SAMPLE_INTERVAL_SECONDS < deadline,
                    'natural-expiry:engineering-deadline')
            time.sleep(SAMPLE_INTERVAL_SECONDS)


def await_natural_expiry(journey, guard, previous, activity, *, maximum_seconds=240, child=None,
                         early_seconds=2, late_seconds=LOCK_OBSERVATION_SECONDS):
    """Observe Lock locally after submitted work; no last-second app input.

    The existing activity capture proves normal Submit and its independent
    result before this wait. Guest timestamps preserve the original measured
    bound even if the controller or reply pauses for minutes. Both native lock
    state and the qualified public lock surface must be observed within it.
    """
    require(type(previous) is CountdownSample and type(activity) is AppActivityObservation,
            'natural-expiry:entry')
    low, high = countdown_seconds(previous.countdown.text)
    require(type(maximum_seconds) is int and maximum_seconds in (240, 600, 1500)
            and 0 < low <= high <= maximum_seconds, 'natural-expiry:positive-time')
    require(child in (None, 'existing'), 'natural-expiry:child-binding')
    require(activity.pid is not None and activity.state is not None and (
            activity.binding == 'native-primary' and activity.state[1] == 'ONPC fixture draft'
            or activity.binding == 'game-primary'
            and activity.state[1] == 'No submitted draft'
            and activity.state[2] in ('Moves: 1; token: 1', 'Moves: 2; token: 2')
            or activity.binding in ('work-jordan', 'work-riley')
            and activity.state[0] == activity.state[1]
            and activity.state[1] in work_saved_texts(
                activity.binding.removeprefix('work-'))),
            'natural-expiry:submitted-work')
    original_start = previous.guest_read_bounds[0]
    with watch_activity.operation('Observing natural lock after the child’s submitted work'):
        attempt_deadline = guard()
        require(journey.ui.boot_proof == previous.boot_sha256, 'natural-expiry:wrong-boot')
        require(time.monotonic() < attempt_deadline, 'natural-expiry:deadline')
        journey.ui.begin_natural_expiry(original_start,
            original_start + (high + late_seconds) * 1_000_000_000)
        value = journey.ui.observe('child-natural-expiry-wait-lock',
            **({'child': child} if child is not None else {}))['natural_expiry']
        attempt_deadline = guard()
        require(journey.ui.boot_proof == previous.boot_sha256, 'natural-expiry:wrong-boot')
        require(time.monotonic() < attempt_deadline, 'natural-expiry:deadline')
        return {**check_natural_lock(previous, value, early_seconds=early_seconds,
                                    late_seconds=late_seconds),
                'activity_before_wait': asdict(activity)}


def check_natural_lock(previous, value, *, early_seconds=2, late_seconds=LOCK_OBSERVATION_SECONDS):
    """Compare the qualified lock with the immutable countdown on the guest clock."""
    low, high = countdown_seconds(previous.countdown.text)
    original_start, original_end = previous.guest_read_bounds
    elapsed = [(value['lock_read_bounds'][0] - original_end) / 1e9,
               (value['lock_read_bounds'][1] - original_start) / 1e9]
    require(elapsed[1] >= low - early_seconds, 'natural-expiry:premature-lock')
    require(0 <= elapsed[0] <= elapsed[1] < high + late_seconds, 'natural-expiry:deadline')
    return {'initial_countdown': asdict(previous), 'lock': value['lock'],
            'lock_read_bounds': value['lock_read_bounds'], 'elapsed_interval_seconds': elapsed}
