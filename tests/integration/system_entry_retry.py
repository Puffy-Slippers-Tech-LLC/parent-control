"""Exercise unattended installed app closure after real desktop entry."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import pwd
import re
import select
import signal
import stat
import subprocess
import time

import system_guest as guest
from product_logs import read_events
from system_assertions import accepted, account_states, call, validation_stage
from system_caller import PersistentCaller, pinned_process_subject
from system_enforcement import READY, native_paths, observe_launch, provision_native, sign_out
from system_extension_login import reload_broker
from system_extension_monitor import invocation
from system_graphical_expiry import wait_for
from system_product_failures import allow_product_fault
from system_saved_time_lock import approve
from system_session_expiry import grant, wait_for_grant_expiry

BLOCKED = 'trusted-hard'
ALLOWED = 'command'
DAILY_MINUTES = 600
DROP_INS = Path('/run/systemd/system') / (guest.BROKER + '.d')
OVERRIDE = DROP_INS / '90-onpc-entry-retry.conf'
FAULT = DROP_INS / 'onpc-entry-retry-target.json'
BUS_RULE = Path('/etc/dbus-1/system.d/90-onpc-entry-retry.conf')
BUS_DENIED = 'org.freedesktop.DBus.Error.AccessDenied'
BUSY = guest.BUS + '.Error.Busy'

# Run the shipped launcher, including its boot/trust checks, under the existing
# unit sandbox. Change only the real terminator's signal for the owned witness.
# Removing the trigger restores signaling with the same broker invocation.
SIGNAL_OVERRIDE = '''\
import builtins
import errno
import json
from pathlib import Path
import runpy
import signal
import sys

def import_for_launcher(name, *args, **kwargs):
    module = builtins.__import__(name, *args, **kwargs)
    if name != 'oh_no_parent_control.service':
        return module
    production_dependencies = module.production_dependencies

    def dependencies(bus):
        installed = production_dependencies(bus)
        real_signal = installed.running_apps._pidfd_send_signal

        def refuse_owned(pidfd, sig, info, flags):
            try:
                pid, start, uid, exe = json.loads(Path(FAULT_FILE).read_text())
                fields = dict(line.split(':', 1) for line in
                              Path(f'/proc/self/fdinfo/{pidfd}').read_text().splitlines())
                if sig == signal.SIGKILL and int(fields['Pid']) == pid:
                    entry = Path('/proc') / str(pid)
                    ticks = entry.joinpath('stat').read_text().rsplit(')', 1)[1].split()[19]
                    status = entry.joinpath('status').read_text().splitlines()
                    owners = next(line.split()[1:] for line in status if line.startswith('Uid:'))
                    if ticks == start and owners == [str(uid)] * 4 and str((entry / 'exe').resolve()) == exe:
                        raise PermissionError(errno.EPERM, 'owned native close fault')
            except (FileNotFoundError, ProcessLookupError, ValueError):
                pass
            return real_signal(pidfd, sig, info, flags)

        installed.running_apps._pidfd_send_signal = refuse_owned
        return installed

    module.production_dependencies = dependencies
    return module

launcher = '/usr/libexec/oh-no-parent-control-broker'
sys.argv = [launcher]
runpy.run_path(launcher, run_name='__main__', init_globals={
    '__builtins__': dict(vars(builtins), __import__=import_for_launcher)})
'''


def require(condition, category):
    guest.require(condition, 'entry-retry:' + category)


@contextmanager
def owned_file(path, content, *, mode=0o644, reload=None):
    parent = path.parent.lstat()
    require(stat.S_ISDIR(parent.st_mode) and parent.st_uid == 0
            and not parent.st_mode & 0o022, 'unsafe-configuration-directory')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    identity = os.fstat(fd)
    written = False
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(content)
        written = True
        if reload is not None:
            reload()
        yield
    finally:
        current = path.lstat()
        require((current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino)
                and stat.S_ISREG(current.st_mode) and current.st_uid == 0
                and current.st_nlink == 1 and not current.st_mode & 0o022
                and (not written or path.read_text(encoding='utf-8') == content),
                'owned-file-replaced')
        path.unlink()
        if written and reload is not None:
            reload()


def reload_bus():
    guest.run(['busctl', '--system', 'call', 'org.freedesktop.DBus',
               '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ReloadConfig'], timeout=15)


@contextmanager
def broker_override():
    identity = None
    try:
        DROP_INS.mkdir(mode=0o755)
    except FileExistsError:
        pass
    else:
        identity = DROP_INS.lstat()
    try:
        require(not os.path.lexists(FAULT), 'foreign-close-fault')
        script = f'FAULT_FILE = {str(FAULT)!r}\n' + SIGNAL_OVERRIDE
        content = '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B -c ' + json.dumps(script) + '\n'
        with owned_file(OVERRIDE, content, reload=reload_broker):
            yield
    finally:
        if identity is not None:
            current = DROP_INS.lstat()
            require((current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino)
                    and stat.S_ISDIR(current.st_mode), 'owned-drop-in-directory-replaced')
            DROP_INS.rmdir()


def refuse_frontend(uid):
    content = (
        '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN" '
        '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n'
        f'<busconfig><policy user="{uid}"><deny send_destination="{guest.BUS}" '
        f'send_interface="{guest.BUS}" send_path="/com/puffyslippers/OhNoParentControl1" '
        'send_member="PrepareOwnSession"/></policy></busconfig>\n'
    )
    return owned_file(BUS_RULE, content, reload=reload_bus)


def require_frontend_refused(uid):
    reply = call(uid, 'PrepareOwnSession')
    require(reply.get('error') == BUS_DENIED, 'frontend-call-not-refused-by-bus')


@contextmanager
def running_app(uid, target):
    account = pwd.getpwuid(uid)
    process = subprocess.Popen(
            [str(target), '--stay-alive'], user=uid, group=account.pw_gid, extra_groups=[],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
    pin = None
    try:
        pin = os.pidfd_open(process.pid)
        readable, _, _ = select.select([process.stdout], (), (), 20)
        require(bool(readable) and process.stdout.readline() == READY, 'app-not-ready')
        entry = Path('/proc') / str(process.pid)
        status = entry.joinpath('status').read_text().splitlines()
        owners = next(line.split()[1:] for line in status if line.startswith('Uid:'))
        require(owners == [str(uid)] * 4 and (entry / 'exe').resolve() == target,
                'app-identity')
        pid, start = pinned_process_subject(process.pid, pin).split(',')
        yield process, (int(pid), start, uid, str(target))
    finally:
        try:
            try:
                if process.poll() is None:
                    if pin is None:
                        process.kill()
                    else:
                        signal.pidfd_send_signal(pin, signal.SIGKILL)
            except ProcessLookupError:
                pass
            finally:
                process.wait(timeout=15)
        finally:
            process.stdout.close()
            if pin is not None:
                os.close(pin)


def desktop_session(uid, *, plasma):
    """Identify the original local seat session independently of graphical input."""
    rows = guest.run(['loginctl', 'list-sessions', '--no-legend', '--no-pager'], timeout=10).splitlines()
    require(len(rows) <= 32, 'session-inventory')
    service = guest.plasma_login_service() if plasma else 'gdm-password'
    sessions = []
    for row in rows:
        fields = row.split()
        require(len(fields) >= 2 and fields[1].isdecimal(), 'session-row')
        session = fields[0]
        if fields[1] != str(uid):
            continue
        require(re.fullmatch(r'[a-zA-Z0-9]+', session), 'session-id')
        names = ('User', 'Class', 'Seat', 'Service', 'Type', 'Remote', 'State',
                 'Scope', 'TimestampMonotonic', 'Active', 'LockedHint')
        try:
            raw = guest.run(['loginctl', 'show-session', session,
                             *(f'--property={name}' for name in names)], timeout=10)
        except guest.CommandError:
            # A session signing out can end after it was listed.
            require(not (Path('/run/systemd/sessions') / session).exists(), 'session-unread')
            continue
        properties = guest.parse_properties(raw, names, category='entry-retry:session-properties')
        require(properties['User'] == str(uid), 'session-owner')
        if (properties['Class'] not in ('user', 'user-early') or properties['Seat'] != 'seat0'
                or properties['Type'] not in ('wayland', 'x11') or properties['State'] == 'closing'):
            continue
        require(properties['Remote'] == 'no' and
                properties['Service'] == service and
                properties['Scope'] == f'session-{session}.scope' and
                properties['TimestampMonotonic'].isdecimal() and int(properties['TimestampMonotonic']) > 0,
                'unexpected-desktop-session')
        sessions.append((session, properties['TimestampMonotonic'], properties['LockedHint'],
                         properties['Active']))
    require(len(sessions) <= 1, 'ambiguous-desktop')
    return sessions[0] if sessions else None


def matching_events(event, before=(), **fields):
    return {(row['segment'], row['sequence']) for row in read_events('broker')
            if row['event'] == event and all(row['fields'].get(key) == value
                                             for key, value in fields.items())}.difference(before)


def entry_retry(record, enter):
    """Run both entries in one pytest history through the guarded host callback."""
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

    def stage(name):
        return validation_stage('entry-retry', name, record=record)

    def desktop():
        return desktop_session(child, plasma=plasma)

    baseline = account_states(accounts.values())
    peers = {uid: baseline[uid] for uid in (other, parent)}
    require(desktop() is None and baseline[child][1:4] == (0, 0, [0, 0]), 'requires-clean-account')

    with broker_override(), PersistentCaller(parent) as admin:
        broker = invocation()

        def request(method, signature='(u)', *args):
            def attempt():
                reply = admin.call(method, signature, (child, *args))
                return None if reply.get('error') == BUSY else reply
            return accepted(wait_for(attempt, 'entry-retry:broker-busy:' + method, timeout=30),
                            category='entry-retry:' + method)

        def require_frontend_available():
            accepted(call(child, 'PrepareOwnSession'), category='entry-retry:frontend-unavailable')

        original = request('GetPreferences')[0]
        require_frontend_available()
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

            with (ExitStack() as live_frontend, refuse_frontend(child),
                  running_app(other, target) as (peer_app, _peer),
                  running_app(child, allowed) as (control_app, _control)):
                require_frontend_refused(child)

                def controls_survive():
                    require(peer_app.poll() is None and control_app.poll() is None,
                            'peer-or-allowed-app-closed')

                def exercise(kind, retained):
                    def locked():
                        current = desktop()
                        require(current is not None and current[:2] == retained,
                                'locked-session-replaced')
                        return current[2] == 'yes'

                    if retained is not None:
                        require(desktop() == (*retained, 'no', 'yes'), 'original-desktop-not-unlocked')
                        guest.run(['loginctl', 'lock-session', retained[0]], timeout=10)
                        wait_for(locked, 'entry-retry:original-desktop-not-locked', timeout=90)
                        live_frontend.close()

                    with PersistentCaller(kiosk) as station:
                        approve(station, accounts, allow_soft=True)
                    require(account_states((child,))[child][4] == [False, []], 'soft-app-approval-state')
                    with running_app(child, target) as (blocked_app, identity):
                        # Prepare the expired-grant entry condition only after the
                        # witness is ready. No input has to beat the short timer.
                        expiry = grant(child, 6)
                        wait_for_grant_expiry(expiry)
                        request('SetPreferences', '(us)', json.dumps(preferences))
                        issued, duration = account_states((child,))[child][3]
                        require(duration == 6 and issued + duration == expiry <= time.time()
                                and blocked_app.poll() is None, 'expired-grant-and-open-app')
                        controls_survive()
                        observe_launch(child, False, BLOCKED)
                        if retained is None:
                            require(desktop() is None, 'unexpected-desktop-before-login')
                        else:
                            require(locked(), 'original-desktop-not-locked-before-entry')

                        native_refusal = dict(stage='native-termination', cause_type='PermissionError',
                                              os_error='permission-denied')
                        refusals = matching_events('app-termination.failure', **native_refusal)
                        reports = matching_events('core.008', strict_filter=True)
                        # The deny stays installed throughout. Allow a frontend
                        # report only while the graphical session may prepare.
                        live_frontend.enter_context(allow_product_fault('child', 'backend'))
                        with (allow_product_fault('broker', 'backend'),
                              owned_file(FAULT, json.dumps(identity), mode=0o600)):
                            enter(kind)

                            def admitted():
                                current = desktop()
                                if retained is not None:
                                    require(current is not None and current[:2] == retained,
                                            'unlocked-session-replaced')
                                return current if current is not None and current[2:] == ('no', 'yes') else None

                            session = wait_for(admitted, 'entry-retry:desktop-entry-failed', timeout=90)[:2]
                            wait_for(lambda: matching_events('app-termination.failure', refusals, **native_refusal)
                                     and matching_events('core.008', reports, strict_filter=True),
                                     'entry-retry:entry-failure-not-reported', timeout=20)
                            require(invocation() == broker and blocked_app.poll() is None,
                                    'broker-replaced-or-fault-not-held')
                            controls_survive()
                            require_frontend_refused(child)
                            time_and_filter = account_states((child,))[child][1:]
                            require(time_and_filter[2:] == ([issued, duration], [False, [str(target)]]),
                                    'entry-time-or-block-changed')
                            locks = matching_events('grant.lock')
                            released = time.monotonic()

                        def recovered():
                            require(desktop() == (*session, 'no', 'yes'), 'recovery-locked-or-replaced-desktop')
                            controls_survive()
                            status = blocked_app.poll()
                            require(status in (None, -signal.SIGKILL), 'wrong-original-app-exit')
                            return status == -signal.SIGKILL

                        wait_for(recovered, 'entry-retry:original-app-still-open', timeout=35)
                        elapsed = time.monotonic() - released
                        require(elapsed <= 35 and invocation() == broker, 'recovery-missed-next-pass')
                        observe_launch(child, False, BLOCKED)
                        observe_launch(child, True, ALLOWED)
                        observe_launch(other, True, BLOCKED)
                        require(recovered() and not matching_events('grant.lock', locks)
                                and account_states((child,))[child][1:] == time_and_filter
                                and account_states(peers) == peers, 'recovery-disturbed-session-or-policy')
                        require_frontend_refused(child)
                        record('onpc.entry-retry.' + kind, json.dumps({
                            'entry_failure_reported': True, 'original_app_closed': True,
                            'block_enforced': True, 'peer_and_allowed_apps_alive': True,
                            'same_session': retained is not None, 'desktop_unlocked': True,
                            'recovery_seconds': round(elapsed, 3),
                        }, sort_keys=True))
                        return session

                with stage('login-retry'):
                    session = exercise('login', None)
                with stage('unlock-retry'):
                    exercise('unlock', session)
        finally:
            with stage('restoration'):
                try:
                    request('RevokeOneTimeGrant')
                    request('SetParentControl', '(ubu)', False, original_minutes)
                    request('SetPreferences', '(us)', original)
                    require(request('GetPreferences')[0] == original and account_states(peers) == peers
                            and account_states((child,))[child][1:] == baseline[child][1:],
                            'original-policy-not-restored')
                    require_frontend_available()
                finally:
                    current = desktop()
                    if current is not None:
                        if current[2:] == ('no', 'yes'):
                            sign_out(account, plasma=plasma)
                        else:
                            require(desktop() == current, 'cleanup-desktop-changed')
                            guest.run(['loginctl', 'terminate-session', current[0]], timeout=30)
                        wait_for(lambda: desktop() is None, 'entry-retry:desktop-not-signed-out')
