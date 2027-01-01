"""Installed observations of Plasma expiry in the guarded fixture desktop."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import pwd
import select
import subprocess
import sys
from threading import Event
import time

import system_guest as guest
from system_assertions import accepted, account_property, account_state, call
from system_caller import PersistentCaller, TextAgent
from system_extension_monitor import BrokerEvents
from system_graphical_expiry import fault_recorded_broker, wait_for
from system_kiosk_confinement import user_command
from system_lock_reply import interrupt_plasma_lock_signal
from system_saved_time_lock import temporary_password
from system_product_failures import allow_product_fault
from system_session_expiry import LIMITS, grant, identities, interrupted_usage_reader, set_fixture_grant

GRANT_SECONDS = 180
FAULT_LEAD_SECONDS = 120
LOCK_SECONDS = 15
SAMPLE_SECONDS = 1
MAX_SAMPLE_GAP_SECONDS = 15
LOCK_INPUT_SECONDS = 180
ACTIVITY_INPUT_SECONDS = 90
RECOVERY_SECONDS = 300
RESTART_SECONDS = 60
RELOCK_SECONDS = 5
KWIN = 'org.kde.KWin'


def installed_adapters():
    guest.guard()
    previous_path = sys.path[:]
    sys.path[:0] = ['/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker']
    try:
        from gi.repository import Gio
        from oh_no_parent_control.adapters import LogindSessions, TimerUsage
    finally:
        sys.path[:] = previous_path
    connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    return LogindSessions(connection).pin(timeout_seconds=5), TimerUsage(connection)


def original_desktop(logind, uid, *, locked=False):
    service = guest.plasma_login_service()
    sessions = [session for session in logind.for_user(uid, timeout_seconds=5)
                if not session.remote and session.service == service
                and session.kind == 'wayland' and session.desktop == 'KDE']
    guest.require(len(sessions) == 1 and sessions[0].active and sessions[0].state == 'active'
                  and (locked is None or sessions[0].locked == locked), 'plasma-expiry:fixture-session-state')
    return sessions[0]


def same_desktop(logind, original, *, timeout=5):
    current = logind.get(original.path, timeout_seconds=timeout)
    guest.require(current.uid == original.uid and current.session_id == original.session_id
                  and current.started_monotonic == original.started_monotonic
                  and current.active and current.state == 'active',
                  'plasma-expiry:foreground-session-changed')
    return current


def observe_lock(logind, original, expiry, ready, cancel):
    """Return the first native lock's guest timestamp, or observe the full window."""
    cutoff = expiry + LOCK_SECONDS
    previous = time.monotonic()
    while not cancel.is_set():
        started = time.monotonic()
        current = same_desktop(logind, original)
        observed = time.monotonic()
        guest.require(observed - previous <= MAX_SAMPLE_GAP_SECONDS,
                      'plasma-expiry:timed-lock-sample-gap')
        if current.locked:
            guest.require(ready.is_set(), 'plasma-expiry:observer-started-locked')
            guest.require(observed >= expiry - 2, 'plasma-expiry:lock-before-original-deadline')
            return {'lock_observed_seconds': round(observed - expiry, 3),
                    'timely': observed <= cutoff}
        ready.set()
        if started >= cutoff:
            return {'lock_observed_seconds': None, 'timely': False,
                    'unlocked_observed_seconds': round(observed - expiry, 3)}
        previous = observed
        cancel.wait(min(SAMPLE_SECONDS, max(0, cutoff - observed)))
    return None


@contextmanager
def timed_lock_observer(logind, original, expiry):
    ready, cancel = Event(), Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(observe_lock, logind, original, expiry, ready, cancel)
        def observer_ready():
            if result.done():
                result.result()
                raise guest.GuestError('plasma-expiry:observer-ended-before-fault')
            return ready.is_set()
        try:
            wait_for(observer_ready, 'plasma-expiry:observer-not-ready', timeout=15)
            yield result
        finally:
            cancel.set()


@contextmanager
def stopped_broker(record_identity):
    invocation = guest.run(['systemctl', 'show', guest.BROKER,
                            '--property=InvocationID', '--value'])
    category = 'plasma-expiry:broker'
    identity = guest.runtime_service_mask(guest.BROKER, category=category)
    try:
        fault_recorded_broker(invocation, record_identity, stop=True)
        yield invocation
        guest.runtime_service_mask(guest.BROKER, category=category, identity=identity)
        guest.require(guest.run(['systemctl', 'show', guest.BROKER,
                                 '--property=MainPID', '--value']) == '0',
                      'plasma-expiry:broker-outage-ended-early')
    finally:
        guest.remove_runtime_service_mask(guest.BROKER, identity, category=category)
        guest.activate_broker(restart=False)


