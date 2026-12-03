"""Observe installed kiosk pause and SSH admission against real logind and Malcontent."""

from configparser import ConfigParser
from contextlib import contextmanager
from datetime import datetime
import json
import math
import os
from pathlib import Path
import pwd
import signal
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

from gi.repository import Gio, GLib

import system_guest as guest
from system_assertions import accepted, account_property, call, session_limits, validation_stage
from system_caller import FixturePassword, PersistentCaller, SessionCaller, TextAgent, pinned_process_subject
from system_extension_monitor import Shell
from system_graphical_expiry import TIMER_UNIT, child_session, wait_for
from system_product_failures import allow_product_fault
from system_removal import grant_record
from system_session_expiry import (LIMITS, grant, identities, installed_manager,
                                  pam_password_status)
from system_usage_checkpoint import (TIMER, Trace, bus_identity, covered, is_call,
                                     is_reply, merge, shell_senders, values)


LOGIN = 'org.freedesktop.login1'
SESSION = LOGIN + '.Session'
PROPERTIES = 'org.freedesktop.DBus.Properties'
ACCOUNTS = 'org.freedesktop.Accounts'
ALLOWANCE_MINUTES = 120
APPROVED_SECONDS = 1800
AWAY_SECONDS = 8
LOCK_TIMEOUT_SECONDS = 5
TRANSFER_MARGIN_SECONDS = 5
VT = '6'
BUSY = guest.BUS + '.Error.Busy'
RECOVERY_PENDING = guest.BUS + '.Error.RecoveryPending'
BACKEND_FAILURE = guest.BUS + '.Error.BackendFailure'
STALE = guest.BUS + '.Error.Stale'
TIMER_CHILD = TIMER + '.Child'
TIMER_PATH = '/org/freedesktop/MalcontentTimer1'


def prepare():
    guest.guard()
    accounts = identities()
    child = accounts['child']
    account, _ = installed_manager()._account(child)
    guest.require(child_session(child) is None and not account_property(
        child, ACCOUNTS + '.User', 'AutomaticLogin'), 'pause-capture:child-desktop-already-prepared')
    accepted(call(accounts['parent'], 'SetParentControl', '(ubu)', (child, True, ALLOWANCE_MINUTES)))
    accepted(call(accounts['parent'], 'RevokeOneTimeGrant', '(u)', (child,)))
    guest.require(session_limits(child) == (2, ALLOWANCE_MINUTES * 60, [0, 0]),
                  'pause-capture:daily-limit-fixture')
    guest.run(['busctl', '--system', 'call', ACCOUNTS, f'/org/freedesktop/Accounts/User{account.pw_uid}',
               ACCOUNTS + '.User', 'SetAutomaticLogin', 'b', 'true'])
    guest.require(account_property(child, ACCOUNTS + '.User', 'AutomaticLogin') is True,
                  'pause-capture:autologin-not-prepared')


def session_properties(session, *names, category='pause-capture:session-properties'):
    return guest.parse_properties(guest.run(['loginctl', 'show-session', session,
        *(f'--property={name}' for name in names)], timeout=10), names,
        category=category)


def child_usage(reader):
    reader.send({'kind': 'timer-self-usage'})
    return accepted(reader.receive(), category='pause-capture:cannot-read-child-usage')


def daily_remaining(records, epoch):
    day = datetime.fromtimestamp(epoch).replace(hour=0, minute=0, second=0, microsecond=0)
    start_today = int(day.timestamp())
    intervals = [(max(start, start_today), min(end, epoch)) for start, end in records
                 if max(start, start_today) < min(end, epoch)]
    return max(0, ALLOWANCE_MINUTES * 60 - covered(intervals))


def decode_grant_status(reply, *, category='pause-capture:grant-status-unavailable'):
    status = accepted(reply, category=category)
    previous_path = sys.path[:]
    sys.path.insert(0, '/usr/lib/oh-no-parent-control')
    try:
        from common.oh_no_parent_control_ui.grant_client import GrantStatus
    finally:
        sys.path[:] = previous_path
    guest.require(len(status) == len(GrantStatus._fields), 'pause-capture:invalid-grant-status')
    return GrantStatus(*status)


def grant_status(kiosk, child):
    return decode_grant_status(kiosk.call('GetGrantStatus', '(uu)', (child, 0)))


def approve(kiosk, accounts):
    parent, child = accounts['parent'], accounts['child']
    password = FixturePassword()
    password.install(parent)
    with TextAgent(kiosk) as agent:
        kiosk.send({'kind': 'call', 'method': 'RequestAccess', 'signature': '(uuub)',
                    'args': (child, parent, APPROVED_SECONDS, False)})
        agent.prompt(parent, pwd.getpwnam('onpc-parent-casey').pw_uid)
        agent.authenticate(password)
        result = accepted(kiosk.receive(), category='pause-capture:initial-approval-failed')
    guest.require(result[1] == 'approved', 'pause-capture:initial-approval-not-committed')


def service_owners(reader):
    child_usage(reader)  # Malcontent's timer exits when idle; start it first.
    system = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    return tuple(bus_identity(system, 'GetNameOwner', name) for name in (guest.BUS, LOGIN, TIMER))


def extension_writes(rows, broker, child):
    return [row for row in rows if is_call(row, broker, PROPERTIES, 'Set', destination=ACCOUNTS)
            and row['path'] == f'/org/freedesktop/Accounts/User{child}'
            and values(row, '(ssv)')[:2] == (LIMITS, 'ActiveExtension')]


