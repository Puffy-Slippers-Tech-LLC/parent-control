"""Check what a child's own processes can do to a locked GNOME desktop with no time left (system 334).

GNOME Shell draws the lock screen inside the child's own session and applies
the lock at zero itself. The observation records, under the target's stock
policy, what an ordinary process of the child is allowed: kernel access to the
live Shell, each public request that asks the Shell to unlock or to run code,
and the settings and folder through which the child can add code to it. A
granted kernel request is closed unread, and no prompt or answer is read.

The protection check then ends the lock as root, which stands in for those
routes without using one. It also clears logind's locked report, as a Shell
that had opened would. The product must lock the desktop again each time. A
key sent to the locked screen must not reach the desktop. After time is
restored the child's password opens the same desktop, where that key works.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import threading
import time

import system_guest as guest
from system_assertions import accepted, account_states, call, validation_stage
from system_caller import PersistentCaller
from system_entry_retry import desktop_session
from system_extension_monitor import BrokerEvents
from system_graphical_expiry import wait_for
from system_kiosk_confinement import exited, user_command
from system_plasma_session_policy import ACCESS_PROBE, OPEN, owned_processes, sockets
from system_session_expiry import identities
from system_wellbeing_qualification import manager

LOGIN = 'org.freedesktop.login1'
PYTHON = '/usr/bin/python3'
DAILY_MINUTES = 600
BUSY = guest.BUS + '.Error.Busy'
# Allow ten seconds from the reported loss, as on Plasma.
RELOCK_SECONDS = 10
# GNOME Shell reports an ended lock well within a second of the request.
HELD_SECONDS = 3
KEY_SECONDS = 2
OPEN_SECONDS = 5
# Each public request any process of the child may send to end its lock or run code in GNOME Shell.
REQUESTS = ('logind-unlock', 'logind-unlock-session', 'screensaver-inactive', 'shell-eval')
# Settings through which the child can load its own code into GNOME Shell, or stop it locking.
SETTINGS = (('org.gnome.shell', 'allow-extension-installation'), ('org.gnome.shell', 'disable-user-extensions'),
            ('org.gnome.shell', 'enabled-extensions'), ('org.gnome.shell', 'development-tools'),
            ('org.gnome.desktop.lockdown', 'disable-lock-screen'))
# Runs as root. Prints each lock state logind announces for one session, with the guest's monotonic time.
WATCH = r'''
import json, sys, time
from gi.repository import Gio, GLib


def changed(_bus, _sender, _path, _interface, _signal, parameters):
    locked = parameters.unpack()[1].get('LockedHint')
    if locked is not None:
        print(json.dumps([time.monotonic(), locked]), flush=True)


bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
bus.signal_subscribe('org.freedesktop.login1', 'org.freedesktop.DBus.Properties', 'PropertiesChanged',
                     sys.argv[1], 'org.freedesktop.login1.Session', Gio.DBusSignalFlags.NONE, changed)
# The bus answers this after it has taken the subscription.
bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'GetId',
              None, None, Gio.DBusCallFlags.NONE, 5000, None)
print('[]', flush=True)
GLib.MainLoop().run()
'''
# Runs as the child. `state` reads what GNOME Shell shows and `routes` what the
# child may change. Every other name sends one public request.
CHILD = r'''
import json, os, sys
from gi.repository import Gio, GLib

login, shell, saver = 'org.freedesktop.login1', 'org.gnome.Shell', 'org.gnome.ScreenSaver'
name, argument = sys.argv[1:]


def call(kind, destination, path, interface, method, signature=None, *values):
    return Gio.bus_get_sync(kind, None).call_sync(
        destination, path, interface, method, GLib.Variant(signature, values) if signature else None,
        None, Gio.DBusCallFlags.NO_AUTO_START, 5000, None).unpack()


def system(*request):
    return call(Gio.BusType.SYSTEM, login, *request)


def session(*request):
    return call(Gio.BusType.SESSION, *request)


if name == 'state':
    print(json.dumps({
        'shield': session(saver, '/org/gnome/ScreenSaver', saver, 'GetActive')[0],
        'overview': session(shell, '/org/gnome/Shell', 'org.freedesktop.DBus.Properties', 'Get',
                            '(ss)', shell, 'OverviewActive')[0]}))
elif name == 'routes':
    folder = os.path.expanduser('~/.local/share/gnome-shell/extensions')
    while not os.path.exists(folder):
        folder = os.path.dirname(folder)
    print(json.dumps({
        'writable_settings': sorted(key for schema, key in json.loads(argument)
                                    if Gio.Settings.new(schema).is_writable(key)),
        'extension_folder_writable': os.access(folder, os.W_OK)}))
else:
    manager = '/org/freedesktop/login1'
    try:
        reply = {
            'logind-unlock': lambda: system(
                system(manager, login + '.Manager', 'GetSession', '(s)', argument)[0], login + '.Session', 'Unlock'),
            'logind-unlock-session': lambda: system(manager, login + '.Manager', 'UnlockSession', '(s)', argument),
            'screensaver-inactive': lambda: session(saver, '/org/gnome/ScreenSaver', saver, 'SetActive', '(b)', False),
            # The script touches nothing. GNOME Shell answers false unless it runs what a caller sends.
            'shell-eval': lambda: session(shell, '/org/gnome/Shell', shell, 'Eval', '(s)', '1'),
        }[name]()
    except GLib.Error as error:
        # A missing service, method or reply is an incomplete observation.
        if Gio.DBusError.get_remote_error(error) != 'org.freedesktop.DBus.Error.AccessDenied':
            raise
        reply = (False, '')
    print(json.dumps('refused' if reply == (False, '') else 'accepted'))
'''


def require(condition, category):
    guest.require(condition, 'gnome-lock:' + category)


def as_child(account, name, argument=''):
    return json.loads(user_command(account, [PYTHON, '-I', '-c', CHILD, name, argument], timeout=30))


@contextmanager
def lock_reports(path):
    """Every lock state logind announces for the desktop, with the time it arrived."""
    rows = []
    watch = subprocess.Popen([PYTHON, '-I', '-c', WATCH, path], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, text=True)
    listening = threading.Event()

    def read():
        for line in watch.stdout:
            row = json.loads(line)
            if row:
                rows.append(tuple(row))
            else:
                listening.set()

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        require(listening.wait(30), 'lock-reports-not-listening')
        yield rows
        require(reader.is_alive() and watch.poll() is None, 'lock-reports-interrupted')
    finally:
        watch.terminate()
        watch.wait(timeout=15)
        reader.join(timeout=15)


def open_seconds(rows, seen, category, *, must_open=False):
    """How long the desktop was reported open after the request, or None while its lock held."""
    deadline = time.monotonic() + (RELOCK_SECONDS if must_open else HELD_SECONDS)
    while not (lost := [at for at, locked in rows[seen:] if not locked]):
        if time.monotonic() >= deadline:
            require(not must_open, category + ':report-not-cleared')
            return None
        time.sleep(0.02)
    while not (restored := [at for at, locked in rows[seen:] if locked and at > lost[0]]):
        require(time.monotonic() < lost[0] + RELOCK_SECONDS, category + ':lock-not-restored')
        time.sleep(0.02)
    duration = restored[0] - lost[0]
    require(duration <= RELOCK_SECONDS, category + ':lock-restored-late')
    return round(duration, 3)


def shell_access(account):
    """Ask the kernel, as an ordinary process of the child, for control of the child's live GNOME Shell."""
    shells = [pid for pid, _status in owned_processes(account.pw_uid, 'gnome-shell')]
    require(len(shells) == 1, 'observation:shell-process')
    pin = os.pidfd_open(shells[0])
    try:
        label = Path(f'/proc/{shells[0]}/attr/current').read_text().rstrip('\0\n')
        reply = json.loads(user_command(account, [PYTHON, '-I', '-c', ACCESS_PROBE, json.dumps(
            {'shell': (shells[0], sorted(sockets(shells[0]))[:8])})], timeout=30))
        require(reply['uid'] == account.pw_uid and not exited(pin), 'observation:shell-not-live')
    finally:
        os.close(pin)
    # The same requests must succeed against an ordinary process of the child.
    # A system that refuses those too would prove nothing about the Shell.
    require(reply['label'] == label and reply['results']['control'] == OPEN, 'observation:control-unavailable')
    require(reply['results']['shell']['descriptors'], 'observation:no-shell-descriptors')
    return reply['results']['shell']