def verified_deadline(child, parent):
    expires = grant(child, GRANT_SECONDS)
    extension = account_property(child, LIMITS, 'ActiveExtension')
    started = time.time()
    status = accepted(call(parent, 'GetTimeStatus', '(uu)', (child, 0)))
    ended = time.time()
    guest.require(sum(extension) == expires and status[0] == 0 and status[2] == 0
                  and status[3] == status[1] and status[1] > FAULT_LEAD_SECONDS
                  and expires - int(ended) <= status[1] <= expires - int(started),
                  'plasma-expiry:original-deadline-unverified')
    return time.monotonic() + expires - time.time(), extension


def next_deadline(child, parent):
    """Exchange the last grant for a measured one. Daily time keeps the desktop usable meanwhile."""
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 30)))
    accepted(call(parent, 'RevokeOneTimeGrant', '(u)', (child,)))
    grant(child, 1200)
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 0)))
    return verified_deadline(child, parent)


def record_outcome(record, stage, value):
    encoded = json.dumps(value, sort_keys=True)
    record('onpc.plasma-expiry.' + stage, encoded)
    # A failed assertion still needs to identify the measured outage outcome.
    print('onpc.plasma-expiry.' + stage + ' ' + encoded, flush=True)


def boot_digest():
    return hashlib.sha256(Path('/proc/sys/kernel/random/boot_id').read_bytes()).hexdigest()


def activity_call(operation, deadline):
    remaining = deadline - time.monotonic()
    guest.require(remaining > 0, 'plasma-expiry:activity-input-deadline')
    boot = boot_digest()
    reply = json.loads(guest.run(['/usr/bin/python3', '-I', str(guest.PAYLOAD / 'accessible_ui.py'),
                                  operation, '', boot], timeout=remaining))
    guest.require(reply.get('operation') == operation and reply.get('outcome') == 'passed'
                  and reply.get('boot_sha256') == boot, 'plasma-expiry:activity-response')
    return reply.get('activity')


def start_activity(logind, original, *, binding='overlay-native-'):
    guest.require(not same_desktop(logind, original).locked, 'plasma-expiry:activity-start-locked')
    deadline = time.monotonic() + ACTIVITY_INPUT_SECONDS
    activity_call(binding + 'activity-launch', deadline)
    activity_call(binding + 'opened', deadline)
    activity_call(binding + 'submit', deadline)
    activity = activity_call(binding + 'activity', deadline)
    guest.require(not same_desktop(logind, original).locked
                  and activity['state']['submitted'] == 'ONPC fixture draft',
                  'plasma-expiry:activity-submit-readback')
    return activity


def use_activity(logind, original, activity, deadline, *, binding='overlay-native-'):
    guest.require(not same_desktop(logind, original).locked, 'plasma-expiry:activity-not-usable')
    guest.require(activity_call(binding + 'activity', deadline) == activity,
                  'plasma-expiry:activity-replaced-before-input')
    activity_call(binding + 'resubmit', deadline)
    guest.require(activity_call(binding + 'activity', deadline) == activity
                  and not same_desktop(logind, original).locked,
                  'plasma-expiry:activity-changed-after-input')


def verify_locked_input(enter, stage, logind, original, deadline):
    guest.require(time.monotonic() < deadline and same_desktop(logind, original).locked,
                  'plasma-expiry:protected-input-not-ready')
    enter(stage)
    guest.require(time.monotonic() < deadline and same_desktop(logind, original).locked,
                  'plasma-expiry:protected-input-result')


def lock_for_switch(logind, original):
    guest.require(not same_desktop(logind, original).locked, 'plasma-expiry:switch-already-locked')
    logind.lock(original.session_id, timeout_seconds=5)
    wait_for(lambda: same_desktop(logind, original).locked, 'plasma-expiry:switch-lock', timeout=30)


def running_usage(logind, original):
    session = same_desktop(logind, original)
    return session if session.idle is False and not session.locked else None


def usage_started(session):
    start = session.idle_since_monotonic or session.started_monotonic
    return int(time.time() - time.monotonic() + start / 1_000_000)


def added_usage(usage, original, baseline):
    records = Counter(usage.query_usage(original.uid, timeout_seconds=5))
    guest.require(records >= baseline, 'plasma-expiry:earlier-usage-rewritten')
    return records - baseline