def pause_trace(kiosk, child, revision, session_path, owners, other_readers):
    broker, logind, timer = owners
    # Match only the work of this pause. Observe public traffic without
    # intercepting requests, modifying the daemon, or supplying a timer reply.
    rules = (f"sender='{broker}'", f"sender='{logind}'",
             f"type='method_call',sender='{kiosk.name}',member='PauseGrant'")
    with Trace(extra_rules=rules) as trace:
        result = kiosk.call('PauseGrant', '(ut)', (child, revision))
        request = trace.until(lambda row: is_call(
            row, kiosk.name, guest.BUS, 'PauseGrant', destination=guest.BUS))
        guest.require(request is not None and values(request, '(ut)') == (child, revision),
                      'pause-capture:missing-pause-request')
        reply = trace.reply(request, broker)
        guest.require(reply is not None, 'pause-capture:missing-pause-reply')
        rows = trace.rows[trace.rows.index(request) + 1:trace.rows.index(reply)]

    def exchanges(calls, owner):
        for request in calls:
            response = next((row for row in rows if is_reply(row, request, owner)), None)
            if response is not None and response['kind'] == 2:
                yield request, response

    def broker_logind(row, member):
        return is_call(row, broker, LOGIN + '.Manager', member, destination=LOGIN)

    locks = [row for row in rows if broker_logind(row, 'LockSession')]
    locked_reads = [reply for _, reply in exchanges(
        (row for row in rows if is_call(row, broker, PROPERTIES, 'GetAll', destination=LOGIN)
         and row['path'] == session_path), logind) if values(reply, '(a{sv})')[0]['LockedHint']]
    queries = [(query, reply, values(reply, '(a(tt))')[0])
               for query, reply in exchanges(
        (row for row in rows if row['sender'] not in other_readers and row['destination'] in (TIMER, timer)
         and row['kind'] == 1 and row['interface'] == TIMER + '.Parent' and row['member'] == 'QueryUsage'
         and values(row, '(uss)') == (child, 'login-session', '')), timer)]
    session_checks = [row for row in rows if broker_logind(row, 'ListSessions')]
    return result, locks, locked_reads, queries, extension_writes(rows, broker, child), session_checks


def check_locked_pause(kiosk, child, session, path, owners, other_readers, record, checkpoint):
    """Pause a grant while the child's desktop is already locked and not counting."""
    before = grant_status(kiosk, child)
    source = account_property(child, LIMITS, 'ActiveExtension')
    fixed = grant_record(child)[0]['fixed']
    ceiling = fixed['credit_seconds']
    guest.require(type(ceiling) is int and ceiling > 0 and before.running_mode == 'fixed'
                  and not before.counting and before.running_end_epoch_seconds == sum(source),
                  'pause-capture:running-fixed-fixture')
    result, locks, locked_reads, queries, writes, session_checks = pause_trace(
        kiosk, child, before.revision, path, owners, other_readers)
    accepted(result, category='pause-capture:already-locked-pause-did-not-succeed')
    # One read decides that this pause needs no sign-out. The next captures the
    # completed usage that the saved balance is worked out from.
    guest.require(not locks and locked_reads and len(queries) == 2
                  and queries[0][1]['monotonic'] < queries[1][0]['monotonic'],
                  'pause-capture:already-locked-session-required-another-lock-or-usage-poll')
    _, usage_reply, completed = queries[1]
    first, last = checkpoint
    guest.require(any(start <= first and last <= end for start, end in merge(completed))
                  and last < int(usage_reply['wall']) - LOCK_TIMEOUT_SECONDS,
                  'pause-capture:ordinary-switch-checkpoint-was-missing-or-too-fresh')
    guest.require(len(writes) == 1 and usage_reply['monotonic'] < writes[0]['monotonic'],
                  'pause-capture:grant-shortened-before-completed-usage')
    shortened = account_property(child, LIMITS, 'ActiveExtension')
    boundary = sum(shortened)
    capture_check = next((row for row in session_checks
                          if usage_reply['monotonic'] < row['monotonic'] < writes[0]['monotonic']), None)
    captured_second = boundary - TRANSFER_MARGIN_SECONDS
    guest.require(shortened[0] == source[0] and values(writes[0], '(ssv)')[2] == tuple(shortened)
                  and capture_check is not None
                  and int(usage_reply['wall']) <= captured_second <= int(capture_check['wall']),
                  'pause-capture:grant-boundary-not-set-after-usage-observation')
    after = grant_status(kiosk, child)
    elapsed_daily = daily_remaining(completed, captured_second)
    expected = min(ceiling, sum(source) - boundary - elapsed_daily)
    guest.require(expected > 0 and after.revision > before.revision
                  and after.daily_remaining_seconds == elapsed_daily
                  and after.running_beyond_daily_seconds == 0
                  and after.grant_remaining_seconds == after.saved_seconds == before.saved_seconds + expected
                  and after.running_mode == 'none' and after.running_end_epoch_seconds == 0,
                  'pause-capture:saved-balance-does-not-match-completed-usage')
    guest.require(session_properties(session, 'Active', 'LockedHint') ==
                  {'Active': 'no', 'LockedHint': 'yes'}, 'pause-capture:child-desktop-not-locked')
    record('onpc.pause-capture.already-locked-with-ssh', 'passed')
    return after


