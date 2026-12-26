"""Recover an interrupted Plasma handoff beside a replacement native timer (system 331).

The child has saved time with soft-app seconds and the native limits were
disabled by another writer, with an independent cap and schedule. A root
caller stands in for the live login manager's helpers and calls the broker's
service-bound entry for a fresh session. An owned broker drop-in holds that
one transaction right after the native publication, so the provisional
saved-time transfer and the broker's temporary time settings are on disk
and live. The test observes this boundary, then kills only that broker under a
runtime mask, which holds recovery. It publishes an independent native timer
that starts later and verifies it while no broker runs, then releases recovery.

Recovery and a later restart must keep that timer and return exactly the saved
and soft-app seconds. Before it starts the timer adds no usable time; once it
runs it is a deadline with no fixed credit and the broker's temporary settings
give way to the configured mode with the independent schedule. A station
request shows the replaced end and the soft-app time left; cancelling changes
nothing, and a fresh approval replaces the deadline with daily, saved and new
time counted once. Restarts and a withdrawal replay nothing.
The precise write interleavings stay in the broker's host tests.
"""

from contextlib import ExitStack, contextmanager
from datetime import datetime
import gettext
import json
import os
from pathlib import Path
import pwd
import stat
import sys
import threading
import time
from zoneinfo import ZoneInfo

from gi.repository import Gio, GLib

import system_guest as guest
from system_assertions import accepted, account_properties, call, validation_stage
from system_caller import SessionCaller, TextAgent
from system_entry_retry import DROP_INS, owned_file
from system_extension_login import reload_broker
from system_graphical_expiry import fault_recorded_broker, wait_for
from system_removal import grant_record
from system_saved_time_lock import decode_grant_status, temporary_password
from system_session_expiry import LIMITS, identities

DAILY_MINUTES = 10
CAP = DAILY_MINUTES * 60
SAVED_SECONDS = 900
APPROVED_SECONDS = 300
# Recovery, a broker restart and their checks all finish before the timer starts.
FUTURE_SECONDS = 360
TIMER_SECONDS = 2400
FOREIGN_CAP = 8 * 3600
INDEPENDENT_SCHEDULE = [3600, 82800]
FULL_DAY = [0, 86400]
NATIVE = {'LimitType': 'u', 'DailyLimit': 'u', 'DailySchedule': '(uu)', 'ActiveExtension': '(tu)'}
ACCOUNTS = 'org.freedesktop.Accounts'
BUSY = guest.BUS + '.Error.Busy'
RECOVERY_PENDING = guest.BUS + '.Error.RecoveryPending'
MASK = Path('/run/systemd/system') / guest.BROKER
OVERRIDE = DROP_INS / '90-onpc-replacement-hold.conf'
HOLD = DROP_INS / 'onpc-replacement-hold.json'
# The installed launcher under its unit sandbox. Only the first nonzero timer
# write for the named child holds its worker after AccountsService accepted it.
# systemd expands % and $ in ExecStart, so the source uses neither.
HOLD_SOURCE = '''\
import builtins
import json
from pathlib import Path
import runpy
import sys
import threading

def import_for_launcher(name, *args, **kwargs):
    module = builtins.__import__(name, *args, **kwargs)
    if name != 'oh_no_parent_control.service':
        return module
    production_dependencies = module.production_dependencies

    def dependencies(bus):
        installed = production_dependencies(bus)
        accounts = installed.accounts
        publish = accounts.set_extension
        held = threading.Event()

        def hold_after_publication(uid, value, **bounds):
            publish(uid, value, **bounds)
            try:
                target = json.loads(Path(HOLD_FILE).read_text())
            except (FileNotFoundError, ValueError):
                return
            if target == [uid] and value[1] > 0 and not held.is_set():
                held.set()
                threading.Event().wait()

        accounts.set_extension = hold_after_publication
        return installed

    module.production_dependencies = dependencies
    return module

launcher = '/usr/libexec/oh-no-parent-control-broker'
sys.argv = [launcher]
runpy.run_path(launcher, run_name='__main__', init_globals={
    '__builtins__': dict(vars(builtins), __import__=import_for_launcher)})
'''