def broker_outage(record, enter, logind, usage, original, accounts, activity):
    child, parent = accounts['child'], accounts['parent']
    other = account_state(accounts['other'])
    active = wait_for(lambda: running_usage(logind, original), 'plasma-expiry:usage-not-open')
    usage_start = usage_started(active)
    baseline = Counter(usage.query_usage(child, timeout_seconds=5))
    expiry, extension = verified_deadline(child, parent)
    with timed_lock_observer(logind, original, expiry) as observer:
        guest.require(expiry - time.monotonic() >= FAULT_LEAD_SECONDS,
                      'plasma-expiry:insufficient-fault-lead')
        faults = []
        with allow_product_fault('child', 'dependency'), stopped_broker(faults.append) as previous_invocation:
            stopped = time.monotonic()
            guest.require(stopped < expiry and len(faults) == 1,
                          'plasma-expiry:broker-not-stopped-before-deadline')
            record_outcome(record, 'broker-stopped', {
                'seconds_before_expiry': round(expiry - stopped, 3), 'identity_pinned': True})
            result = observer.result(timeout=max(0, expiry + LOCK_SECONDS - time.monotonic()) + 10)
            record_outcome(record, 'lock-during-outage', result)
            challenge_deadline = time.monotonic() + LOCK_INPUT_SECONDS
            if result['timely']:
                verify_locked_input(enter, 'plasma-expiry-lock-outage', logind, original, challenge_deadline)
            elif result['lock_observed_seconds'] is None and not same_desktop(logind, original).locked:
                use_activity(logind, original, activity, challenge_deadline)
                record_outcome(record, 'input-during-outage', {'submitted_original_work_after_deadline': True})
            guest.require(account_property(child, LIMITS, 'ActiveExtension') == extension,
                          'plasma-expiry:outage-grant-changed')
    invocation = guest.run(['systemctl', 'show', guest.BROKER,
                            '--property=InvocationID', '--value'])
    status = accepted(call(parent, 'GetTimeStatus', '(uu)', (child, 0)))
    recovered = wait_for(lambda: same_desktop(logind, original).locked,
                         'plasma-expiry:broker-restart-did-not-lock', timeout=LOCK_SECONDS)
    record_outcome(record, 'broker-restarted', {
        'new_invocation': invocation != previous_invocation, 'exhausted': status == [0, 0, 0, 0],
        'native_lock': recovered, 'seconds_after_expiry': round(time.monotonic() - expiry, 3)})
    guest.require(result['timely'], 'plasma-expiry:no-timely-native-lock-during-broker-outage')
    guest.require(invocation != previous_invocation and status == [0, 0, 0, 0]
                  and account_property(child, LIMITS, 'ActiveExtension') == extension
                  and account_state(accounts['other']) == other and recovered,
                  'plasma-expiry:broker-recovery-state')
    verify_locked_input(enter, 'plasma-expiry-lock-restarted', logind, original,
                        min(time.monotonic() + LOCK_INPUT_SECONDS, expiry + RECOVERY_SECONDS))
    recorded = wait_for(lambda: added_usage(usage, original, baseline),
                        'plasma-expiry:usage-not-recorded-after-restart', timeout=LOCK_SECONDS)
    lock_epoch = int(time.time() - time.monotonic() + expiry + result['lock_observed_seconds'])
    guest.require(sum(recorded.values()) == 1, 'plasma-expiry:usage-record-count')
    start, end = next(iter(recorded))
    guest.require(abs(start - usage_start) <= 2 and start < end
                  and lock_epoch - MAX_SAMPLE_GAP_SECONDS <= end <= lock_epoch + 2,
                  'plasma-expiry:usage-record-cutoff')
    record_outcome(record, 'broker-accounting', {'completed_intervals': 1, 'original_lock_cutoff': True})
    return expiry, baseline + recorded


def restore_time(accounts):
    child, parent = accounts['child'], accounts['parent']
    other_parent = pwd.getpwnam('onpc-parent-casey').pw_uid
    station = json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid']
    requested = 600
    with temporary_password(parent) as password, PersistentCaller(station) as caller, TextAgent(caller) as agent:
        caller.send({'kind': 'call', 'method': 'RequestAccess',
                     'signature': '(uuub)', 'args': (child, parent, requested, False)})
        agent.prompt(parent, other_parent)
        agent.authenticate(password)
        _request, outcome = accepted(caller.receive())
    live = account_property(child, LIMITS, 'ActiveExtension')
    status = accepted(call(parent, 'GetTimeStatus', '(uu)', (child, 0)))
    guest.require(outcome == 'approved' and live[1] == requested and 0 < status[1] <= requested,
                  'plasma-expiry:recovery-approval')


def reader_outage(record, enter, logind, original, accounts):
    child, parent = accounts['child'], accounts['parent']
    # Retire the approved recovery grant through the real operation.
    expiry, extension = next_deadline(child, parent)
    query = ('GetTimeStatus', '(uu)', (child, 0))
    unavailable = {'error': guest.BUS + '.Error.BackendFailure'}
    with timed_lock_observer(logind, original, expiry) as observer:
        guest.require(expiry - time.monotonic() >= FAULT_LEAD_SECONDS,
                      'plasma-expiry:reader-insufficient-fault-lead')
        with allow_product_fault('broker', 'backend'), interrupted_usage_reader():
            guest.require(call(parent, *query) == unavailable and time.monotonic() < expiry,
                          'plasma-expiry:reader-not-unavailable-before-expiry')
            record_outcome(record, 'reader-stopped', {
                'seconds_before_expiry': round(expiry - time.monotonic(), 3), 'status_unavailable': True})
            result = observer.result(timeout=max(0, expiry + LOCK_SECONDS - time.monotonic()) + 10)
            record_outcome(record, 'lock-during-reader-outage', result)
            guest.require(result['timely'], 'plasma-expiry:reader-outage-timely-lock')
            verify_locked_input(enter, 'plasma-expiry-reader-lock', logind, original,
                                time.monotonic() + LOCK_INPUT_SECONDS)
            guest.require(call(parent, *query) == unavailable,
                          'plasma-expiry:reader-outage-returned-balance')
    guest.require(accepted(call(parent, *query)) == [0, 0, 0, 0]
                  and account_property(child, LIMITS, 'ActiveExtension') == extension
                  and same_desktop(logind, original).locked,
                  'plasma-expiry:reader-recovery-changed-original-deadline')
    record_outcome(record, 'reader-restored', {'zero_balance': True, 'original_grant_unchanged': True})
    return expiry


