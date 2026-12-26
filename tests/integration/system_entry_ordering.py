"""Order installed desktop entry against the child's first usable input (system 329).

One child app is pinned before entry, as in system 324, but without any fault.
Watchers armed before authentication record the app's exit and the first time
logind reports the desktop active and unlocked. The sign-in helper's journal
record of the step that entered the desktop must fall between the two.
On Plasma a correct password must leave the app and grant alone when the
password is due for renewal, the account has expired, the broker has not
observed the greeter or the attempt is cancelled during its entry check. At
zero time a real grant must then admit the child at the same greeter.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import pwd
import re
import select
import signal
import subprocess
import threading
import time

import system_guest as guest
from system_assertions import accepted, account_states, validation_stage
from system_caller import FixturePassword, PersistentCaller
from system_enforcement import native_paths, observe_launch, provision_native, sign_out
from system_entry_retry import desktop_session, running_app
from system_graphical_expiry import wait_for
from system_kiosk_confinement import exited, process_identity
from system_saved_time_lock import approve, temporary_password
from system_session_expiry import (PAM_PERM_DENIED, grant, pam_password_status,
                                   wait_for_grant_expiry)

BLOCKED = 'trusted-hard'  # Allowed during approved soft-app time.
HARD_BLOCKED = 'retention'  # Like the allowed app, but at its own path.
ALLOWED = 'command'
DAILY_MINUTES = 600
BUSY = guest.BUS + '.Error.Busy'
HELPER_LINE = re.compile(r'onpc\.session-limit (authentication|account|entry) outcome=(\S+) '
                         r'service=(\S+) target=\[Child user\]')
ENTRY_CHECK = b'/usr/libexec/oh-no-parent-control-session-limit-check\0--enter\0'
AUTHENTICATED = ('authentication', 'accepted')
# GDM can leave logind's Desktop empty for the whole session.
GNOME_DESKTOPS = ('', 'ubuntu', 'ubuntu-wayland')


def require(condition, category):
    guest.require(condition, 'entry-ordering:' + category)


def journal_cursor():
    return json.loads(guest.run(['journalctl', '-b', '--no-pager', '-n', '1', '-o', 'json'],
                                timeout=15))['__CURSOR']


def journal_lines(cursor):
    """Root syslog lines since the cursor, with their monotonic receipt time in microseconds."""
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip().replace('-', '')
    raw = guest.run(['journalctl', '-b', '--no-pager', '-o', 'json', '--after-cursor=' + cursor,
                     '_UID=0', '_TRANSPORT=syslog',
                     '--output-fields=MESSAGE,__MONOTONIC_TIMESTAMP,_BOOT_ID'], timeout=30)
    lines = []
    for line in raw.splitlines()[:2000]:
        item = json.loads(line)
        if type(item.get('MESSAGE')) is str:
            require(item.get('_BOOT_ID') == boot, 'journal-boot')
            lines.append((int(item['__MONOTONIC_TIMESTAMP']), item['MESSAGE']))
    return lines


def helper_steps(lines):
    return [(at, *match.groups()) for at, message in lines if (match := HELPER_LINE.fullmatch(message))]


def login_manager(*command):
    # Not `guest.run`: the other watchers use its single command runner.
    subprocess.run(['systemctl', *command, guest.DISPLAY], check=True, timeout=60)


def cancel_entry_check(service):
    """End the sign-in helper while its entry check runs; return both security domains.

    The check is stopped first, so only its parent-death signal can end it.
    Changing to the account's domain can clear that signal. The check sets it
    again before it connects to the bus, which starts a `gdbus` thread.

    A login manager that loses its helper replaces its greeter before the old
    one has stopped, which can leave a black screen. It is therefore held
    through this and restarted, as before any other fresh entry.
    """
    for check in Path('/proc').glob('[0-9]*'):
        try:
            if (check / 'cmdline').read_bytes().endswith(ENTRY_CHECK):
                break
        except (FileNotFoundError, ProcessLookupError):
            continue
    else:
        return None
    pin = os.pidfd_open(int(check.name))
    try:
        _start, parent, owners = process_identity(check)
        helper = Path('/proc') / str(parent)
        caller = os.pidfd_open(parent)
        try:
            require(owners == ('0',) * 4 and process_identity(helper)[2] == owners
                    and (helper / 'exe').resolve().name == service + '-helper'
                    and process_identity(check)[1] == parent, 'cancelled-helper-identity')
            deadline = time.monotonic() + 30
            while not any(task.read_text() == 'gdbus\n' for task in check.glob('task/*/comm')):
                require(time.monotonic() < deadline, 'cancelled-check-not-connected')
            signal.pidfd_send_signal(pin, signal.SIGSTOP)
            wait_for(lambda: process_state(check) == 'T', 'entry-ordering:cancelled-check-not-held', timeout=5)
            domains = [(process / 'attr/current').read_text().strip('\0\n').split(':')[2:3]
                       for process in (helper, check)]
            login_manager('kill', '--kill-whom=main', '--signal=STOP')
            try:
                signal.pidfd_send_signal(caller, signal.SIGKILL)
                require(select.select([pin], (), (), 10)[0], 'entry-check-outlived-its-attempt')
            finally:
                login_manager('restart')
            return domains
        finally:
            os.close(caller)
    finally:
        if not exited(pin):
            signal.pidfd_send_signal(pin, signal.SIGKILL)
        os.close(pin)


def process_state(process):
    return (process / 'stat').read_text().rsplit(')', 1)[1].split()[0]


def greeter_shown():
    session = guest.run(['loginctl', 'show-seat', 'seat0', '--property=ActiveSession', '--value'], timeout=10)
    return bool(session) and guest.run(
        ['loginctl', 'show-session', session, '--property=Class', '--value'], timeout=10) == 'greeter'


class EntryWitness:
    """Armed before authentication; records times on the guest's monotonic clock."""

    def __init__(self, uid, process, *, plasma, retained, cancel=None):
        self.uid, self.plasma, self.retained, self.cancel = uid, plasma, retained, cancel
        self.pin = os.pidfd_open(process.pid)
        self.exited = self.usable = self.cancelled = self.error = None
        self.stop = threading.Event()
        watches = (self._exit, self._desktop, *((self._cancel,) if cancel else ()))
        self.threads = [threading.Thread(target=self._watch, args=(watch,), daemon=True) for watch in watches]

    def __enter__(self):
        for thread in self.threads:
            thread.start()
        return self

    def __exit__(self, *_exc):
        self.stop.set()
        for thread in self.threads:
            thread.join(timeout=15)
        os.close(self.pin)
        require(not any(thread.is_alive() for thread in self.threads), 'witness-not-stopped')

    def _watch(self, step):
        try:
            while not self.stop.is_set() and not step():
                pass
        except Exception as error:  # Raised again by the caller.
            self.error = error

    def _exit(self):
        if select.select([self.pin], (), (), 0.2)[0]:
            self.exited = time.monotonic_ns() // 1000
            return True
        return False

    def _desktop(self):
        current = desktop_session(self.uid, plasma=self.plasma)
        if self.retained is not None:
            require(current is not None and current[:2] == self.retained, 'retained-session-replaced')
        if current is not None and current[2:] == ('no', 'yes'):
            self.usable = (time.monotonic_ns() // 1000, current[:2])
            return True
        time.sleep(0.05)
        return False

    def _cancel(self):
        self.cancelled = cancel_entry_check(self.cancel)
        time.sleep(0.005)
        return self.cancelled is not None

    def result(self):
        if self.error is not None:
            raise self.error
        return self.usable


@contextmanager
def account_date(account, option, value):
    """Set one of the account's native dates, then restore it."""
    index = {'--lastday': 2, '--expiredate': 7}[option]

    def current():
        fields = guest.run(['getent', 'shadow', account.pw_name], timeout=10).strip().split(':')
        require(len(fields) == 9 and fields[0] == account.pw_name, 'shadow-entry')
        return fields[index]

    original = current()
    require(original != value, 'account-date-already-set')
    guest.run(['chage', option, value, account.pw_name], timeout=30)
    try:
        require(current() == value, 'account-date-not-set')
        yield
    finally:
        guest.run(['chage', option, original or '-1', account.pw_name], timeout=30)
        require(current() == original, 'account-date-not-restored')


def entry_ordering(record, enter):
    """A fresh entry, then returns to the same retained desktop; on Plasma each follows refusals."""
    guest.guard()
    guest.enable_diagnostics()
    accounts = provision_native(BLOCKED)
    provision_native(HARD_BLOCKED)
    provision_native(ALLOWED)
    child, other, parent = (accounts[role] for role in ('child', 'other', 'parent'))
    account = pwd.getpwuid(child)
    target, _, desktop_id = native_paths(BLOCKED)
    hard_target, _, hard_id = native_paths(HARD_BLOCKED)
    allowed, _, _ = native_paths(ALLOWED)
    kiosk = json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid']
    manager = Path('/etc/systemd/system/display-manager.service').resolve(strict=True).name
    require(manager in ('sddm.service', guest.PLASMA_LOGIN, 'gdm.service', 'gdm3.service'), 'display-manager')
    plasma = manager in ('sddm.service', guest.PLASMA_LOGIN)
    service = guest.plasma_login_service() if plasma else 'gdm-password'

    def stage(name):
        return validation_stage('entry-ordering', name, record=record)

    def desktop():
        return desktop_session(child, plasma=plasma)

    def policy():
        return account_states((child,))[child][1:]

    baseline = account_states(accounts.values())
    peers = {uid: baseline[uid] for uid in (other, parent)}
    require(desktop() is None and baseline[child][1:4] == (0, 0, [0, 0]), 'requires-clean-account')

    with PersistentCaller(parent) as admin:
        def request(method, signature='(u)', *args):
            def attempt():
                reply = admin.call(method, signature, (child, *args))
                return None if reply.get('error') == BUSY else reply
            return accepted(wait_for(attempt, 'entry-ordering:broker-busy:' + method, timeout=30),
                            category='entry-ordering:' + method)

        original = request('GetPreferences')[0]
        preferences = json.loads(original)
        require(not preferences['apps'] and preferences['parent_control_enabled'] is False,
                'requires-clean-policy')
        original_minutes = preferences['daily_time_limit_minutes']
        preferences.update(parent_control_enabled=True, daily_time_limit_minutes=DAILY_MINUTES,
                           apps={identity: {'state': state, 'targets': [str(path)], 'patterns': [],
                                            'user_saved_match_rule': False}
                                 for identity, state, path in ((desktop_id, 'conditional', target),
                                                               (hard_id, 'permanent', hard_target))})

        try:
            with stage('prepare'):
                catalog = {item[0]: item[4] for item in request('ListApplications')[0]}
                require(catalog.get(desktop_id) == [str(target)] and catalog.get(hard_id) == [str(hard_target)],
                        'application-catalog')
                request('SetParentControl', '(ubu)', True, DAILY_MINUTES)
                request('SetPreferences', '(us)', json.dumps(preferences))

            with (running_app(other, target) as (peer_app, _peer),
                  running_app(child, allowed) as (control_app, _control)):
                def controls_survive():
                    require(peer_app.poll() is None and control_app.poll() is None,
                            'peer-or-allowed-app-closed')
                    observe_launch(child, False, HARD_BLOCKED)

                def approve_soft_time():
                    with PersistentCaller(kiosk) as station:
                        approve(station, accounts, allow_soft=True)

                @contextmanager
                def pinned_app():
                    """Open under real soft-app time, then let only that time end."""
                    approve_soft_time()
                    with running_app(child, target) as (app, _identity):
                        expiry = grant(child, 6)
                        wait_for_grant_expiry(expiry)
                        request('SetPreferences', '(us)', json.dumps(preferences))
                        state = policy()
                        issued, duration = state[2]
                        filtered, blocked = state[3]
                        require(duration == 6 and issued + duration == expiry <= time.time()
                                and not filtered and set(blocked) == {str(target), str(hard_target)}
                                and app.poll() is None, 'expired-soft-time-and-open-app')
                        observe_launch(child, False, BLOCKED)
                        controls_survive()
                        yield app, state

                def refused(operation, app, state, steps, *, native=None, cancel=None):
                    """The right password opens nothing and leaves the app, time and blocks alone."""
                    before, cursor = desktop() or (), journal_cursor()
                    with EntryWitness(child, app, plasma=plasma, retained=before[:2] or None,
                                      cancel=cancel) as witness:
                        enter(operation)
                        if cancel is not None:
                            wait_for(lambda: witness.result() or witness.cancelled,
                                     'entry-ordering:entry-check-not-cancelled', timeout=60)
                    lines = journal_lines(cursor)
                    require(witness.result() is None and witness.exited is None and app.poll() is None,
                            'refused-entry-opened-desktop-or-closed-app')
                    require([item[1:] for item in helper_steps(lines)] == [(*step, service) for step in steps],
                            'refusal-helper-record')
                    require(native is None or any(re.fullmatch(rf'pam_unix\({service}:account\): {native}', message)
                                                  for _, message in lines), 'account-validation-not-first')
                    require((desktop() or ())[:3] == before[:3] and policy() == state
                            and account_states(peers) == peers, 'refusal-changed-state')
                    controls_survive()
                    record('onpc.entry-ordering.' + operation, json.dumps({
                        'service': service, 'steps': steps, 'app_open': True, 'retained': bool(before),
                        'cancelled_domains': witness.cancelled}, sort_keys=True))
                    return witness.cancelled

                def entered(operation, app, state, retained, step):
                    """Enter once; the app closes before the helper releases input."""
                    cursor = journal_cursor()
                    with EntryWitness(child, app, plasma=plasma, retained=retained) as witness:
                        enter(operation)
                        wait_for(lambda: witness.result() and witness.exited,
                                 'entry-ordering:desktop-or-app-exit-missing', timeout=90)
                    usable, session = witness.result()
                    require(app.wait(timeout=15) == -signal.SIGKILL, 'wrong-app-exit')
                    steps = helper_steps(journal_lines(cursor))
                    entering = [item for item in steps if item[1] == step]
                    require(steps and all(item[2:] == ('accepted', service) for item in steps)
                            and len(entering) == 1, 'helper-record')
                    released = entering[0][0]
                    require(witness.exited < released < usable, 'closure-after-input')
                    names = ('User', 'Service', 'Type', 'Desktop', 'Remote')
                    properties = guest.parse_properties(guest.run(
                        ['loginctl', 'show-session', session[0], *(f'--property={name}' for name in names)],
                        timeout=10), names, category='entry-ordering:session-properties')
                    record('onpc.entry-ordering.session.' + operation, json.dumps(
                        {**properties, 'User': 'child' if properties['User'] == str(child) else 'other'},
                        sort_keys=True))
                    require(properties == {'User': str(child), 'Service': service, 'Type': 'wayland',
                                           'Desktop': properties['Desktop'], 'Remote': 'no'}
                            and (properties['Desktop'] == 'KDE' if plasma
                                 else properties['Desktop'] in GNOME_DESKTOPS), 'session-identity')
                    observe_launch(child, False, BLOCKED)
                    observe_launch(child, True, ALLOWED)
                    observe_launch(other, True, BLOCKED)
                    controls_survive()
                    require(policy() == state and account_states(peers) == peers, 'entry-changed-time-or-blocks')
                    record('onpc.entry-ordering.' + operation, json.dumps({
                        'service': service, 'step': step, 'desktop': properties['Desktop'],
                        'retained': retained is not None,
                        'closed_before_release_ms': round((released - witness.exited) / 1000, 1),
                        'released_before_usable_ms': round((usable - released) / 1000, 1),
                    }, sort_keys=True))
                    return session

                def lock():
                    # A fresh Plasma desktop answers logind's lock request only
                    # once its locker is ready; the shared lock waits for that.
                    guest.run(['/usr/bin/python3', '-I', str(guest.PAYLOAD / 'session-control'),
                               'child-plasma-lock'] if plasma else
                              ['loginctl', 'lock-session', session[0]], timeout=240)
                    wait_for(lambda: desktop()[:3] == (*session, 'yes'),
                             'entry-ordering:desktop-not-locked', timeout=90)

                with stage('fresh-entry'), pinned_app() as (app, state):
                    require(desktop() is None, 'unexpected-desktop-before-login')
                    if plasma:
                        with (temporary_password(child, renewed=True) as password,
                              account_date(account, '--lastday', '0')):
                            cursor = journal_cursor()
                            # The child must still sign in with the changed password.
                            require(pam_password_status(child, password, service=service, renewed=FixturePassword())
                                    == PAM_PERM_DENIED and any(
                                        message.endswith('password renewed outcome=reauthentication-required')
                                        for _, message in journal_lines(cursor)), 'renewal-admitted-the-child')
                        helper, check = refused('ordering-child-cancelled', app, state,
                                                [AUTHENTICATED, ('account', 'accepted')], cancel=service)
                        # SELinux starts the entry check in the account's domain.
                        require((helper != check) == Path('/sys/fs/selinux/enforce').exists(),
                                'cancelled-check-domain')
                        # A new broker has not observed the greeter on screen.
                        wait_for(greeter_shown, 'entry-ordering:greeter-not-restarted')
                        guest.activate_broker(restart=True)
                        refused('ordering-child-unobserved', app, state,
                                [AUTHENTICATED, ('account', 'denied-check-error')])
                        # Last at its greeter, which then takes no other sign-in: neither
                        # Plasma login manager answers a renewal's three prompts.
                        with account_date(account, '--lastday', '0'):
                            refused('ordering-child-renewal', app, state, [AUTHENTICATED],
                                    native=r'expired password for user \S+ .*')
                    session = entered('ordering-child-login', app, state, None, 'entry')

                with stage('retained-entry'):
                    lock()
                    with pinned_app() as (app, state):
                        if plasma:
                            with account_date(account, '--expiredate', '1'):
                                refused('ordering-child-expired', app, state, [AUTHENTICATED],
                                        native=r'account \S+ has expired.*')
                        entered('ordering-child-return', app, state, session, 'account')

                if plasma:
                    with stage('granted-return'):
                        lock()
                        request('SetParentControl', '(ubu)', True, 0)
                        refused('ordering-child-zero', control_app, policy(), [('authentication', 'denied-no-time')])
                        approve_soft_time()
                        state, cursor = policy(), journal_cursor()
                        enter('ordering-child-granted')
                        wait_for(lambda: desktop() == (*session, 'no', 'yes'),
                                 'entry-ordering:grant-not-admitted', timeout=90)
                        require([item[1:] for item in helper_steps(journal_lines(cursor))]
                                == [(*AUTHENTICATED, service), ('account', 'accepted', service)]
                                and policy() == state, 'grant-changed-at-entry')
                        observe_launch(child, True, BLOCKED)
                        controls_survive()
        finally:
            with stage('restoration'):
                try:
                    request('RevokeOneTimeGrant')
                    request('SetParentControl', '(ubu)', False, original_minutes)
                    request('SetPreferences', '(us)', original)
                    require(request('GetPreferences')[0] == original and account_states(peers) == peers
                            and policy() == baseline[child][1:],
                            'original-policy-not-restored')
                finally:
                    current = desktop()
                    if current is not None:
                        if current[2:] == ('no', 'yes'):
                            sign_out(account, plasma=plasma)
                        else:
                            guest.run(['loginctl', 'terminate-session', current[0]], timeout=30)
                        wait_for(lambda: desktop() is None, 'entry-ordering:desktop-not-signed-out')