def require(condition, category):
    guest.require(condition, 'plasma-replacement:' + category)


def native(child):
    return account_properties(child, LIMITS, NATIVE)


def effective(values):
    """Native limits enforce the timer: the configured cap, or the full-day bridge."""
    return (values['DailyLimit'] == CAP and values['LimitType'] in (1, 2)
            and (values['LimitType'] == 2 or values['DailySchedule'] == FULL_DAY))


def write_native(child, name, signature, value):
    system = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    system.call_sync(ACCOUNTS, f'/org/freedesktop/Accounts/User{child}', 'org.freedesktop.DBus.Properties',
                     'Set', GLib.Variant('(ssv)', (LIMITS, name, GLib.Variant(signature, value))),
                     GLib.VariantType.new('()'), Gio.DBusCallFlags.NONE, 10000, None)


def projection(child):
    """The stored grant without its revision, which a no-op rewrite may advance."""
    document = grant_record(child)[0]
    return {key: value for key, value in document.items() if key != 'revision'}


def status(parent, child, requested=0):
    def read():
        reply = call(parent, 'GetGrantStatus', '(uu)', (child, requested))
        return None if reply.get('error') in (BUSY, RECOVERY_PENDING) else reply
    return decode_grant_status(wait_for(read, 'plasma-replacement:status-unavailable', timeout=60),
                               category='plasma-replacement:status')


def tuple_of(document):
    return [document['issued_at'], document['duration']]


def broker_property(name):
    return guest.run(['systemctl', 'show', guest.BROKER, f'--property={name}', '--value'], timeout=30)


@contextmanager
def held_entry_broker(child):
    """Run the installed broker with an owned hook; restore its unit on exit."""
    created = None
    try:
        DROP_INS.mkdir(mode=0o755)
    except FileExistsError:
        pass
    else:
        created = DROP_INS.lstat()
    try:
        script = f'HOLD_FILE = {str(HOLD)!r}\n' + HOLD_SOURCE
        unit = '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B -c ' + json.dumps(script) + '\n'
        with owned_file(HOLD, json.dumps([child]) + '\n'), owned_file(OVERRIDE, unit):
            reload_broker()
            yield
    finally:
        guest.run(['systemctl', 'daemon-reload'])
        if created is not None:
            current = DROP_INS.lstat()
            require((current.st_dev, current.st_ino) == (created.st_dev, created.st_ino)
                    and stat.S_ISDIR(current.st_mode), 'drop-in-directory-replaced')
            DROP_INS.rmdir()
        if not os.path.lexists(MASK):
            # The hold was never reached: replace any running hooked broker.
            reload_broker()


def release_recovery(identity):
    # Stop under the mask first: a hooked process must not survive the release.
    guest.run(['systemctl', 'stop', guest.BROKER], timeout=60)
    guest.remove_runtime_service_mask(guest.BROKER, identity, category='plasma-replacement:recovery-hold')
    guest.activate_broker(restart=False)