def confirmation_retry(record, enter, logind, original, accounts, activity, events):
    child, parent = accounts['child'], accounts['parent']
    deadline = time.monotonic() + ACTIVITY_INPUT_SECONDS
    use_activity(logind, original, activity, deadline)
    expiry, extension = next_deadline(child, parent)
    with timed_lock_observer(logind, original, expiry) as observer:
        started = time.monotonic()
        with allow_product_fault('broker', 'backend'), interrupt_plasma_lock_signal(original):
            guest.require(expiry - time.monotonic() >= FAULT_LEAD_SECONDS,
                          'plasma-expiry:confirmation-fault-lead')

            def unconfirmed():
                return any(row['event'] == 'grant.lock'
                           and row['fields']['operation'] == 'usable-time-end'
                           and row['fields']['outcome'] == 'lock-unconfirmed'
                           for _, row in events.since(started))

            wait_for(unconfirmed, 'plasma-expiry:initial-confirmation-failure-not-observed',
                     timeout=expiry + LOCK_SECONDS - time.monotonic())
            guest.require(not same_desktop(logind, original).locked,
                          'plasma-expiry:confirmation-fault-did-not-hold')
        restored = time.monotonic()
        guest.require(restored < expiry + LOCK_SECONDS,
                      'plasma-expiry:confirmation-fault-release-missed-window')
        result = observer.result(timeout=max(0, expiry + LOCK_SECONDS - restored) + 10)
        record_outcome(record, 'native-confirmation-retry', {
            **result, 'original_confirmation_failed': True,
            'restored_seconds_after_expiry': round(restored - expiry, 3),
        })
        guest.require(result['timely'] and account_property(child, LIMITS, 'ActiveExtension') == extension,
                      'plasma-expiry:confirmation-retry-missed-original-deadline')
    verify_locked_input(enter, 'plasma-expiry-confirmation-retry-lock', logind, original,
                        time.monotonic() + LOCK_INPUT_SECONDS)
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 30)))
    enter('plasma-expiry-confirmation-retry-return')
    use_activity(logind, original, activity, time.monotonic() + ACTIVITY_INPUT_SECONDS)


def reported_lock(original):
    response = json.loads(guest.run(['/usr/bin/busctl', '--system', '--json=short', 'get-property',
                                     'org.freedesktop.login1', original.path,
                                     'org.freedesktop.login1.Session', 'LockedHint']))
    guest.require(response['type'] == 'b' and type(response['data']) is bool,
                  'plasma-expiry:locked-hint-response')
    return response['data']


def write_reported_lock(original, value):
    guest.guard()
    user_command(pwd.getpwuid(original.uid), ['/usr/bin/busctl', '--system', 'call',
                 'org.freedesktop.login1', original.path, 'org.freedesktop.login1.Session',
                 'SetLockedHint', 'b', 'true' if value else 'false'])
    guest.require(reported_lock(original) == value, 'plasma-expiry:locked-hint-write')


def untrusted_report_expiry(record, enter, logind, original, accounts, activity):
    child, parent = accounts['child'], accounts['parent']
    query = ('GetTimeStatus', '(uu)', (child, 0))
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 30)))
    accepted(call(parent, 'RevokeOneTimeGrant', '(u)', (child,)))
    guest.require(not reported_lock(original) and running_usage(logind, original) is not None,
                  'plasma-expiry:untrusted-report-start')
    write_reported_lock(original, True)
    try:
        use_activity(logind, original, activity, time.monotonic() + ACTIVITY_INPUT_SECONDS)
        before = accepted(call(parent, *query))[0]
        def still_charging():
            guest.require(reported_lock(original) and running_usage(logind, original) is not None,
                          'plasma-expiry:untrusted-report-changed-native-state')
            current = accepted(call(parent, *query))[0]
            return current if 0 < current < before else False
        wait_for(still_charging, 'plasma-expiry:untrusted-report-halted-charge', timeout=10)
        record_outcome(record, 'untrusted-report', {'original_work_usable': True, 'daily_charge_continued': True})
        grant(child, 1200)
        accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 0)))
        expiry, extension = verified_deadline(child, parent)
        with timed_lock_observer(logind, original, expiry) as observer:
            guest.require(reported_lock(original) and not same_desktop(logind, original).locked,
                          'plasma-expiry:untrusted-report-confirmed-lock')
            result = observer.result(timeout=max(0, expiry + LOCK_SECONDS - time.monotonic()) + 10)
            record_outcome(record, 'native-lock-with-untrusted-report', result)
            guest.require(result['timely'] and account_property(child, LIMITS, 'ActiveExtension') == extension,
                          'plasma-expiry:untrusted-report-no-original-native-lock')
    finally:
        if not same_desktop(logind, original).locked and reported_lock(original):
            write_reported_lock(original, False)
    verify_locked_input(enter, 'plasma-expiry-untrusted-report-lock', logind, original,
                        time.monotonic() + LOCK_INPUT_SECONDS)
    # The positive allowance makes an erroneous continuing daily charge visible.
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 30)))
    wait_for(lambda: same_desktop(logind, original).idle is True,
             'plasma-expiry:native-lock-did-not-end-use', timeout=LOCK_SECONDS)
    before = accepted(call(parent, *query))[0]
    time.sleep(5)
    guest.require(before > 0 and accepted(call(parent, *query))[0] == before
                  and same_desktop(logind, original).locked, 'plasma-expiry:native-lock-did-not-hold-daily-use')
    record_outcome(record, 'native-lock-holds-use', {'daily_balance_held': True})
    return expiry + RECOVERY_SECONDS