def pause_switched_away(kiosk, accounts, path, reader, away, record):
    """GNOME keeps counting after a raw switch, so the pause signs the child out."""
    child = accounts['child']
    away_start, away_end, prior = away
    before = grant_status(kiosk, child)
    source = account_property(child, LIMITS, 'ActiveExtension')
    stored, digest = grant_record(child)
    guest.require(before.counting and before.daily_remaining_seconds > 0
                  and before.running_mode == 'fixed' and before.running_end_epoch_seconds == sum(source),
                  'pause-capture:raw-switch-not-counting-with-waiting-grant')
    guest.require(kiosk.call('PauseGrant', '(ut)', (child, before.revision)) == {'error': STALE}
                  and account_property(child, LIMITS, 'ActiveExtension') == source
                  and grant_record(child)[1] == digest,
                  'pause-capture:counting-desktop-allowed-a-pause-without-sign-out')

    broker, *_ = service_owners(reader)
    password = FixturePassword()
    password.install(child)

    def session_action(member):
        return lambda row: (row['kind'] == 1 and row['sender'] == broker and row['path'] == path
                            and row['interface'] == SESSION and row['member'] == member)

    with TextAgent(kiosk) as agent:
        kiosk.send({'kind': 'call', 'method': 'PauseAllowance', 'signature': '(u)', 'args': (child,)})
        agent.prompt(child, accounts['parent'])
        with Trace(extra_rules=(f"sender='{broker}'",)) as trace:
            agent.authenticate(password)
            result = accepted(kiosk.receive(), category='pause-capture:raw-switch-pause-did-not-succeed')
            ended = trace.until(session_action('Kill'))
            locked = trace.until(session_action('Lock'))
            writes = extension_writes(trace.rows, broker, child)
    guest.require(result == [True] and ended is not None and locked is not None and len(writes) == 1
                  and writes[0]['monotonic'] < locked['monotonic'] < ended['monotonic'],
                  'pause-capture:grant-not-saved-before-sign-out')
    wait_for(lambda: child_session(child) is None, 'pause-capture:child-not-signed-out', timeout=30)

    completed = child_usage(reader)
    guest.require(any(start <= away_start and end >= away_end for start, end in merge(completed)),
                  'pause-capture:completed-usage-missed-switched-away-time')
    shortened = values(writes[0], '(ssv)')[2]
    boundary = sum(shortened)
    daily = daily_remaining(completed, boundary)
    expected = min(stored['fixed']['credit_seconds'], sum(source) - boundary - daily)
    after = grant_status(kiosk, child)
    record('onpc.pause-capture.raw-switch-seconds', json.dumps({
        'saved': after.saved_seconds, 'expected': expected, 'daily': after.daily_remaining_seconds}))
    # Logind and Malcontent each round the open stretch to whole seconds.
    guest.require(shortened[0] == source[0] and expected > 0 and abs(after.saved_seconds - expected) <= 2
                  and after.daily_remaining_seconds == daily_remaining(completed, after.evaluated_at_epoch_seconds)
                  and not after.counting and after.running_beyond_daily_seconds == 0
                  and after.grant_remaining_seconds == after.saved_seconds
                  and after.running_mode == 'none' and after.running_end_epoch_seconds == 0,
                  'pause-capture:saved-balance-does-not-match-completed-usage')
    guest.require(daily_remaining(prior, boundary) - daily >= away_end - away_start,
                  'pause-capture:saved-balance-does-not-distinguish-switched-away-usage')
    record('onpc.pause-capture.raw-switch', 'pause-grant-refused; grant-saved; signed-out')
    return after


def switch_to_greeter(child, session, reader, record):
    prior = {end for _, end in child_usage(reader)}
    guest.require(session_properties(session, 'User', 'Active', 'LockedHint') ==
                  {'User': str(child), 'Active': 'yes', 'LockedHint': 'no'},
                  'pause-capture:ordinary-switch-source-not-ready')
    locking_at = int(time.time())
    command = ['/usr/bin/python3', '-I', str(guest.PAYLOAD / 'session-control')]
    result = json.loads(guest.run([*command, 'child-switch-user'], timeout=185))
    guest.require(result.get('outcome') == 'passed' and result.get('destination') == 'greeter'
                  and result.get('source_retained') is True,
                  'pause-capture:ordinary-switch-did-not-show-greeter')
    wait_for(lambda: session_properties(session, 'User', 'Active', 'LockedHint') ==
             {'User': str(child), 'Active': 'no', 'LockedHint': 'yes'},
             'pause-capture:ordinary-switch-did-not-lock-and-retain-child', timeout=15)

    def completed():
        return next(((start, end) for start, end in child_usage(reader)
                     if locking_at - 1 <= end <= int(time.time()) and end not in prior), None)

    checkpoint = wait_for(completed, 'pause-capture:ordinary-switch-did-not-complete-usage', timeout=30)
    record('onpc.pause-capture.ordinary-switch', 'retained-lock-and-completed-usage')
    return checkpoint


@contextmanager
def timer_unavailable():
    """Keep Malcontent's timer service stopped and unable to start."""
    activation = ConfigParser()
    activation.read(f'/usr/share/dbus-1/system-services/{TIMER}.service')
    guest.require(activation.get('D-BUS Service', 'SystemdService', fallback=None) == TIMER_UNIT,
                  'pause-capture:unexpected-timer-activation-unit')
    with allow_product_fault('broker', 'backend'):
        mask = guest.runtime_service_mask(TIMER_UNIT, category='pause-capture:timer-fault')
        try:
            guest.run(['systemctl', 'stop', TIMER_UNIT])
            properties = guest.parse_properties(guest.run(['systemctl', 'show', TIMER_UNIT,
                '-p', 'ActiveState', '-p', 'MainPID']), ('ActiveState', 'MainPID'),
                category='pause-capture:timer-state')
            guest.require(properties['ActiveState'] in ('inactive', 'failed') and
                          properties['MainPID'] == '0', 'pause-capture:timer-not-stopped')
            yield
        finally:
            guest.remove_runtime_service_mask(TIMER_UNIT, mask, category='pause-capture:timer-fault')
            guest.run(['systemctl', 'start', TIMER_UNIT], timeout=30)


def check_capture_failure(kiosk, child, record):
    before = grant_status(kiosk, child)
    source = account_property(child, LIMITS, 'ActiveExtension')
    stored = grant_record(child)[1]
    guest.require(before.running_mode == 'fixed' and before.running_end_epoch_seconds == sum(source)
                  and before.saved_seconds == 0
                  and sum(source) - time.time() >= 300, 'pause-capture:failure-source-not-live')

    with timer_unavailable():
        reply = kiosk.call('PauseGrant', '(ut)', (child, before.revision))
        guest.require(reply == {'error': BACKEND_FAILURE},
                      'pause-capture:unavailable-usage-did-not-refuse-pause')
        guest.require(account_property(child, LIMITS, 'ActiveExtension') == source
                      and grant_record(child)[1] == stored,
                      'pause-capture:failed-capture-changed-source-or-saved-record')

    after = grant_status(kiosk, child)
    guest.require(after.revision == before.revision and after.saved_seconds == 0
                  and after.running_mode == before.running_mode
                  and after.running_end_epoch_seconds == before.running_end_epoch_seconds
                  and after.running_end_epoch_seconds > after.evaluated_at_epoch_seconds,
                  'pause-capture:failed-capture-lost-fixed-source')
    record('onpc.pause-capture.failed-capture', 'native-tuple-and-fixed-record-unchanged; no-saved-time')


