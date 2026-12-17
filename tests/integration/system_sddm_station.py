"""Refuse a changed SDDM station route, then pause daily time from the real station (system 330).

Under an owned, later SDDM drop-in that replaces the managed Wayland session
command, pressing the station tile must fail in the station's PAM identity
check before logind registers any station session. Removing only that drop-in
restores the exact configuration; a fresh press then opens just the
passwordless Wayland kiosk. A broker caller placed in that real station
session, as the station account, pauses the signed-in child's ticking daily
allowance. The child's desktop must end while the station stays in front with
a stopped balance, and after the station exits the child signs in again at once.
Graphical input belongs to the runner's named guarded operations.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import pwd
import re
import stat
import time

import system_guest as guest
from system_assertions import accepted, account_property, call, counting_daily_allowance, validation_stage
from system_caller import PersistentCaller, TextAgent
from system_enforcement import sign_out
from system_entry_ordering import journal_cursor, journal_lines
from system_entry_retry import desktop_session
from system_graphical_expiry import wait_for
from system_saved_time_lock import grant_status, temporary_password
from system_session_expiry import LIMITS, identities

DAILY_MINUTES = 600
SDDM_CONFIG = Path('/etc/sddm.conf.d')
SDDM_MAIN_CONFIG = Path('/etc/sddm.conf')
# Sorts after the managed 90- drop-in, so SDDM's helper would use this command.
CONFLICT = SDDM_CONFIG / '99-onpc-system-station-route.conf'
CONFLICT_TEXT = (b'# Owned by installed system check 330; removed when it finishes.\n'
                 b'[Wayland]\nSessionCommand=/usr/share/sddm/scripts/wayland-session\n')
LOGIN_CHECK = '/usr/libexec/oh-no-parent-control-login-check'
STATION_DESKTOP = 'oh-no-parent-control'
IDENTITY_LINE = re.compile(r'onpc\.pam kiosk identity stage=(auth|account|session) outcome=(\S+) reason=(\S+)')
# systemd-logind's structured "New session" record (SD_MESSAGE_SESSION_START).
SESSION_START = '8d45620c1a4348dbb17410da57c60c66'
PLASMA_PROCESSES = ('plasma', 'kwin', 'startplasma', 'ksmserver')
STABLE_SECONDS = 4


def require(condition, category):
    guest.require(condition, 'sddm-station:' + category)


def session_control(binding):
    result = json.loads(guest.run(['/usr/bin/python3', '-I', str(guest.PAYLOAD / 'session-control'), binding],
                                  timeout=240))
    require(result.get('operation') == binding and result.get('outcome') == 'passed', binding)
    return result


def session_properties(session, *names):
    return guest.parse_properties(guest.run(
        ['loginctl', 'show-session', session, *(f'--property={name}' for name in names)], timeout=10),
        names, category='sddm-station:session-properties')


def seat_session():
    return guest.parse_properties(guest.run(['loginctl', 'show-seat', 'seat0', '--property=ActiveSession'],
                                            timeout=10), ('ActiveSession',),
                                  category='sddm-station:seat')['ActiveSession']


def greeter_in_front():
    active = seat_session()
    return bool(active) and session_properties(active, 'Class', 'Service') == {
        'Class': 'greeter', 'Service': 'sddm-greeter'}


def identity_records(cursor):
    return [match.groups() for _, message in journal_lines(cursor)
            if (match := IDENTITY_LINE.fullmatch(message))]


def station_sessions_started(cursor, station):
    raw = guest.run(['journalctl', '-b', '--no-pager', '-o', 'json', '--after-cursor=' + cursor,
                     'MESSAGE_ID=' + SESSION_START, '_COMM=systemd-logind', 'USER_ID=' + station.pw_name,
                     '--output-fields=SESSION_ID'], timeout=30)
    return [json.loads(line)['SESSION_ID'] for line in raw.splitlines()[:100]]


def route_snapshot():
    """Every visible local SDDM setting, which outranks the vendor directory."""
    files = {path.name: guest.sha(path) for path in SDDM_CONFIG.iterdir() if not path.is_dir()}
    if SDDM_MAIN_CONFIG.exists():
        files['/etc/sddm.conf'] = guest.sha(SDDM_MAIN_CONFIG)
    return files


def route_verified():
    guest.commands.run([LOGIN_CHECK, '--verify-sddm-configuration'], timeout=30, check=False,
                       merge_stderr=False)
    return guest.commands.last_returncode == 0


@contextmanager
def conflicting_route():
    """Add one owned later drop-in; remove exactly that file, even on failure."""
    before = route_snapshot()
    require(CONFLICT.name not in before and route_verified(), 'route-not-managed-before')
    descriptor = os.open(CONFLICT, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
    owned = os.fstat(descriptor)
    try:
        try:
            # The identity check accepts only root-owned, non-writable settings.
            os.fchmod(descriptor, 0o644)
            require(os.write(descriptor, CONFLICT_TEXT) == len(CONFLICT_TEXT), 'route-conflict-write')
        finally:
            os.close(descriptor)
        require(not route_verified(), 'route-conflict-accepted')
        yield
    finally:
        current = CONFLICT.lstat()
        require(stat.S_ISREG(current.st_mode) and current.st_nlink == 1
                and (current.st_dev, current.st_ino) == (owned.st_dev, owned.st_ino), 'route-conflict-replaced')
        CONFLICT.unlink()
        require(route_snapshot() == before and route_verified(), 'managed-route-not-restored')


class StationCaller(PersistentCaller):
    """A broker caller running as the station account inside its real session."""

    def __init__(self, uid, session):
        group = guest.run(['systemctl', 'show', f'session-{session}.scope', '--property=ControlGroup',
                           '--value'], timeout=10)
        require(group == f'/user.slice/user-{uid}.slice/session-{session}.scope', 'station-scope')
        self._spawn(['/usr/bin/python3', '-B', str(guest.PAYLOAD / 'system_caller.py')])
        try:
            # logind, Polkit and the broker identify the caller's session by cgroup.
            Path('/sys/fs/cgroup', group.lstrip('/'), 'cgroup.procs').write_text(str(self.child.pid))
            require(Path(f'/proc/{self.child.pid}/cgroup').read_text() == f'0::{group}\n',
                    'caller-outside-station')
            self.send({'uid': uid, 'stream': True})
            self._ready(uid, self.receive())
        except BaseException:
            self.close()
            raise


def plasma_processes(uid):
    names = []
    for entry in os.listdir('/proc'):
        if not entry.isdecimal():
            continue
        try:
            if os.stat(f'/proc/{entry}').st_uid == uid:
                names.append(Path(f'/proc/{entry}/comm').read_text().strip())
        except (FileNotFoundError, ProcessLookupError):
            continue  # The process exited during the scan.
    return sorted(name for name in names if name.startswith(PLASMA_PROCESSES))


def stable_daily(station, child):
    """Two station reads, a few seconds apart, with daily time stopped and unchanged."""
    def pair():
        first = grant_status(station, child)
        time.sleep(STABLE_SECONDS)
        second = grant_status(station, child)
        stopped = not first.counting and not second.counting
        return second if stopped and first.daily_remaining_seconds == second.daily_remaining_seconds else None
    return wait_for(pair, 'sddm-station:balance-not-stopped', timeout=60)


def verify(record, enter):
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    account = pwd.getpwuid(child)
    station = pwd.getpwuid(json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid'])
    manager = Path('/etc/systemd/system/display-manager.service').resolve(strict=True).name
    require(manager == 'sddm.service', 'requires-sddm')
    settings = json.loads(accepted(call(parent, 'GetPreferences', '(u)', (child,)))[0])
    require(not settings['parent_control_enabled'] and desktop_session(child, plasma=True) is None
            and desktop_session(station.pw_uid, plasma=True) is None
            and account_property(child, LIMITS, 'ActiveExtension') == [0, 0], 'requires-clean-fixture')

    def stage(name):
        return validation_stage('sddm-station', name, record=record)

    def result(name, value):
        record('onpc.sddm-station.' + name, json.dumps(value, sort_keys=True))

    try:
        with stage('ticking-child'):
            accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, DAILY_MINUTES)))
            enter('sddm-station-child-initial')
            original = desktop_session(child, plasma=True)
            require(original is not None and original[2:] == ('no', 'yes'), 'child-desktop')
            # No fixed grant runs, so only the daily allowance ticks.
            wait_for(lambda: counting_daily_allowance(parent, child), 'sddm-station:daily-not-ticking', timeout=60)
            ticking = accepted(call(parent, 'GetGrantStatus', '(uu)', (child, 0)))[2]
            session_control('child-plasma-lock')
            session_control('child-plasma-return-greeter')
            require(greeter_in_front() and desktop_session(child, plasma=True) == (*original[:2], 'yes', 'no'),
                    'child-not-retained-behind-greeter')

        with stage('route-refused'), conflicting_route():
            cursor = journal_cursor()
            enter('sddm-station-route-refused')
            records = wait_for(lambda: identity_records(cursor), 'sddm-station:refusal-not-recorded', timeout=60)
            require(all(outcome == 'unavailable' and reason == 'sddm-route' for _, outcome, reason in records),
                    'refusal-reason')
            require(not station_sessions_started(cursor, station) and desktop_session(station.pw_uid, plasma=True)
                    is None and not plasma_processes(station.pw_uid), 'station-session-opened')
            require(greeter_in_front() and desktop_session(child, plasma=True) == (*original[:2], 'yes', 'no'),
                    'greeter-or-child-changed')
            result('refused', {'stages': sorted({item[0] for item in records}), 'session_started': False})

        with stage('confined-entry'):
            cursor = journal_cursor()
            enter('sddm-station-confined-entry')
            current = desktop_session(station.pw_uid, plasma=True)
            require(current is not None and current[2:] == ('no', 'yes') and seat_session() == current[0],
                    'station-not-in-front')
            properties = session_properties(current[0], 'Type', 'Desktop', 'Class')
            require(properties == {'Type': 'wayland', 'Desktop': STATION_DESKTOP, 'Class': 'user'},
                    'station-session-identity')
            stages = {(item[0], item[1]) for item in identity_records(cursor)}
            require({('auth', 'allowed'), ('account', 'allowed'), ('session', 'allowed')} <= stages
                    and all(outcome == 'allowed' for _, outcome in stages), 'station-identity-checks')
            # Positive control for the refusal's journal read. logind can also
            # start a separate manager-class session for the user's services.
            require(current[0] in station_sessions_started(cursor, station), 'station-session-unrecorded')
            require(not plasma_processes(station.pw_uid), 'station-runs-plasma')
            result('confined', {**properties, 'plasma_processes': 0})

        with stage('station-pause'):
            with (temporary_password(child) as password, StationCaller(station.pw_uid, current[0]) as caller,
                  TextAgent(caller) as agent):
                before = grant_status(caller, child)
                require(before.running_mode == 'none' and before.saved_seconds == 0
                        and 0 < before.daily_remaining_seconds <= ticking, 'pause-fixture')
                caller.send({'kind': 'call', 'method': 'PauseAllowance', 'signature': '(u)', 'args': (child,)})
                agent.prompt(child, parent)
                agent.authenticate(password)
                require(accepted(caller.receive(), category='sddm-station:pause-refused') == [True],
                        'pause-not-signed-out')
                wait_for(lambda: desktop_session(child, plasma=True) is None,
                         'sddm-station:child-desktop-remains', timeout=30)
                require(seat_session() == current[0]
                        and desktop_session(station.pw_uid, plasma=True) == current, 'station-left-front')
                stopped = stable_daily(caller, child)
                require(0 < stopped.daily_remaining_seconds <= before.daily_remaining_seconds
                        and stopped.saved_seconds == 0 and stopped.running_mode == 'none'
                        and seat_session() == current[0], 'stopped-balance')
            result('paused', {'returned': True, 'child_signed_out': True, 'station_in_front': True,
                              'daily_stopped_seconds': stopped.daily_remaining_seconds})

        with stage('station-exit'):
            enter('sddm-station-exit')
            wait_for(lambda: desktop_session(station.pw_uid, plasma=True) is None,
                     'sddm-station:station-remains', timeout=60)
            require(greeter_in_front(), 'greeter-not-in-front')

        with stage('next-sign-in'):
            enter('sddm-station-child-next')
            fresh = desktop_session(child, plasma=True)
            require(fresh is not None and fresh[0] != original[0] and fresh[2:] == ('no', 'yes')
                    and seat_session() == fresh[0], 'next-sign-in')
            result('next-sign-in', {'new_session': True, 'unlocked': True})
    finally:
        with stage('restoration'):
            try:
                accepted(call(parent, 'SetParentControl', '(ubu)',
                              (child, False, settings['daily_time_limit_minutes'])))
                require(account_property(child, LIMITS, 'ActiveExtension') == [0, 0], 'grant-left-behind')
            finally:
                remaining = desktop_session(child, plasma=True)
                if remaining is not None:
                    if remaining[2:] == ('no', 'yes'):
                        sign_out(account, plasma=True)
                    else:
                        guest.run(['loginctl', 'terminate-session', remaining[0]], timeout=30)
                    wait_for(lambda: desktop_session(child, plasma=True) is None,
                             'sddm-station:child-not-signed-out')
