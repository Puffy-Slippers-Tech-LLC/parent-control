"""Order installed desktop entry against the child's first usable input (system 329).

One child app is pinned before entry, as in system 324, but without any fault.
Watchers armed before authentication record the app's exit and the first time
logind reports the desktop active and unlocked. The sign-in helper's journal
record of the step that entered the desktop must fall between the two.
On Plasma a correct password for an expired account must leave the app and
grant alone on the return through the greeter.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import pwd
import re
import select
import signal
import threading
import time

import system_guest as guest
from system_assertions import accepted, account_states, validation_stage
from system_caller import PersistentCaller
from system_enforcement import native_paths, observe_launch, provision_native, sign_out
from system_entry_retry import desktop_session, running_app
from system_graphical_expiry import wait_for
from system_saved_time_lock import approve
from system_session_expiry import grant, wait_for_grant_expiry

BLOCKED = 'trusted-hard'
ALLOWED = 'command'
DAILY_MINUTES = 600
BUSY = guest.BUS + '.Error.Busy'
HELPER_LINE = re.compile(r'onpc\.session-limit (authentication|account|entry) outcome=(\S+) '
                         r'service=(\S+) target=\[Child user\]')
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


class EntryWitness:
    """Armed before authentication; records times on the guest's monotonic clock."""

    def __init__(self, uid, process, *, plasma, retained):
        self.uid, self.plasma, self.retained = uid, plasma, retained
        self.pin = os.pidfd_open(process.pid)
        self.exited = self.usable = self.error = None
        self.stop = threading.Event()
        self.threads = [threading.Thread(target=self._watch, args=(watch,), daemon=True)
                        for watch in (self._exit, self._desktop)]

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

    def result(self):
        if self.error is not None:
            raise self.error
        return self.usable


@contextmanager
def expired_account(account):
    def expiry():
        fields = guest.run(['getent', 'shadow', account.pw_name], timeout=10).strip().split(':')
        require(len(fields) == 9 and fields[0] == account.pw_name, 'shadow-entry')
        return fields[7]

    require(expiry() == '', 'requires-unexpired-account')
    guest.run(['usermod', '--expiredate', '1', account.pw_name], timeout=30)
    try:
        require(expiry() == '1', 'account-not-expired')
        yield
    finally:
        guest.run(['usermod', '--expiredate', '', account.pw_name], timeout=30)
        require(expiry() == '', 'account-expiry-not-restored')


def entry_ordering(record, enter):
    """Fresh entry, then a refused and a successful return on the same retained desktop."""
    guest.guard()
    guest.enable_diagnostics()
    accounts = provision_native(BLOCKED)
    provision_native(ALLOWED)
    child, other, parent = (accounts[role] for role in ('child', 'other', 'parent'))
    account = pwd.getpwuid(child)
    target, _, desktop_id = native_paths(BLOCKED)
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
                           apps={desktop_id: {'state': 'conditional', 'targets': [str(target)],
                                              'patterns': [], 'user_saved_match_rule': False}})

        try:
            with stage('prepare'):
                targets = [item[4] for item in request('ListApplications')[0] if item[0] == desktop_id]
                require(targets == [[str(target)]], 'application-catalog')
                request('SetParentControl', '(ubu)', True, DAILY_MINUTES)
                request('SetPreferences', '(us)', json.dumps(preferences))

            with (running_app(other, target) as (peer_app, _peer),
                  running_app(child, allowed) as (control_app, _control)):
                def controls_survive():
                    require(peer_app.poll() is None and control_app.poll() is None,
                            'peer-or-allowed-app-closed')

                @contextmanager
                def pinned_app():
                    """Open under real soft-app time, then let only that time end."""
                    with PersistentCaller(kiosk) as station:
                        approve(station, accounts, allow_soft=True)
                    with running_app(child, target) as (app, _identity):
                        expiry = grant(child, 6)
                        wait_for_grant_expiry(expiry)
                        request('SetPreferences', '(us)', json.dumps(preferences))
                        state = account_states((child,))[child][1:]
                        issued, duration = state[2]
                        require(duration == 6 and issued + duration == expiry <= time.time()
                                and state[3] == [False, [str(target)]] and app.poll() is None,
                                'expired-soft-time-and-open-app')
                        observe_launch(child, False, BLOCKED)
                        controls_survive()
                        yield app, state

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
                    require(account_states((child,))[child][1:] == state and account_states(peers) == peers,
                            'entry-changed-time-or-blocks')
                    record('onpc.entry-ordering.' + operation, json.dumps({
                        'service': service, 'step': step, 'desktop': properties['Desktop'],
                        'retained': retained is not None,
                        'closed_before_release_ms': round((released - witness.exited) / 1000, 1),
                        'released_before_usable_ms': round((usable - released) / 1000, 1),
                    }, sort_keys=True))
                    return session

                with stage('fresh-entry'), pinned_app() as (app, state):
                    require(desktop() is None, 'unexpected-desktop-before-login')
                    session = entered('ordering-child-login', app, state, None, 'entry')

                with stage('retained-entry'):
                    # A fresh Plasma desktop answers logind's lock request only
                    # once its locker is ready; the shared lock waits for that.
                    guest.run(['/usr/bin/python3', '-I', str(guest.PAYLOAD / 'session-control'),
                               'child-plasma-lock'] if plasma else
                              ['loginctl', 'lock-session', session[0]], timeout=240)
                    wait_for(lambda: desktop()[:3] == (*session, 'yes'),
                             'entry-ordering:desktop-not-locked', timeout=90)
                    with pinned_app() as (app, state):
                        if plasma:
                            cursor = journal_cursor()
                            with expired_account(account), EntryWitness(
                                    child, app, plasma=plasma, retained=session) as witness:
                                enter('ordering-child-expired')
                            lines = journal_lines(cursor)
                            require(witness.result() is None and witness.exited is None
                                    and app.poll() is None, 'expired-account-entered-or-closed-app')
                            require(any(re.fullmatch(rf'pam_unix\({service}:account\): account \S+ has expired.*',
                                                     message) for _, message in lines)
                                    and not any(item[1] in ('account', 'entry') for item in helper_steps(lines)),
                                    'account-validation-not-first')
                            require(desktop()[:3] == (*session, 'yes')
                                    and account_states((child,))[child][1:] == state, 'refusal-changed-state')
                            observe_launch(child, False, BLOCKED)
                            controls_survive()
                            record('onpc.entry-ordering.ordering-child-expired', json.dumps(
                                {'service': service, 'app_open': True, 'locked': True}, sort_keys=True))
                        entered('ordering-child-return', app, state, session, 'account')
        finally:
            with stage('restoration'):
                try:
                    request('RevokeOneTimeGrant')
                    request('SetParentControl', '(ubu)', False, original_minutes)
                    request('SetPreferences', '(us)', original)
                    require(request('GetPreferences')[0] == original and account_states(peers) == peers
                            and account_states((child,))[child][1:] == baseline[child][1:],
                            'original-policy-not-restored')
                finally:
                    current = desktop()
                    if current is not None:
                        if current[2:] == ('no', 'yes'):
                            sign_out(account, plasma=plasma)
                        else:
                            guest.run(['loginctl', 'terminate-session', current[0]], timeout=30)
                        wait_for(lambda: desktop() is None, 'entry-ordering:desktop-not-signed-out')