def desktop_ui(operation, *arguments, result):
    """Run one operation of the staged adapter in the child's own session."""
    adapter = guest.PAYLOAD / 'accessible_ui.py'
    guest.require(adapter.is_file(), 'pause-capture:ui-adapter-not-staged')
    boot = guest.sha(Path('/proc/sys/kernel/random/boot_id'))
    try:
        reply = json.loads(guest.run(['/usr/bin/python3', '-I', str(adapter), operation, '', boot,
                                      *arguments], timeout=65))
    except guest.CommandError as error:
        raise guest.GuestError(f'pause-capture:{operation}-unavailable') from error
    guest.require(reply.get('operation') == operation and reply.get('outcome') == 'passed',
                  f'pause-capture:{operation}-result')
    return reply.get(result)


def check_status_unknown(reader, record):
    """Without Malcontent's timer the card offers Try again, which works once it is back."""
    def card(operation, *, bound=True):
        binding = ('--overlay-request', json.dumps(['child', 'parent', APPROVED_SECONDS, False])) if bound else ()
        return desktop_ui(operation, *binding, result='saved_time')

    card('child-command-launch')
    card('request-overlay-riley-ready', bound=False)
    card('overlay-saved-tab-approved')
    guest.require(card('overlay-saved-read')['state'] == 'ready', 'pause-capture:status-not-ready')

    broker, *_ = service_owners(reader)

    def status_call(row):
        return row['kind'] == 1 and row['interface'] == guest.BUS and row['member'] == 'GetGrantStatus'

    def refused(row):
        return (row['kind'] == 3 and row['sender'] == broker and row['error_name'] == BACKEND_FAILURE
                and any(status_call(call) and is_reply(row, call, broker) for call in trace.rows))

    rules = (f"sender='{broker}'", f"interface='{guest.BUS}',member='GetGrantStatus'")
    with Trace(extra_rules=rules) as trace:
        with allow_product_fault('child', 'backend'), timer_unavailable():
            first = trace.until(refused, timeout=45)
            guest.require(first is not None, 'pause-capture:status-read-not-refused')
            unknown = card('overlay-saved-read')
            guest.require(unknown['state'] == 'unavailable' and unknown['remaining_seconds'] is None
                          and [name for name, offered in unknown['actions'].items() if offered] == ['retry'],
                          'pause-capture:unknown-status-without-try-again')
            # The card also reads again by itself every 30 seconds. Restore the
            # timer right after such a read, so the next read is Try again's.
            automatic = trace.until(refused, timeout=45, start=len(trace.rows))
            guest.require(automatic is not None, 'pause-capture:status-not-read-again')
        recovered = card('overlay-saved-retry')['time']
        retried = trace.until(status_call, start=trace.rows.index(automatic))
    guest.require(recovered['state'] == 'ready' and recovered['remaining_seconds'] > 0
                  and recovered['actions']['pause'] and retried is not None
                  and retried['monotonic'] - automatic['monotonic'] < 28,
                  'pause-capture:try-again-did-not-recover-status')
    card('overlay-request-cancel')
    record('onpc.pause-capture.status-unknown', 'unavailable; try-again-offered; recovered')


def check_entry(kiosk, accounts, record):
    """Run the installed GDM checks for a locked desktop with a grant saved.

    Unlocking and signing in use the same two PAM steps. A station pause is the
    change in progress, and the wrong password reaches the first step only.
    """
    child = accounts['child']
    password = FixturePassword()
    password.install(child)

    def state():
        return account_property(child, LIMITS, 'ActiveExtension'), grant_record(child)[1]

    before, unchanged = grant_status(kiosk, child), state()
    guest.require(before.saved_seconds > 0 and before.daily_remaining_seconds > 0
                  and before.running_mode == 'none' and not before.counting,
                  'session-entry:saved-grant-fixture')
    guest.require(pam_password_status(child, FixturePassword()) != 0 and state() == unchanged,
                  'session-entry:wrong-password-changed-saved-grant')
    guest.require(pam_password_status(child, password) == 0 and state() == unchanged,
                  'session-entry:authentication-refused-or-started-grant')
    guest.require(pam_password_status(child, password, account_only=True) == 0,
                  'session-entry:entry-refused')
    started, running = grant_status(kiosk, child), state()
    issued, duration = running[0]
    guest.require(started.saved_seconds == 0 and started.running_mode == 'fixed'
                  and started.running_end_epoch_seconds == issued + duration
                  and duration == before.daily_remaining_seconds + before.saved_seconds,
                  'session-entry:saved-grant-not-started-in-full')
    guest.require(pam_password_status(child, password, account_only=True) == 0 and state() == running,
                  'session-entry:second-entry-changed-running-grant')

    kiosk.send({'kind': 'call', 'method': 'PauseGrant', 'signature': '(ut)',
                'args': (child, started.revision)})
    wait_for(lambda: grant_record(child)[0]['intent'] is not None,
             'session-entry:pause-not-in-progress', timeout=20)
    status, settled = pam_password_status(child, password), grant_record(child)[0]
    accepted(kiosk.receive(), category='session-entry:pause-did-not-succeed')
    guest.require(status == 0 and settled['intent'] is None and settled['saved'] is not None,
                  'session-entry:authentication-did-not-wait-for-pause')

    # One minute of allowance is already used, so only the saved grant is left.
    accepted(call(accounts['parent'], 'SetParentControl', '(ubu)', (child, True, 1)),
             category='session-entry:cannot-use-up-daily-allowance')
    exhausted, unchanged = grant_status(kiosk, child), state()
    guest.require(exhausted.daily_remaining_seconds == 0 and exhausted.saved_seconds > 0,
                  'session-entry:used-up-allowance-fixture')
    refused = (pam_password_status(child, password), pam_password_status(child, password, account_only=True))
    record('onpc.session-entry.used-up-status', json.dumps(refused))
    guest.require(refused[0] == 13 and refused[1] != 0 and state() == unchanged
                  and grant_status(kiosk, child).saved_seconds == exhausted.saved_seconds,
                  'session-entry:used-up-allowance-admitted-or-changed-saved-grant')
    record('onpc.session-entry', 'wrong-password-unchanged; started-once; waited-for-pause; used-up-refused')
    return exhausted