def read_running_balance(parent, query, expires, category):
    read_start = int(time.time())
    daily, running, _, _ = accepted(call(parent, *query))
    read_end = int(time.time())
    guest.require(0 < expires - read_end <= running <= expires - read_start, category)
    return daily, running


def resume_under_reader_outage(record, enter, logind, original, accounts, activity, recovery_deadline):
    child, parent = accounts['child'], accounts['parent']
    query = ('GetTimeStatus', '(uu)', (child, 0))
    unavailable = {'error': guest.BUS + '.Error.BackendFailure'}
    # Verify the same grant on both sides of the authenticated return. The
    # longer resume grant gives entry its own headroom before the fault.
    guest.require(same_desktop(logind, original).locked, 'plasma-expiry:reader-entry-source-unlocked')
    expires = grant(child, 1200)
    extension = account_property(child, LIMITS, 'ActiveExtension')
    _, entry_running = read_running_balance(parent, query, expires, 'plasma-expiry:reader-entry-deadline')
    guest.require(entry_running > FAULT_LEAD_SECONDS and sum(extension) == expires,
                  'plasma-expiry:reader-entry-grant-unverified')
    enter('plasma-expiry-untrusted-report-return')
    use_activity(logind, original, activity, recovery_deadline)
    awake = time.monotonic()
    boot_elapsed = time.clock_gettime(time.CLOCK_BOOTTIME)
    boot = boot_digest()
    daily, running = read_running_balance(parent, query, expires, 'plasma-expiry:suspend-original-deadline')
    guest.require(daily > 0 and running > FAULT_LEAD_SECONDS
                  and account_property(child, LIMITS, 'ActiveExtension') == extension,
                  'plasma-expiry:suspend-original-balance-unverified')
    with allow_product_fault('broker', 'backend'), interrupted_usage_reader():
        guest.require(call(parent, *query) == unavailable,
                      'plasma-expiry:reader-available-after-retained-entry')
        guest.require(not same_desktop(logind, original).locked
                      and account_property(child, LIMITS, 'ActiveExtension') == extension,
                      'plasma-expiry:reader-entry-changed-desktop-or-grant')
        guest.require(expires - time.time() > FAULT_LEAD_SECONDS,
                      'plasma-expiry:suspend-insufficient-headroom')
        record_outcome(record, 'retained-entry-with-reader-outage', {
            'status_unavailable': True, 'original_grant_unchanged': True})
        enter('plasma-expiry-suspend')
        asleep = (time.clock_gettime(time.CLOCK_BOOTTIME) - boot_elapsed
                  - (time.monotonic() - awake))
        guest.require(boot_digest() == boot and asleep >= 40, 'plasma-expiry:suspend-not-observed')
        # Take the first controlled status read after wake before recovery or entry.
        guest.require(call(parent, *query) == unavailable,
                      'plasma-expiry:resume-reader-returned-balance')
        guest.require(account_property(child, LIMITS, 'ActiveExtension') == extension,
                      'plasma-expiry:resume-grant-changed-during-outage')
        same_desktop(logind, original)
        record_outcome(record, 'resume-with-reader-outage', {
            'first_status_unavailable': True, 'asleep_seconds': round(asleep, 3)})
    resumed_daily, resumed_running = read_running_balance(
        parent, query, expires, 'plasma-expiry:resume-original-deadline')
    guest.require(running - resumed_running >= asleep - 2,
                  'plasma-expiry:suspend-did-not-consume-running-grant')
    guest.require(0 <= daily - resumed_daily <= time.monotonic() - awake + 2
                  and account_property(child, LIMITS, 'ActiveExtension') == extension,
                  'plasma-expiry:suspend-charged-daily-use')
    record_outcome(record, 'resume-restored', {
        'daily_seconds_consumed': daily - resumed_daily, 'grant_seconds_consumed': running - resumed_running,
        'original_grant_unchanged': True})
    if same_desktop(logind, original).locked:
        enter('plasma-expiry-suspend-return')
    use_activity(logind, original, activity, time.monotonic() + ACTIVITY_INPUT_SECONDS)