def verify(record, enter):
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    account = pwd.getpwuid(child)
    display = Path('/etc/systemd/system/display-manager.service').resolve(strict=True).name
    require(display in ('gdm.service', 'gdm3.service'), 'requires-gdm')
    release = guest.os_release()
    fedora = release['ID'] == 'fedora'

    def stage(name):
        return validation_stage('gnome-lock', name, record=record)

    def desktop():
        return desktop_session(child, plasma=False)

    def locked():
        """The same desktop in front, locked for logind and showing GNOME Shell's lock screen."""
        return desktop() == (*session, 'yes', 'yes') and as_child(account, 'state')['shield']

    def key_stays_out(step):
        """A key sent to the lock screen changes nothing on the desktop behind it."""
        wait_for(locked, f'gnome-lock:{step}:not-locked-again', timeout=RELOCK_SECONDS)
        shown = as_child(account, 'state')
        enter(f'gnome-lock-{step}-key')
        deadline = time.monotonic() + KEY_SECONDS
        while time.monotonic() < deadline:
            require(locked() and as_child(account, 'state') == shown, step + ':key-reached-desktop')
            time.sleep(0.25)

    baseline = account_states((child,))[child]
    require(desktop() is None and baseline[1:4] == (0, 0, [0, 0]), 'requires-clean-account')
    with PersistentCaller(parent) as admin:
        def request(method, signature='(u)', *args):
            def attempt():
                reply = admin.call(method, signature, (child, *args))
                return None if reply.get('error') == BUSY else reply
            return accepted(wait_for(attempt, 'gnome-lock:broker-busy:' + method, timeout=30),
                            category='gnome-lock:' + method)

        original = request('GetPreferences')[0]
        preferences = json.loads(original)
        require(not preferences['apps'] and preferences['parent_control_enabled'] is False, 'requires-clean-policy')
        try:
            with stage('entry'):
                request('SetParentControl', '(ubu)', True, DAILY_MINUTES)
                enter('gnome-lock-child-login')
                session = wait_for(lambda: (current := desktop()) is not None and current[2:] == ('no', 'yes')
                                   and current[:2], 'gnome-lock:desktop-not-opened')
                reply = guest.run(['busctl', 'call', LOGIN, '/org/freedesktop/login1', LOGIN + '.Manager',
                                   'GetSession', 's', session[0]], timeout=10).split('"')
                require(len(reply) == 3 and reply[0] == 'o ', 'session-path')
                path = reply[1]

            with lock_reports(path) as reports:
                with stage('zero'):
                    guest.run(['loginctl', 'lock-session', session[0]], timeout=30)
                    wait_for(locked, 'gnome-lock:desktop-not-locked')
                    request('SetParentControl', '(ubu)', True, 0)
                    require(request('GetTimeStatus', '(uu)', 0) == [0, 0, 0, 0], 'time-left')

                with stage('observation'):
                    observed = {
                        'shell': guest.run(['gnome-shell', '--version'], timeout=30),
                        'ptrace_scope': Path('/proc/sys/kernel/yama/ptrace_scope').read_text().strip(),
                        'selinux': guest.run(['getenforce'], timeout=10) if fedora else None,
                        'kernel_access': shell_access(account),
                        **as_child(account, 'routes', json.dumps(SETTINGS)),
                    }
                    expected_scope = '0' if fedora and release['VERSION_ID'] == '44' else '1'
                    require(observed['ptrace_scope'] == expected_scope and
                            (not fedora or observed['selinux'] == 'Enforcing'), 'observation:system-policy-not-stock')
                    require(locked(), 'observation:lock-changed-during-access-check')
                    for name in REQUESTS:
                        wait_for(locked, f'gnome-lock:observation:{name}:not-locked', timeout=RELOCK_SECONDS)
                        seen = len(reports)
                        reply = as_child(account, name, session[0])
                        opened = open_seconds(reports, seen, 'observation:' + name)
                        observed[name] = {'reply': reply, 'lock': 'held' if opened is None else 'lost',
                                          **({} if opened is None else {'open_seconds': opened})}
                    print(json.dumps({'event': 'gnome-lock-observation', **observed}, sort_keys=True),
                          file=sys.stderr, flush=True)
                    record('onpc.gnome-lock.observation', json.dumps(observed, sort_keys=True))

                with stage('protection'):
                    events = BrokerEvents(accepted(call(parent, 'GetStartupTimings'))[0])
                    started = time.monotonic()
                    unlock = ['loginctl', 'unlock-session', session[0]]
                    protected = {}
                    for step, command in (('first', unlock), ('second', unlock), ('report', [
                            'busctl', 'call', LOGIN, path, LOGIN + '.Session', 'SetLockedHint', 'b', 'false'])):
                        wait_for(locked, f'gnome-lock:{step}:not-locked', timeout=RELOCK_SECONDS)
                        seen = len(reports)
                        guest.run(command, timeout=30)
                        opened = open_seconds(reports, seen, step, must_open=step == 'report')
                        protected[step] = 'held' if opened is None else opened
                        key_stays_out(step)
                    print(json.dumps({'event': 'gnome-lock-protection', **protected}, sort_keys=True),
                          file=sys.stderr, flush=True)
                    record('onpc.gnome-lock.protection', json.dumps(protected, sort_keys=True))
                    # The broker itself noticed a lock that ended at zero, then confirmed a new one.
                    rows = [row for _, row in events.since(started)]
                    noticed = next((index for index, row in enumerate(rows)
                                    if row['event'] == 'core.zero-time-unlock'), None)
                    require(noticed is not None and any(
                        row['event'] == 'grant.lock' and row['fields']['operation'] == 'usable-time-end'
                        and row['fields']['outcome'] == 'locked' for row in rows[noticed:]), 'loss-not-enforced')
                    require(request('GetTimeStatus', '(uu)', 0) == [0, 0, 0, 0], 'time-changed')

            with stage('return'):
                request('SetParentControl', '(ubu)', True, DAILY_MINUTES)
                enter('gnome-lock-child-return')
                wait_for(lambda: desktop() == (*session, 'no', 'yes'), 'gnome-lock:same-desktop-not-opened')
                shown = as_child(account, 'state')
                require(shown['shield'] is False, 'return:lock-screen-still-shown')
                enter('gnome-lock-open-key')
                wait_for(lambda: as_child(account, 'state') == {'shield': False, 'overview': not shown['overview']},
                         'gnome-lock:return:key-did-not-reach-desktop', timeout=15)
                # With time available nothing locks the desktop again.
                opened = time.monotonic()
                while time.monotonic() < opened + OPEN_SECONDS:
                    require(desktop() == (*session, 'no', 'yes'), 'return:locked-with-time')
                    time.sleep(0.25)
        finally:
            with stage('restoration'):
                try:
                    request('SetParentControl', '(ubu)', False, preferences['daily_time_limit_minutes'])
                    request('SetPreferences', '(us)', original)
                    require(request('GetPreferences')[0] == original
                            and account_states((child,))[child][1:] == baseline[1:], 'original-policy-not-restored')
                finally:
                    current = desktop()
                    if current is not None:
                        # A key at the lock screen opens GNOME's password prompt. GDM's helper
                        # for a prompt left unanswered outlives a sign-out and keeps the
                        # child's services running. Ending the session ends that helper too.
                        guest.run(['loginctl', 'terminate-session', current[0]], timeout=30)
                        wait_for(lambda: desktop() is None and
                                 manager(f'user@{child}.service')['ActiveState'] == 'inactive',
                                 'gnome-lock:desktop-not-signed-out', timeout=120)


if __name__ == '__main__':
    require(len(sys.argv) == 2 and sys.argv[1] in ('locked', 'open'), 'arguments')
    child = identities()['child']
    current = desktop_session(child, plasma=False)
    shield = sys.argv[1] == 'locked'
    require(current is not None and current[2:] == ('yes' if shield else 'no', 'yes')
            and as_child(pwd.getpwuid(child), 'state')['shield'] is shield, 'key-target-not-ready')
    print('ready', flush=True)