def check_native_conflict(kiosk, child, paused, start_native, record, label):
    stored = grant_record(child)[1]
    guest.require(paused.running_beyond_daily_seconds == 0 and paused.saved_seconds > 0
                  and paused.running_mode == 'none' and paused.running_end_epoch_seconds == 0,
                  'pause-capture:native-conflict-start-not-paused')
    native = start_native()
    guest.require(sum(native) > time.time() and native[1] > 0
                  and account_property(child, LIMITS, 'ActiveExtension') == native,
                  'pause-capture:native-conflict-not-live')

    # This status read independently observes the new tuple and queues recovery.
    # A settled response to this read would publish the conflicting state.
    requested = 60
    reply = kiosk.call('GetGrantStatus', '(uu)', (child, requested))
    guest.require(reply == {'error': RECOVERY_PENDING},
                  'pause-capture:broker-published-settled-status-during-conflict')

    def settled():
        reply = kiosk.call('GetGrantStatus', '(uu)', (child, requested))
        if reply.get('error') in (BUSY, RECOVERY_PENDING):
            return None
        return decode_grant_status(reply, category='pause-capture:native-conflict-recovery-status')

    after = wait_for(settled, 'pause-capture:native-conflict-did-not-settle', timeout=40)
    guest.require(time.time() < sum(native)
                  and account_property(child, LIMITS, 'ActiveExtension') == [0, 0]
                  and grant_record(child)[1] == stored and after.revision == paused.revision
                  and after.running_beyond_daily_seconds == 0
                  and after.grant_remaining_seconds == after.saved_seconds == paused.saved_seconds
                  and after.running_mode == 'none' and after.running_end_epoch_seconds == 0
                  and after.total_seconds == after.daily_remaining_seconds + paused.saved_seconds
                  and after.estimate_seconds == after.total_seconds + requested,
                  'pause-capture:native-conflict-changed-saved-grant-or-added-fixed-credit')
    record(f'onpc.pause-capture.{label}', 'recovery-pending; native-tuple-cleared; exact-saved-grant')


@contextmanager
def native_ignore_agent(shell, child, session, pid, senders):
    """Register the existing test agent for this exact Shell process only."""
    descriptor = os.pidfd_open(pid)
    try:
        def subject():
            owner = bus_identity(shell.bus, 'GetNameOwner', 'org.gnome.Shell')
            guest.require(bus_identity(shell.bus, 'GetConnectionUnixProcessID', owner) == pid
                          and Path(f'/proc/{pid}').stat().st_uid == child
                          and session_properties(session, 'User', 'Active', 'LockedHint') ==
                              {'User': str(child), 'Active': 'yes', 'LockedHint': 'yes'},
                          'pause-capture:native-ignore-agent-subject-changed')
            return pinned_process_subject(pid, descriptor)

        target = SimpleNamespace(name=senders[0], uid=child, agent_subject=subject)
        with TextAgent(target) as agent:
            subject()
            yield agent
    finally:
        os.close(descriptor)