@contextmanager
def fresh_entry(child):
    """Stand in for the login manager's root helpers: one fresh entry on its own bus connection.

    Like the open greeter's helper it first has the broker observe the seat, and
    like the sign-in helper it proves a fresh start. The entry then waits in a
    background thread; closing the connection ends it.
    """
    service = guest.plasma_login_service()
    daemon = int(guest.run(['systemctl', 'show', service + '.service', '--property=MainPID', '--value'], timeout=30))
    connection = Gio.DBusConnection.new_for_address_sync(
        'unix:path=/run/dbus/system_bus_socket',
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    outcome = []

    def ask(method, signature, *values):
        return connection.call_sync(
            guest.BUS, '/com/puffyslippers/OhNoParentControl1', guest.BUS, method,
            GLib.Variant(signature, values), GLib.VariantType.new('(b)'), Gio.DBusCallFlags.NONE, 900000, None)

    require(ask('ObserveGreeter', '(su)', service + '-greeter', daemon).unpack() == (True,), 'greeter-not-observed')
    started = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    require(ask('VerifyFreshStart', '(ussut)', child, pwd.getpwuid(child).pw_name, service, daemon,
                started).unpack() == (True,), 'fresh-start-not-verified')

    def enter():
        try:
            reply = ask('EnterDesktopForService', '(ussttt)', child, service, '', 0, started, started + 600 * 10**9)
            outcome.append('allowed' if reply.unpack()[0] else 'refused')
        except GLib.Error as error:
            # A public D-Bus error name, never its message text.
            outcome.append(Gio.DBusError.get_remote_error(error) or 'transport-error')
        except Exception as error:  # Surfaced with its traceback by the waiting test.
            outcome.append(error)

    worker = threading.Thread(target=enter, daemon=True)
    worker.start()
    try:
        yield worker, outcome
    finally:
        connection.close_sync(None)
        worker.join(30)


def hold_handoff(child, expected_duration):
    """Interrupt one service-bound entry after publication and keep the broker down.

    Returns the mask identity and the provisional record observed at the hold.
    """
    # Exit order: end the entry call, restore the unit, then release any held recovery.
    with ExitStack() as release, held_entry_broker(child), fresh_entry(child) as (entry, outcome):
        invocation = broker_property('InvocationID')

        def held():
            if not entry.is_alive():
                failure = outcome[0] if outcome else None
                raise guest.GuestError(f'plasma-replacement:entry-finished-before-hold:{failure}') from (
                    failure if isinstance(failure, Exception) else None)
            document, digest = grant_record(child)
            intent = document['intent']
            if not (isinstance(intent, dict) and intent.get('desktop_entry') == 'handoff'
                    and intent.get('publication_started') is True):
                return None
            live = native(child)
            return (document, digest, live) if live['ActiveExtension'] == tuple_of(intent['destination']) else None

        document, digest, live = wait_for(held, 'plasma-replacement:handoff-not-held', timeout=120)
        intent = document['intent']
        state = intent['time_state']
        require(intent['destination']['duration'] == expected_duration and intent['fixed_credit_seconds']
                == SAVED_SECONDS and intent['soft_app_end'] == intent['destination']['issued_at'] + SAVED_SECONDS,
                'provisional-transfer')
        require(state is not None and [state['limit_type'], state['daily_limit'], state['daily_schedule']]
                == [0, FOREIGN_CAP, INDEPENDENT_SCHEDULE]
                and state['owned'] == {'limit_type': [1], 'daily_limit': [CAP], 'daily_schedule': [FULL_DAY]}
                and live['LimitType'] == 1 and live['DailySchedule'] == FULL_DAY and live['DailyLimit'] == CAP,
                'temporary-settings-at-hold')
        mask = guest.runtime_service_mask(guest.BROKER, category='plasma-replacement:recovery-hold')
        release.callback(release_recovery, mask)
        # Like power loss at this boundary: no shutdown work may settle the record.
        fault_recorded_broker(invocation, lambda identity: None)
        entry.join(60)
        require(not entry.is_alive() and outcome and outcome[0] != 'allowed', 'interrupted-entry-succeeded')
        require(grant_record(child)[1] == digest, 'record-changed-after-hold')
        # Recovery stays held; the caller owns its release.
        release.pop_all()
    return mask, document, digest


def deadline_label(end):
    zone = ZoneInfo.from_file(Path('/etc/localtime').open('rb'))
    now, deadline = datetime.now(zone), datetime.fromtimestamp(end, zone)
    clock = deadline.strftime('%H:%M')
    return clock if deadline.date() == now.date() else f'{deadline.date().isoformat()} {clock}'


def expected_prompt(deadline_end, soft_left):
    previous_path = sys.path[:]
    sys.path.insert(0, '/usr/lib/oh-no-parent-control')
    try:
        from common.oh_no_parent_control_ui.approval_prompt import format_approval_message
    finally:
        sys.path[:] = previous_path
    message = format_approval_message(APPROVED_SECONDS, False, gettext.NullTranslations(),
                                      replaced_deadline=deadline_label(deadline_end),
                                      soft_app_seconds_left=soft_left)
    # The request paragraph names the account through Polkit's own expansion.
    return [paragraph for paragraph in message.split('\n\n') if '$(' not in paragraph and paragraph.isascii()]


def verify(record):
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    other_parent = pwd.getpwnam('onpc-parent-casey').pw_uid
    station = json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid']
    settings = json.loads(accepted(call(parent, 'GetPreferences', '(u)', (child,)))[0])
    original = native(child)
    require(not settings['parent_control_enabled'] and original['ActiveExtension'] == [0, 0]
            and not os.path.lexists(MASK) and not os.path.lexists(OVERRIDE), 'requires-clean-fixture')

    def stage(name):
        return validation_stage('plasma-replacement', name, record=record)

    def result(name, value):
        record('onpc.plasma-replacement.' + name, json.dumps(value, sort_keys=True))

    try:
        with SessionCaller(station) as kiosk:
            with stage('saved-time'):
                accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, DAILY_MINUTES)))
                before = status(parent, child)
                require(before.saved_seconds == 0 and before.running_mode == 'none' and not before.counting
                        and before.daily_remaining_seconds == CAP, 'stopped-fixture')
                with temporary_password(parent) as password, TextAgent(kiosk) as agent:
                    kiosk.send({'kind': 'call', 'method': 'RequestDeferredAccess', 'signature': '(uuubt)',
                                'args': (child, parent, SAVED_SECONDS, True, before.revision)})
                    agent.prompt(parent, other_parent)
                    agent.authenticate(password)
                    saved_reply = accepted(kiosk.receive(), category='plasma-replacement:save-refused')
                require(saved_reply[1] == 'saved', 'save-not-committed')
                saved = status(parent, child)
                require(saved.saved_seconds == SAVED_SECONDS and saved.soft_app_seconds == SAVED_SECONDS
                        and saved.running_mode == 'none' and saved.daily_remaining_seconds == CAP, 'saved-balance')
                # Another writer disables native limits, with its own cap and schedule.
                write_native(child, 'DailyLimit', 'u', FOREIGN_CAP)
                write_native(child, 'DailySchedule', '(uu)', tuple(INDEPENDENT_SCHEDULE))
                write_native(child, 'LimitType', 'u', 0)
                require(native(child) == {'LimitType': 0, 'DailyLimit': FOREIGN_CAP,
                                          'DailySchedule': INDEPENDENT_SCHEDULE, 'ActiveExtension': [0, 0]},
                        'independent-settings')
                result('saved', {'saved_seconds': SAVED_SECONDS, 'soft_app_seconds': SAVED_SECONDS,
                                 'native_limits': 'independently-disabled'})

            with stage('held-handoff'):
                mask, held_record, held_digest = hold_handoff(child, CAP + SAVED_SECONDS)
                with ExitStack() as recovery:
                    recovery.callback(release_recovery, mask)
                    # Recovery is held: no broker runs and the record stays provisional.
                    start = int(time.time()) + FUTURE_SECONDS
                    timer = [start, TIMER_SECONDS]
                    write_native(child, 'ActiveExtension', '(tu)', tuple(timer))
                    published = native(child)
                    require(published['ActiveExtension'] == timer and effective(published)
                            and broker_property('MainPID') == '0' and grant_record(child)[1] == held_digest,
                            'independent-timer-not-held')
                result('held', {'provisional': True, 'publication_started': True, 'broker_stopped': True,
                                'independent_timer_future_seconds': FUTURE_SECONDS})

            with stage('recovered'):
                def settled():
                    if grant_record(child)[0]['intent'] is None:
                        return True
                    # A status read queues recovery if startup could not finish it.
                    call(parent, 'GetGrantStatus', '(uu)', (child, 0))
                    return False

                wait_for(settled, 'plasma-replacement:recovery-not-settled', timeout=120)

                def recovered_state():
                    document = projection(child)
                    current = native(child)
                    require(time.time() < start - 5, 'future-window-elapsed')
                    require(document.get('saved') == {'seconds': SAVED_SECONDS, 'soft_app_seconds': SAVED_SECONDS}
                            and document.get('deadline') == {'issued_at': start, 'duration': TIMER_SECONDS,
                                                             'soft_app_end': 0}
                            and document.get('fixed') is None, 'replacement-or-saved-time-lost')
                    restore = document.get('entry_time_restore')
                    require(isinstance(restore, dict) and [restore['limit_type'], restore['daily_limit'],
                                                           restore['daily_schedule']]
                            == [0, FOREIGN_CAP, INDEPENDENT_SCHEDULE], 'deferred-settings')
                    # A scheduled timer keeps the full-day bridge until it starts.
                    require(current == {'LimitType': 1, 'DailyLimit': CAP, 'DailySchedule': FULL_DAY,
                                        'ActiveExtension': timer}, 'scheduled-native-state')
                    current_status = status(parent, child)
                    require(current_status.running_mode == 'none' and current_status.running_end_epoch_seconds == 0
                            and current_status.running_beyond_daily_seconds == 0
                            and current_status.saved_seconds == SAVED_SECONDS
                            and current_status.soft_app_seconds == SAVED_SECONDS
                            and current_status.daily_remaining_seconds == CAP
                            and current_status.grant_remaining_seconds == SAVED_SECONDS, 'future-timer-usable')
                    return document, current

                recovered, recovered_native = recovered_state()
                guest.activate_broker(restart=True)
                require(recovered_state() == (recovered, recovered_native), 'restart-replayed-recovery')
                result('recovered', {'saved_seconds': SAVED_SECONDS, 'soft_app_seconds': SAVED_SECONDS,
                                     'replacement_kept': True, 'future_usable_seconds': 0, 'restart_unchanged': True})

            with stage('activation'):
                wait_for(lambda: time.time() >= start + 1, 'plasma-replacement:timer-not-started',
                         timeout=FUTURE_SECONDS + 60)

                def activated():
                    document = projection(child)
                    owned = (document.get('entry_time_restore') or {}).get('owned', {})
                    current = native(child)
                    if not (current['LimitType'] == 2 and current['DailySchedule'] == INDEPENDENT_SCHEDULE
                            and owned.get('daily_schedule') == [] and owned.get('limit_type') == [2]):
                        require(effective(current) and current['ActiveExtension'] == timer, 'limits-lapsed')
                        return None
                    return document, current

                active_record, active_native = wait_for(activated, 'plasma-replacement:bridge-not-retired',
                                                        timeout=120)
                require(effective(active_native) and active_native['ActiveExtension'] == timer, 'active-native-state')
                active = status(parent, child, APPROVED_SECONDS)
                daily = active.daily_remaining_seconds
                beyond = max(0, start + TIMER_SECONDS - active.evaluated_at_epoch_seconds - daily)
                # A deadline carries no fixed credit: only its time beyond today's daily time counts.
                require(active.running_mode == 'deadline' and active.running_end_epoch_seconds == start + TIMER_SECONDS
                        and not active.counting and daily == CAP and beyond > 0
                        and active.saved_seconds == SAVED_SECONDS and active.running_beyond_daily_seconds == 0
                        and active.grant_remaining_seconds == SAVED_SECONDS + beyond
                        and active.estimate_seconds == daily + SAVED_SECONDS + APPROVED_SECONDS, 'deadline-credit')
                require(active_record.get('saved') == recovered['saved']
                        and active_record.get('deadline') == recovered['deadline'], 'active-record')
                result('activated', {'running_mode': 'deadline', 'fixed_credit_seconds': 0,
                                     'native_mode': 2, 'temporary_schedule_retired': True})

            with stage('cancelled-replacement'):
                expected = expected_prompt(start + TIMER_SECONDS, SAVED_SECONDS)
                with TextAgent(kiosk) as agent:
                    kiosk.send({'kind': 'call', 'method': 'RequestAccess', 'signature': '(uuub)',
                                'args': (child, parent, APPROVED_SECONDS, False)})
                    prompt = agent.prompt(parent, other_parent).replace(b'\r\n', b'\n').decode('utf-8', 'replace')
                    require(len(expected) >= 3 and all(paragraph in prompt for paragraph in expected),
                            'prompt-terms')
                cancelled = accepted(kiosk.receive(), category='plasma-replacement:cancel-reply')
                require(cancelled[1] in ('cancelled', 'denied'), 'cancel-not-refused')
                kept = status(parent, child)
                require(projection(child) == active_record and native(child) == active_native
                        and kept.saved_seconds == SAVED_SECONDS and kept.running_mode == 'deadline'
                        and kept.running_end_epoch_seconds == start + TIMER_SECONDS, 'cancel-changed-balances')
                result('cancelled', {'prompt_names_replaced_end_and_soft_time': True, 'balances_intact': True})

            with stage('approved-replacement'):
                with temporary_password(parent) as password, TextAgent(kiosk) as agent:
                    requested = int(time.time())
                    kiosk.send({'kind': 'call', 'method': 'RequestAccess', 'signature': '(uuub)',
                                'args': (child, parent, APPROVED_SECONDS, False)})
                    agent.prompt(parent, other_parent)
                    agent.authenticate(password)
                    approved = accepted(kiosk.receive(), category='plasma-replacement:approval-refused')
                require(approved[1] == 'approved', 'approval-not-committed')
                replaced = native(child)
                live = replaced['ActiveExtension']
                require(requested <= live[0] <= time.time()
                        and live[1] == daily + SAVED_SECONDS + APPROVED_SECONDS, 'replacement-duration')
                require(replaced == {'LimitType': 2, 'DailyLimit': CAP, 'DailySchedule': INDEPENDENT_SCHEDULE,
                                     'ActiveExtension': live}, 'configured-native-settings')
                approved_record = projection(child)
                require(approved_record.get('intent') is None and approved_record.get('saved') is None
                        and 'deadline' not in approved_record and 'entry_time_restore' not in approved_record
                        and isinstance(approved_record.get('fixed'), dict), 'approved-record')
                running = status(parent, child)
                require(running.running_mode == 'fixed' and running.saved_seconds == 0
                        and running.running_end_epoch_seconds == sum(live)
                        and 0 < running.soft_app_seconds <= SAVED_SECONDS, 'approved-status')
                result('approved', {'duration_seconds': live[1], 'daily_seconds': daily,
                                    'saved_seconds': SAVED_SECONDS, 'approved_seconds': APPROVED_SECONDS,
                                    'deadline_replaced': True, 'native_mode': 2, 'independent_schedule_kept': True})

            with stage('no-replay'):
                guest.activate_broker(restart=True)
                require(projection(child) == approved_record and native(child) == replaced, 'restart-replayed')
                accepted(call(parent, 'RevokeOneTimeGrant', '(u)', (child,)))
                withdrawn_native = native(child)
                withdrawn = projection(child)
                require(withdrawn_native == {'LimitType': 2, 'DailyLimit': CAP,
                                             'DailySchedule': INDEPENDENT_SCHEDULE, 'ActiveExtension': [0, 0]}
                        and withdrawn.get('saved') is None and 'deadline' not in withdrawn
                        and withdrawn.get('intent') is None, 'withdrawal')
                guest.activate_broker(restart=True)
                after = status(parent, child)
                require(projection(child) == withdrawn and native(child) == withdrawn_native
                        and after.saved_seconds == 0 and after.running_mode == 'none', 'withdrawal-replayed')
                result('no-replay', {'restart_after_approval': True, 'withdrawal': True, 'restart_after_withdrawal': True})
    finally:
        with stage('restoration'):
            accepted(call(parent, 'SetParentControl', '(ubu)',
                          (child, False, settings['daily_time_limit_minutes'])))
            for name, signature in (('DailySchedule', '(uu)'), ('DailyLimit', 'u')):
                if native(child)[name] != original[name]:
                    value = original[name]
                    write_native(child, name, signature, tuple(value) if isinstance(value, list) else value)
            restored = native(child)
            require(restored['ActiveExtension'] == [0, 0] and restored['DailySchedule'] == original['DailySchedule']
                    and restored['DailyLimit'] == original['DailyLimit'], 'restoration')