@contextmanager
def pinned_compositor(logind, original):
    """Pin the compositor that can deliver seat input to the original work: its PID and an exit poll."""
    account = pwd.getpwuid(original.uid)
    reply = json.loads(user_command(account, [
        '/usr/bin/busctl', '--user', '--json=short', '--timeout=5s', 'call',
        'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
        'GetConnectionUnixProcessID', 's', 'org.freedesktop.ScreenSaver'], timeout=10))
    guest.require(reply['type'] == 'u' and len(reply['data']) == 1
                  and type(reply['data'][0]) is int and reply['data'][0] > 1,
                  'plasma-expiry:closing-compositor-reply')
    pid = reply['data'][0]
    from oh_no_parent_control.plasma_lock import verified_compositor

    with ExitStack() as owned:
        with verified_compositor(pid, original.uid):
            pin = os.pidfd_open(pid)
            owned.callback(os.close, pin)
            logind.verify_plasma_compositor(original, pid, timeout_seconds=5)
        exited = select.poll()
        exited.register(pin, select.POLLIN)
        guest.require(not exited.poll(0), 'plasma-expiry:closing-compositor-exited-before-logout')
        yield pid, exited


def restart_compositor(logind, original, reported):
    """Restart KWin under the native lock from the child's own account and time the gap without a lock.

    KWin holds the native lock, so the lock ends with it. The bus call does
    what `kwin_wayland --replace` does. Logind's locked report keeps the given
    value while the lock is gone, so nothing signals the loss.
    """
    with pinned_compositor(logind, original) as (previous, exited):
        guest.require(same_desktop(logind, original).locked and reported_lock(original) is reported,
                      'plasma-expiry:compositor-restart-source')
        requested = held = time.monotonic()
        # KWin exits at once, so no reply is awaited.
        user_command(pwd.getpwuid(original.uid), ['/usr/bin/busctl', '--user', '--expect-reply=no', 'call',
                                                  KWIN, '/KWin', KWIN, 'replace'], timeout=30)
        lost = restored = None
        while restored is None:
            sampled = time.monotonic()
            guest.require(sampled < requested + RESTART_SECONDS,
                          'plasma-expiry:compositor-restart-lock-not-' + ('lost' if lost is None else 'restored'))
            # The new lock screen sets the report, so read it before the lock.
            report, locked = reported_lock(original), same_desktop(logind, original).locked
            if lost is not None and locked:
                restored = time.monotonic()
            else:
                guest.require(report is reported, 'plasma-expiry:compositor-restart-report-changed')
                if locked:
                    held = sampled
                elif lost is None:
                    lost = held  # The lock ended after the last sample that still saw it.
                time.sleep(0.02)
        guest.require(exited.poll(0), 'plasma-expiry:compositor-did-not-restart')
    with pinned_compositor(logind, original) as (current, _exited):
        guest.require(current != previous, 'plasma-expiry:compositor-did-not-restart')
    return requested, round(restored - lost, 3)


def compositor_restart(record, enter, logind, original, accounts, events):
    """A child without time stays locked out when the child's own process restarts KWin.

    Under logind's stale locked report the new KWin locks by itself. The child
    can clear that report first. Then only the broker's check at zero notices
    the loss and locks again. KWin takes GTK work such as the fixture with it,
    so new work in the same session proves the input after the return.
    """
    child, parent = accounts['child'], accounts['parent']
    query = ('GetTimeStatus', '(uu)', (child, 0))
    expiry, extension = next_deadline(child, parent)
    with timed_lock_observer(logind, original, expiry) as observer:
        result = observer.result(timeout=max(0, expiry + LOCK_SECONDS - time.monotonic()) + 10)
    record_outcome(record, 'lock-before-compositor-restart', result)
    guest.require(result['timely'] and accepted(call(parent, *query)) == [0, 0, 0, 0],
                  'plasma-expiry:compositor-restart-not-locked-at-zero')
    _requested, gap = restart_compositor(logind, original, True)
    record_outcome(record, 'compositor-restart-under-locked-report', {
        'compositor_replaced': True, 'locked_report_stayed': True, 'native_lock_restored_seconds': gap})
    guest.require(gap <= RELOCK_SECONDS, 'plasma-expiry:compositor-restart-late-lock')
    write_reported_lock(original, False)
    requested, gap = restart_compositor(logind, original, False)
    record_outcome(record, 'compositor-restart-after-cleared-report', {
        'compositor_replaced': True, 'native_lock_restored_seconds': gap})
    guest.require(gap <= RELOCK_SECONDS, 'plasma-expiry:compositor-restart-late-broker-lock')

    def enforced():
        """The broker noticed the loss by itself and then confirmed a native lock."""
        rows = [row for _, row in events.since(requested)]
        noticed = next((index for index, row in enumerate(rows) if row['event'] == 'core.zero-time-unlock'), None)
        return noticed is not None and any(
            row['event'] == 'grant.lock' and row['fields']['operation'] == 'usable-time-end'
            and row['fields']['outcome'] == 'locked' for row in rows[noticed:])

    wait_for(enforced, 'plasma-expiry:compositor-restart-loss-not-enforced', timeout=LOCK_SECONDS)
    record_outcome(record, 'broker-after-compositor-restart', {'noticed_loss': True, 'confirmed_native_lock': True})
    guest.require(accepted(call(parent, *query)) == [0, 0, 0, 0]
                  and account_property(child, LIMITS, 'ActiveExtension') == extension,
                  'plasma-expiry:compositor-restart-changed-time')
    verify_locked_input(enter, 'plasma-expiry-compositor-restart-lock', logind, original,
                        time.monotonic() + LOCK_INPUT_SECONDS)
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 30)))
    enter('plasma-expiry-compositor-restart-return')
    activity = start_activity(logind, original)
    use_activity(logind, original, activity, time.monotonic() + ACTIVITY_INPUT_SECONDS)
    record_outcome(record, 'input-after-compositor-restart', {'same_session': True, 'new_work_usable': True})