def request_native_ignore(shell, child, session, parent):
    guest.require(session_properties(session, 'User', 'Active', 'LockedHint') ==
                  {'User': str(child), 'Active': 'yes', 'LockedHint': 'yes'},
                  'pause-capture:native-ignore-child-session-not-foreground-locked')
    shell_owner = bus_identity(shell.bus, 'GetNameOwner', 'org.gnome.Shell')
    pid = bus_identity(shell.bus, 'GetConnectionUnixProcessID', shell_owner)
    boot = guest.sha(Path('/proc/sys/kernel/random/boot_id'))

    def ui(operation):
        lock = desktop_ui(operation, f'{session}:{pid}', result='lock')
        guest.require(isinstance(lock, dict), 'pause-capture:native-ignore-ui-result')
        return lock

    entry = ui('child-lock-native-ignore-ready').get('entry')
    guest.require(entry in ('curtain', 'restriction'), 'pause-capture:native-ignore-entry')
    senders = shell_senders(shell, child)
    system = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    password = FixturePassword()
    password.install(parent)
    # Use the ordinary Polkit authorization for the genuine Shell request.
    # The process agent confines fixture credentials to its private terminal.
    with native_ignore_agent(shell, child, session, pid, senders) as agent, Trace() as trace:
        if entry == 'curtain':
            # The controller owns physical keys; the guest action independently
            # reacquires the resulting restriction before it submits Ignore.
            # Keep input requests out of pytest's replayed failure transcript.
            print(f'\nONPC-SAVED-TIME-IGNORE reveal {boot} {session}:{pid}',
                  file=sys.__stdout__, flush=True)
        started = int(time.time())
        submitted = ui('child-lock-native-ignore')
        if submitted == {'submitted': False, 'focused': True}:
            print(f'\nONPC-SAVED-TIME-IGNORE activate {boot} {session}:{pid}',
                  file=sys.__stdout__, flush=True)
        else:
            guest.require(submitted == {'submitted': True}, 'pause-capture:native-ignore-input-unconfirmed')
        request = trace.until(lambda row: row['kind'] == 1 and row['sender'] in senders
                             and row['path'] == TIMER_PATH
                             and row['interface'] == TIMER_CHILD and row['member'] == 'RequestExtension', timeout=45)
        guest.require(request is not None and values(request, '(ssta{sv})') == ('login-session', '', 0, {}),
                      'pause-capture:native-ignore-request-not-observed')
        # The well-known timer may activate for this call after normal idle
        # exit. Admit only a reply from its current, independently read owner.
        reply = trace.until(lambda row: row['kind'] in (2, 3) and
                            row['destination'] == request['sender'] and row['reply_serial'] == request['serial'])
        owner = bus_identity(system, 'GetNameOwner', TIMER)
        guest.require(reply is not None and reply['kind'] == 2 and reply['sender'] == owner
                      and request['destination'] in (TIMER, owner),
                      'pause-capture:native-ignore-request-refused-by-provider')
        cookie, = values(reply, '(o)')
        print('onpc-system: stage=saved-time-lock native-ignore=request-observed', flush=True)
        agent.prompt_for_action('org.freedesktop.Malcontent.SessionLimits.Extend', parent)
        agent.authenticate(password)

        def related(row):
            return (row['kind'] == 4 and row['sender'] == owner and row['path'] == TIMER_PATH
                    and row['interface'] == TIMER_CHILD and row['member'] == 'ExtensionResponse'
                    and values(row, '(boa{sv})')[1] == cookie)

        response = trace.until(related, timeout=180)
        guest.require(response is not None and values(response, '(boa{sv})')[0] is True,
                      'pause-capture:native-ignore-approval-unavailable')
        guest.require(bus_identity(system, 'GetNameOwner', TIMER) == owner,
                      'pause-capture:native-ignore-timer-owner-changed')
        native = account_property(child, LIMITS, 'ActiveExtension')
        guest.require(started <= native[0] <= int(response['wall']) and sum(native) > time.time(),
                      'pause-capture:native-ignore-no-live-deadline')
        return native


def listed_child_sessions(uid):
    rows = guest.run(['loginctl', 'list-sessions', '--no-legend', '--no-pager'], timeout=10).splitlines()
    sessions = []
    for row in rows:
        session, user, *_ = row.split()
        if user == str(uid):
            sessions.append(session)
    return sessions


def ssh_sessions(uid):
    sessions = set()
    for session in listed_child_sessions(uid):
        try:
            props = session_properties(session, 'User', 'Service', 'Remote', 'RemoteHost', 'Type',
                                       category='child-ssh:session-properties')
        except guest.CommandError:
            # A closing session can disappear after list-sessions. Confirm
            # that exact ID is gone before treating the failed read as closure.
            if session not in listed_child_sessions(uid):
                continue
            raise
        if props['Service'] == 'sshd':
            guest.require(props['User'] == str(uid) and props['Remote'] == 'yes'
                          and props['RemoteHost'] in ('127.0.0.1', 'localhost')
                          and props['Type'] not in ('wayland', 'x11'),
                          'child-ssh:unexpected-session-identity')
            sessions.add(session)
    return sessions


def ssh_failure(client, started):
    error = client.stderr.read(4096).decode(errors='replace').lower()
    journal = guest.run(['journalctl', '-b', '-u', 'sshd.service', '-u', 'ssh.service',
                         '--no-pager', '-n', '35', '-o', 'cat', f'--since=@{started}'],
                        timeout=15).lower()
    guest.run(['journalctl', '-b', '_TRANSPORT=audit',
               '--no-pager', '-n', '35', '-o', 'cat', f'--since=@{started}'], timeout=15)
    reasons = (
        ('bad ownership or modes', 'authorized-key-permissions'),
        ('access denied', 'account-access-refused'),
        ('host key verification failed', 'host-key-verification'),
        ('load key', 'client-key-unreadable'),
        ('operation not permitted', 'operation-refused'),
        ('permission denied', 'authentication-refused'),
        ('connection refused', 'connection-refused'),
        ('connection closed', 'connection-closed'),
        ('connection reset', 'connection-reset'),
    )
    reason = next((label for message, label in reasons if message in error or message in journal),
                  'unexpected-exit')
    raise guest.GuestError(f'child-ssh:client-exited:{client.returncode}:{reason}')


@contextmanager
def child_ssh_identity(uid, scratch):
    guest.guard()
    account = pwd.getpwuid(uid)
    home = Path(account.pw_dir)
    info = home.lstat()
    guest.require(home.resolve() == home and info.st_uid == uid and stat.S_ISDIR(info.st_mode)
                  and not ssh_sessions(uid), 'child-ssh:home-or-existing-session')
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        key = Path(directory) / 'identity'
        guest.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key)], timeout=20)
        known_hosts = key.with_name('known_hosts')
        host_key = Path('/etc/ssh/ssh_host_ed25519_key.pub').read_text().split()[:2]
        known_hosts.write_text('127.0.0.1 ' + ' '.join(host_key) + '\n')
        ssh_dir = home / '.ssh'
        ssh_dir.mkdir(mode=0o755)  # Exclusive: never replace a child's SSH configuration.
        owned = ssh_dir.lstat()
        authorized = ssh_dir / 'authorized_keys'
        try:
            ssh_dir.chmod(0o755)
            with authorized.open('x') as stream:
                stream.write('restrict,from="127.0.0.1" ' + key.with_suffix('.pub').read_text())
                os.fchmod(stream.fileno(), 0o644)
            if guest.package_path().suffix == '.rpm':
                guest.run(['restorecon', str(ssh_dir), str(authorized)], timeout=15)
            yield ['ssh', '-F', '/dev/null', '-o', 'BatchMode=yes', '-o',
                   'PreferredAuthentications=publickey', '-o', 'IdentitiesOnly=yes',
                   '-o', 'IdentityAgent=none', '-o', 'ConnectTimeout=10',
                   '-o', 'StrictHostKeyChecking=yes', '-o', 'UpdateHostKeys=no',
                   '-o', 'GlobalKnownHostsFile=/dev/null', '-o', f'UserKnownHostsFile={known_hosts}',
                   '-i', str(key), '-T', account.pw_name + '@127.0.0.1', '/usr/bin/cat']
        finally:
            current = ssh_dir.lstat()
            guest.require((current.st_dev, current.st_ino) == (owned.st_dev, owned.st_ino),
                          'child-ssh:directory-replaced')
            authorized.unlink(missing_ok=True)
            ssh_dir.rmdir()


@contextmanager
def child_ssh(uid, ssh):
    started = int(time.time())
    try:
        with subprocess.Popen(ssh, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as client:
            try:
                pin = os.pidfd_open(client.pid)
            except BaseException:
                client.stdin.close()
                raise
            try:
                def connected():
                    if client.poll() is not None:
                        ssh_failure(client, started)
                    return ssh_sessions(uid)

                active = wait_for(connected, 'child-ssh:no-session', timeout=20)
                guest.require(len(active) == 1, 'child-ssh:ambiguous-session')
                probe = b'onpc-ssh-session\n'
                reply = bytearray()
                os.set_blocking(client.stdout.fileno(), False)
                client.stdin.write(probe)
                client.stdin.flush()

                def echoed():
                    if client.poll() is not None:
                        ssh_failure(client, started)
                    reply.extend(client.stdout.read(len(probe) - len(reply)) or b'')
                    guest.require(probe.startswith(reply), 'child-ssh:unexpected-remote-command-reply')
                    return reply == probe

                wait_for(echoed, 'child-ssh:no-remote-command-reply', timeout=15)
                yield active
            finally:
                try:
                    client.stdin.close()
                    try:
                        client.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        try:
                            signal.pidfd_send_signal(pin, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        client.wait(timeout=5)
                finally:
                    os.close(pin)
    finally:
        wait_for(lambda: not ssh_sessions(uid), 'child-ssh:session-did-not-end', timeout=15)


def require_ssh_account_refusal(uid, ssh):
    server_log = ['journalctl', '-b', '-u', 'sshd.service', '--no-pager']
    before = guest.run([*server_log, '-n', '1', '-o', 'json'], timeout=10)
    guest.require(bool(before), 'ssh-admission:missing-server-journal')
    cursor = json.loads(before)['__CURSOR']
    output = guest.commands.run(['env', 'LC_ALL=C', ssh[0], '-vvv', *ssh[1:]],
                                check=False, timeout=20)
    status = guest.commands.last_returncode
    guest.require(status == 255, f'ssh-admission:exhausted-client-status:{status}')
    guest.require(b'Server accepts key:' in output and b'signing using ssh-ed25519 ' in output,
                  'ssh-admission:key-not-accepted-and-signed')

    # sshd enters PAM account management after verifying the signed key request.
    account = pwd.getpwuid(uid).pw_name
    denial = f'Access denied for user {account} by PAM account configuration'
    wait_for(lambda: denial in guest.run([*server_log, f'--after-cursor={cursor}', '-o', 'cat'],
                                        timeout=10), 'ssh-admission:no-pam-account-refusal', timeout=15)
    guest.require(not ssh_sessions(uid), 'ssh-admission:exhausted-session-open')


def verify_ssh_admission(record, scratch):
    guest.guard()  # Enforcing is the guarded Fedora default.
    guest.require(guest.package_path().suffix == '.rpm', 'ssh-admission:requires-fedora')
    accounts = identities()
    parent, child = accounts['parent'], accounts['child']
    guest.require(child_session(child) is None, 'ssh-admission:child-desktop-already-open')

    def set_allowance(minutes):
        accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, minutes)),
                 category='ssh-admission:parent-save-failed')
        guest.require(session_limits(child) == (2, minutes * 60, [0, 0]),
                      'ssh-admission:unexpected-native-limits')
        daily, grant, requested, total = accepted(call(parent, 'GetTimeStatus', '(uu)', (child, 0)),
                                                category='ssh-admission:parent-time-unavailable')
        has_expected_time = 0 < daily <= minutes * 60 if minutes else daily == 0
        guest.require(has_expected_time and grant == requested == 0 and total == daily,
                      'ssh-admission:unexpected-parent-time')

    with child_ssh_identity(child, scratch) as ssh:
        accepted(call(parent, 'RevokeOneTimeGrant', '(u)', (child,)),
                 category='ssh-admission:parent-revoke-failed')
        set_allowance(ALLOWANCE_MINUTES)
        with child_ssh(child, ssh):
            record('onpc.ssh-admission.available-time', 'publickey; sshd-logind-session; command-round-trip')
        set_allowance(0)
        require_ssh_account_refusal(child, ssh)
        record('onpc.ssh-admission.exhausted', 'signed-key; pam-account-refused; no-session')
        set_allowance(ALLOWANCE_MINUTES)
        with child_ssh(child, ssh):
            record('onpc.ssh-admission.restored-time', 'publickey; sshd-logind-session; command-round-trip')
    guest.require(guest.run(['getenforce']) == 'Enforcing', 'ssh-admission:selinux-not-enforcing')


@contextmanager
def observe_desktop(child, reader):
    session, _ = wait_for(lambda: child_session(child), 'pause-capture:child-autologin')
    manager = installed_manager()
    account, _ = manager._account(child)
    wait_for(lambda: manager._shell_owner(account), 'pause-capture:child-shell-not-ready')
    address = wait_for(lambda: manager._live_session_address(account), 'pause-capture:child-bus')
    shell = Shell(account, address)
    try:
        other_readers = {*shell_senders(shell, child), reader.name}
        system = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        path, = system.call_sync(LOGIN, '/org/freedesktop/login1', LOGIN + '.Manager',
            'GetSession', GLib.Variant('(s)', (session,)), GLib.VariantType.new('(o)'),
            Gio.DBusCallFlags.NONE, 5000, None).unpack()
        yield session, path, shell, other_readers
    finally:
        shell.close()