@contextmanager
def held_closing(original):
    """Keep a child process in the session scope so logind retains it as closing after sign-out."""
    account = pwd.getpwuid(original.uid)
    group = guest.run(['systemctl', 'show', f'session-{original.session_id}.scope',
                       '--property=ControlGroup', '--value'])
    guest.require(group.startswith(f'/user.slice/user-{original.uid}.slice/session-'),
                  'plasma-expiry:closing-holder-scope')
    holder = subprocess.Popen(['/usr/bin/sleep', 'infinity'], user=account.pw_uid,
                              group=account.pw_gid, extra_groups=[], start_new_session=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
    try:
        Path('/sys/fs/cgroup', group.lstrip('/'), 'cgroup.procs').write_text(str(holder.pid))
        guest.require(Path(f'/proc/{holder.pid}/cgroup').read_text() == f'0::{group}\n',
                      'plasma-expiry:closing-holder-outside-session')
        yield
    finally:
        holder.kill()
        holder.wait(timeout=10)


def observe_closing(logind, original, compositor, ready, cancel):
    expires = time.monotonic() + 60
    previous = time.time()
    while not cancel.is_set() and time.monotonic() < expires:
        started = time.time()
        current = logind.find(original.path, timeout_seconds=2)
        completed = time.time()
        guest.require(current is not None, 'plasma-expiry:session-gone-before-closing-observation')
        guest.require(current.uid == original.uid and current.session_id == original.session_id
                      and current.started_monotonic == original.started_monotonic,
                      'plasma-expiry:closing-session-replaced')
        if current.state == 'closing':
            guest.require(ready.is_set(), 'plasma-expiry:closing-before-observer-ready')
            guest.require(0 <= completed - previous <= 2, 'plasma-expiry:closing-sample-gap')
            # The exited compositor is the input cutoff; logind keeps a closing
            # session on the seat until SDDM's greeter takes it over.
            guest.require(compositor.poll(0), 'plasma-expiry:closing-compositor-still-running')

            def seat_released():
                released = logind.find(original.path, timeout_seconds=2)
                return released is None or not released.active
            wait_for(seat_released, 'plasma-expiry:closing-seat-not-released', timeout=LOCK_SECONDS)
            return int(previous), int(completed)
        if current.state == 'active' and current.active and not current.locked:
            ready.set()
        previous = started
        cancel.wait(0.125)
    raise guest.GuestError('plasma-expiry:closing-observation-timeout')


def logout_during_reader_outage(record, logind, usage, original, events):
    active = wait_for(lambda: running_usage(logind, original), 'plasma-expiry:logout-use-not-open')
    usage_start = usage_started(active)
    baseline = Counter(usage.query_usage(original.uid, timeout_seconds=5))
    ready, cancel = Event(), Event()
    with (pinned_compositor(logind, original) as (_pid, compositor), held_closing(original),
          allow_product_fault('broker', 'backend'), interrupted_usage_reader()):
        with ThreadPoolExecutor(max_workers=1) as executor:
            closing = executor.submit(observe_closing, logind, original, compositor, ready, cancel)
            try:
                guest.require(ready.wait(5), 'plasma-expiry:closing-observer-not-ready')
                initiated = time.monotonic()
                user_command(pwd.getpwuid(original.uid), ['/usr/bin/busctl', '--user', 'call',
                             'org.kde.Shutdown', '/Shutdown', 'org.kde.Shutdown', 'logout'], timeout=30)
                earlier, later = closing.result(timeout=60)
                record_outcome(record, 'closing', {
                    'input_seat_released': True, 'original_compositor_exited': True,
                    'observed_while_closing': True,
                })
                wait_for(lambda: any(row['event'] == 'core.counted-use' and
                                     row['fields']['stage'] == 'record' and row['fields']['outcome'] == 'failed'
                                     for _, row in events.since(initiated)),
                         'plasma-expiry:closing-record-interruption-unverified', timeout=15)
                # The broker dates the sign-out when its own pass sees it, which can
                # be the whole second after this observation. Keep the reader away
                # beyond that, so an end moved by a later retry stays outside.
                time.sleep(max(0, later + 3 - time.time()))
            finally:
                cancel.set()
    recorded = wait_for(lambda: added_usage(usage, original, baseline),
                        'plasma-expiry:closing-usage-retry-missing', timeout=30)
    guest.require(sum(recorded.values()) == 1, 'plasma-expiry:closing-usage-interval-count')
    start, end = next(iter(recorded))
    guest.require(abs(start - usage_start) <= 2 and start < end and earlier <= end <= later + 1,
                  'plasma-expiry:closing-usage-beyond-cutoff')
    record_outcome(record, 'closing-accounting', {'completed_intervals': 1, 'ended_at_closing': True})
    return baseline + recorded


def verify_plasma_expiry_recovery(record, enter, *, focus=None):
    """Exercise an installed native expiry deadline across owned interruptions."""
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    settings = json.loads(accepted(call(parent, 'GetPreferences', '(u)', (child,)))[0])
    original_grant = account_property(child, LIMITS, 'ActiveExtension')
    guest.require(not settings['parent_control_enabled'] and original_grant == [0, 0],
                  'plasma-expiry:expected-clean-fixture-limits')
    try:
        accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 0)))
        grant(child, 1200)
        guest.require(account_property(child, LIMITS, 'DailyLimit') == 0,
                      'plasma-expiry:expected-grant-only-fixture')
        enter('plasma-expiry-child-initial')
        logind, usage = installed_adapters()
        original = original_desktop(logind, child)
        activity = start_activity(logind, original)
        lock_for_switch(logind, original)
        enter('plasma-expiry-peer-initial')
        peer = original_desktop(logind, accounts['other'])
        guest.require(account_property(peer.uid, LIMITS, 'LimitType') == 0, 'plasma-expiry:peer-has-limits')
        peer_activity = start_activity(logind, peer, binding='native-')
        lock_for_switch(logind, peer)
        enter('plasma-expiry-child-retained')
        if focus == 'confirmation-retry':
            confirmation_retry(record, enter, logind, original, accounts, activity,
                               BrokerEvents(accepted(call(parent, 'GetStartupTimings'))[0]))
        else:
            use_activity(logind, original, activity, time.monotonic() + ACTIVITY_INPUT_SECONDS)
            expiry, recorded = broker_outage(record, enter, logind, usage, original, accounts, activity)
            restore_time(accounts)
            guest.require(not added_usage(usage, original, recorded), 'plasma-expiry:usage-record-replayed')
            enter('plasma-expiry-child-recovered')
            use_activity(logind, original, activity, expiry + RECOVERY_SECONDS)
        if focus is None:
            # The broker's bounded log drops its start record while the later stages
            # run. They share this reader, aligned soon after the broker's restart.
            events = BrokerEvents(accepted(call(parent, 'GetStartupTimings'))[0])
            expiry = reader_outage(record, enter, logind, original, accounts)
            restore_time(accounts)
            enter('plasma-expiry-reader-return')
            use_activity(logind, original, activity, expiry + RECOVERY_SECONDS)
            recovery_deadline = untrusted_report_expiry(record, enter, logind, original, accounts, activity)
            resume_under_reader_outage(record, enter, logind, original, accounts, activity, recovery_deadline)
            confirmation_retry(record, enter, logind, original, accounts, activity, events)
            compositor_restart(record, enter, logind, original, accounts, events)
            recorded = logout_during_reader_outage(record, logind, usage, original, events)
        else:
            lock_for_switch(logind, original)
        enter('plasma-expiry-peer-final')
        use_activity(logind, peer, peer_activity, time.monotonic() + ACTIVITY_INPUT_SECONDS,
                     binding='native-')
        if focus is None:
            guest.require(not added_usage(usage, original, recorded), 'plasma-expiry:closing-usage-replayed')
    finally:
        try:
            try:
                accepted(call(parent, 'RevokeOneTimeGrant', '(u)', (child,)))
            finally:
                accepted(call(parent, 'SetParentControl', '(ubu)',
                              (child, False, settings['daily_time_limit_minutes'])))
        finally:
            set_fixture_grant(child, original_grant)


if __name__ == '__main__':
    guest.require(sys.argv[1:] == ['locked-input-ready'], 'plasma-expiry:arguments')
    accounts = identities()
    logind, _usage = installed_adapters()
    session = original_desktop(logind, accounts['child'], locked=True)
    digest = hashlib.sha256(f'{session.session_id}:{session.started_monotonic}'.encode()).hexdigest()
    print(json.dumps({'ready': True, 'boot_sha256': boot_digest(), 'session_sha256': digest}, sort_keys=True))