@contextmanager
def raw_switch(session, reader):
    props = session_properties(session, 'Seat', 'Active', 'LockedHint', 'VTNr')
    original_vt = props['VTNr']
    guest.require(props['Seat'] == 'seat0' and props['Active'] == 'yes' and
                  props['LockedHint'] == 'no' and original_vt.isdecimal()
                  and original_vt != VT and guest.run(['fgconsole']) == original_vt,
                  'pause-capture:child-not-on-foreground-vt')
    terminals = [row.split()[1] for row in guest.run(['who']).splitlines() if row.strip()]
    guest.require('tty' + VT not in terminals, 'pause-capture:destination-vt-in-use')
    guest.run(['chvt', VT], timeout=10)
    try:
        wait_for(lambda: session_properties(session, 'Active', 'LockedHint') ==
                 {'Active': 'no', 'LockedHint': 'no'}, 'pause-capture:raw-vt-did-not-retain-unlocked-child')
        away_start = math.ceil(time.time())
        time.sleep(AWAY_SECONDS)
        away_end = int(time.time())
        prior = child_usage(reader)
        guest.require(away_end > away_start and all(
            end <= away_start or start >= away_end for start, end in prior),
            'pause-capture:raw-vt-produced-completed-usage')
        guest.require(session_properties(session, 'Active', 'LockedHint') ==
                      {'Active': 'no', 'LockedHint': 'no'}, 'pause-capture:child-locked-before-pause')
        yield away_start, away_end, prior
    finally:
        # A pause that signed the child out leaves no desktop to return to, and
        # the foreground VT can change. The next phase starts with a reboot.
        if child_session(reader.uid) is not None:
            guest.require(guest.run(['fgconsole']) == VT, 'pause-capture:owned-vt-replaced')
            guest.run(['chvt', original_vt], timeout=10)
            guest.require(guest.run(['fgconsole']) == original_vt, 'pause-capture:vt-not-restored')


def verify(record, scratch, *, raw):
    guest.guard()
    accounts = identities()
    child = accounts['child']
    kiosk_uid = json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid']
    with SessionCaller(kiosk_uid, gdm=raw) as kiosk, PersistentCaller(child) as reader:
        with observe_desktop(child, reader) as (session, path, shell, other_readers):
            if raw:
                with validation_stage('saved-time-lock', 'raw-switch-and-native-conflict', record=record):
                    approve(kiosk, accounts)
                    with raw_switch(session, reader) as away:
                        paused = pause_switched_away(kiosk, accounts, path, reader, away, record)

                        def setup_native_conflict():
                            deadline = grant(child, 1800)
                            native = account_property(child, LIMITS, 'ActiveExtension')
                            guest.require(sum(native) == deadline, 'pause-capture:native-fixture-replaced')
                            return native

                        check_native_conflict(kiosk, child, paused, setup_native_conflict, record,
                                              'native-fixture-conflict')
                        accepted(kiosk.call('UseSavedTime', '(ut)', (child, paused.revision)),
                                 category='pause-capture:cannot-restart-saved-grant')
                return

            with validation_stage('saved-time-lock', 'status-unknown', record=record):
                check_status_unknown(reader, record)

            with validation_stage('saved-time-lock', 'ordinary-switch-and-capture-failure', record=record):
                checkpoint = switch_to_greeter(child, session, reader, record)
                check_capture_failure(kiosk, child, record)
                wait_for(lambda: time.time() >= checkpoint[1] + LOCK_TIMEOUT_SECONDS + 2,
                         'pause-capture:ordinary-switch-record-did-not-age', timeout=15)
                with child_ssh_identity(child, scratch) as ssh, child_ssh(child, ssh) as active:
                    check_locked_pause(kiosk, child, session, path, service_owners(reader), other_readers,
                                       record, checkpoint)
                    guest.require(ssh_sessions(child) == active, 'pause-capture:pause-ended-child-ssh-session')

            with validation_stage('saved-time-lock', 'session-entry', record=record):
                paused = check_entry(kiosk, accounts, record)

            with validation_stage('saved-time-lock', 'native-ignore', record=record):
                # Match the configured-zero denial history: change the limit
                # before the retained child returns to the foreground.
                accepted(call(accounts['parent'], 'SetParentControl', '(ubu)', (child, True, 0)),
                         category='pause-capture:native-ignore-cannot-exhaust-daily-time')
                current = grant_status(kiosk, child)
                guest.require(current.daily_remaining_seconds == 0, 'pause-capture:native-ignore-daily-time-remains')
                guest.require(current.saved_seconds == paused.saved_seconds, 'pause-capture:native-ignore-saved-time-changed')
                # Pausing ends the native timer at the cutover. AccountsService
                # can still report the expired tuple until the next native grant.
                guest.require(sum(account_property(child, LIMITS, 'ActiveExtension')) <= time.time(),
                              'pause-capture:native-ignore-live-timer-before-action')
                entry = json.loads(guest.run(['/usr/bin/python3', '-I',
                    str(guest.PAYLOAD / 'session-control'), 'child-enter-locked'], timeout=185))
                guest.require(entry.get('outcome') == 'passed' and entry.get('destination') == 'locked'
                              and entry.get('source_retained') is True,
                              'pause-capture:native-ignore-child-not-foregrounded')
                child_usage(reader)
                check_native_conflict(kiosk, child, current,
                                      lambda: request_native_ignore(shell, child, session, accounts['parent']),
                                      record, 'native-ignore-conflict')


if __name__ == '__main__':
    guest.require(sys.argv[1:] == ['prepare'], 'pause-capture:invalid-preparation-command')
    prepare()
