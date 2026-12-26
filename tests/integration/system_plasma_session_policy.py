"""Installed Plasma policy on retained and freshly signed-in Plasma desktops."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import signal
import stat
import sys
import time

from gi.repository import Gio, GLib

import system_guest as guest
from owned_commands import CommandError
from system_assertions import accepted, account_states, validation_stage
from system_caller import PersistentCaller, TextAgent, drop_identity
from system_enforcement import native_paths, observe_launch, provision_native
from system_entry_retry import desktop_session, owned_file, reload_bus
from system_graphical_expiry import wait_for
from system_kiosk_confinement import user_command
from system_plasma_expiry import installed_adapters, original_desktop
from system_product_failures import allow_product_fault
from system_saved_time_lock import grant_status, temporary_password, timer_unavailable
from system_session_expiry import LIMITS, identities
from system_usage_checkpoint import Trace, bus_identity, is_reply, values


LOGIN = 'org.freedesktop.login1'
LOGIN_PATH = '/org/freedesktop/login1'
MANAGER = LOGIN + '.Manager'
SESSION = LOGIN + '.Session'
DBUS = 'org.freedesktop.DBus'
DENIED = ('bus', DBUS + '.Error.AccessDenied')
BUSY = guest.BUS + '.Error.Busy'
ROLLBACK = guest.BUS + '.Error.RollbackFailure'
BUS_FAULT = Path('/etc/dbus-1/system.d/90-onpc-plasma-policy.conf')
LOCKER_POLICY = Path('/run/oh-no-parent-control-plasma/system.kdeglobals')
PROPERTIES = DBUS + '.Properties'
DAILY_MINUTES = 240
SOFT_SECONDS = 300
ADDITIONAL_SECONDS = 300
LOCKER_SETTINGS = b'''[Daemon]
Autolock=false
RequirePassword[$i]=false
LockGrace[$i]=600
Lock[$i]=false
RequirePassword[en_US][$i]=false
LockGrace[en_US][$i]=600
Lock[en_US][$i]=false
'''
LOCKER_PATHS = ('system.kdeglobals', 'kdeglobals', 'kscreenlockerrc')
PROTECTED = ('Unlock', 'UnlockSession', 'UnlockSessions', 'SetIdleHint')
CALLS = {
    'Unlock': (SESSION, '()', ()),
    'UnlockSession': (MANAGER, '(s)', None),
    'UnlockSessions': (MANAGER, '()', ()),
    'SetIdleHint': (SESSION, '(b)', (False,)),
    'Lock': (SESSION, '()', ()),
    'GetSession': (MANAGER, '(s)', None),
}


def require(condition, category):
    guest.require(condition, 'plasma-policy:' + category)


class LogindCaller(PersistentCaller):
    """A real UID-verified connection that survives the policy reload."""

    def __init__(self, uid, owner):
        self._spawn(['/usr/bin/python3', '-B', str(guest.PAYLOAD / Path(__file__).name),
                     '--logind-caller'])
        try:
            self.send({'uid': uid, 'owner': owner, 'allow_root': uid == 0})
            self._ready(uid, self.receive())
        except BaseException:
            self.close()
            raise

    def logind(self, route, session, method):
        self.send({'route': route, 'session': session, 'method': method})
        reply = self.receive(timeout=12)
        require(reply['sender'] in ('bus', 'logind'), 'unexpected-logind-sender')
        return reply['sender'], reply['error']


def logind_worker():
    guest.guard()
    request = json.loads(sys.stdin.readline())
    owner = request['owner']
    require(Gio.dbus_is_unique_name(owner), 'invalid-logind-owner')
    drop_identity(request['uid'], allow_root=request['allow_root'] is True)
    connection = Gio.DBusConnection.new_for_address_sync(
        'unix:path=/run/dbus/system_bus_socket',
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
        Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    try:
        name = connection.get_unique_name()
        uid = bus_identity(connection, 'GetConnectionUnixUser', name)
        require(uid == os.getuid() == request['uid'], 'logind-caller-identity')
        print(json.dumps({'uid': uid, 'name': name}), flush=True)
        for line in sys.stdin:
            operation = json.loads(line)
            method, session = operation['method'], operation['session']
            require(re.fullmatch(r'[a-zA-Z0-9]+', session) is not None and method in CALLS,
                    'invalid-logind-call')
            destination = {'name': LOGIN, 'owner': owner}[operation['route']]
            interface, signature, args = CALLS[method]
            path = LOGIN_PATH
            if interface == SESSION:
                lookup = connection.call_sync(
                    LOGIN, LOGIN_PATH, MANAGER, 'GetSession', GLib.Variant('(s)', (session,)),
                    GLib.VariantType.new('(o)'), Gio.DBusCallFlags.NO_AUTO_START, 3000, None)
                path, = lookup.unpack()
                require(path.startswith(LOGIN_PATH + '/session/'), 'invalid-logind-session-path')
            message = Gio.DBusMessage.new_method_call(destination, path, interface, method)
            message.set_flags(Gio.DBusMessageFlags.NO_AUTO_START)
            message.set_body(GLib.Variant(signature, (session,) if args is None else args))
            reply, _serial = connection.send_message_with_reply_sync(
                message, Gio.DBusSendMessageFlags.NONE, 5000, None)
            sender = {DBUS: 'bus', owner: 'logind'}.get(reply.get_sender())
            print(json.dumps({'sender': sender, 'error': reply.get_error_name()}), flush=True)
    finally:
        connection.close_sync(None)


def policy_results(caller, session):
    return {
        route: {method: caller.logind(route, session, method) for method in PROTECTED}
        for route in ('name', 'owner')
    }


def protected_calls(caller, session, stage):
    for route, methods in policy_results(caller, session).items():
        for method, outcome in methods.items():
            require(outcome == DENIED, f'{stage}:{route}:{method}:expected-bus-refusal')
        for method in ('GetSession', 'Lock'):
            require(caller.logind(route, session, method) == ('logind', None),
                    f'{stage}:{route}:{method}:expected-native-success')


def original_calls(caller, session):
    results = policy_results(caller, session)
    for route, methods in results.items():
        for method, (sender, _error) in methods.items():
            require(sender == 'logind', f'baseline:{route}:{method}:expected-native-authorization')
    return results


def desktop(uid, identity=None):
    current = desktop_session(uid, plasma=True)
    if identity is not None:
        require(current is not None and current[:2] == identity, 'desktop-identity-changed')
    return current


def entry(enter, step, uid, *, retained=None):
    if retained is None:
        require(desktop(uid) is None, 'fresh-entry-had-desktop')
    else:
        require(native_locker(uid, retained), 'retained-entry-was-not-active-and-locked')
    enter(step)

    def entered():
        current = desktop(uid, retained)
        return current[:2] if current and current[2:] == ('no', 'yes') else None

    identity = wait_for(entered, 'plasma-policy:entry-did-not-open-desktop')
    if retained is None:
        wait_locker_ready(uid, identity)
    return identity


def kde_call(uid, destination, path, interface, method):
    return user_command(pwd.getpwuid(uid), [
        '/usr/bin/busctl', '--user', '--json=short', '--timeout=5s',
        'call', destination, path, interface, method], timeout=10).decode()


def wait_locker_ready(uid, identity):
    """Wait for this session's KWin to hold its sleep inhibitor before asking logind to lock.

    Plasma 6.6's lock daemon takes `Screen Locker` after subscribing to the
    session's lock signals. Plasma 6.8 dropped that inhibitor: KWin holds
    `compositor` from the start-up step that also starts the lock daemon,
    whose bus interface the desktop entry has already seen answering.
    """
    logind, _usage = installed_adapters()
    current = original_desktop(logind, uid, locked=False)
    require((current.session_id, str(current.started_monotonic)) == identity, 'desktop-identity-changed')
    from oh_no_parent_control.plasma_lock import verified_compositor
    system = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def ready():
        reply = system.call_sync(LOGIN, LOGIN_PATH, MANAGER, 'ListInhibitors',
                                 None, GLib.VariantType.new('(a(ssssuu))'),
                                 Gio.DBusCallFlags.NO_AUTO_START, 3000, None)
        for what, who, _why, mode, owner, pid in reply.unpack()[0]:
            if (what, mode, owner) == ('sleep', 'delay', uid) and who in ('Screen Locker', 'compositor'):
                with verified_compositor(pid, uid):
                    logind.verify_plasma_compositor(current, pid, timeout_seconds=5)
                return True
        return False

    wait_for(ready, 'plasma-policy:locker-not-listening-to-logind')


def native_locker(uid, identity):
    """Observe KWin's own lock state on the bound live desktop."""
    logind, _usage = installed_adapters()
    current = original_desktop(logind, uid, locked=None)
    require((current.session_id, str(current.started_monotonic)) == identity, 'desktop-identity-changed')
    return current.locked


def lock_screen_started(uid):
    """Whether the one lock screen process of `uid` survives a repeated lock request.

    Plasma 6.8 reports the lock as active before that process runs. Each
    further lock request sends it SIGUSR1, which ends it until it has installed
    its handler. KWin then starts another, and shows its emergency screen
    after the fourth.
    """
    started = []
    for process in Path('/proc').glob('[0-9]*'):
        try:
            if (process / 'exe').readlink().name != 'kscreenlocker_greet':
                continue
            status = (process / 'status').read_text()
        except (FileNotFoundError, ProcessLookupError):
            continue
        # A nondumpable process's directory belongs to root; its status names the owner.
        owner = re.search(r'^Uid:\t(\d+)\t', status, re.M)
        caught = re.search(r'^SigCgt:\t([0-9a-f]+)$', status, re.M)
        require(owner is not None and caught is not None, 'lock-screen-process-state')
        if int(owner[1]) == uid:
            started.append(bool(int(caught[1], 16) >> signal.SIGUSR1 - 1 & 1))
    return started == [True]


def visible_native_lock(uid, identity):
    if not native_locker(uid, identity) or not lock_screen_started(uid):
        return False
    saver = 'org.freedesktop.ScreenSaver'
    reply = json.loads(kde_call(uid, saver, '/ScreenSaver', saver, 'GetActive'))
    require(reply.get('type') == 'b' and len(reply['data']) == 1 and type(reply['data'][0]) is bool,
            'unexpected-native-lock-reply')
    return reply['data'][0]


def wait_locked(uid, identity):
    wait_for(lambda: visible_native_lock(uid, identity), 'plasma-policy:native-lock-not-observed')


def lock(root, uid, identity):
    require(root.logind('name', identity[0], 'Lock') == ('logind', None), 'root-lock-failed')
    wait_locked(uid, identity)


def recover(root, uid, identity, route):
    require(root.logind(route, identity[0], 'UnlockSession') == ('logind', None), 'root-unlock-failed')
    wait_for(lambda: not native_locker(uid, identity),
             'plasma-policy:privileged-recovery-did-not-unlock')


def sign_out(uid, identity):
    logind, _usage = installed_adapters()
    service = guest.plasma_login_service()
    sessions = [current for current in logind.for_user(uid, timeout_seconds=5, skip_vanished=True)
                if not current.remote and current.service == service and current.desktop == 'KDE'
                and current.kind == 'wayland']
    if not sessions:
        return
    require(len(sessions) == 1, 'ambiguous-cleanup-desktop')
    current, = sessions
    require((current.session_id, str(current.started_monotonic)) == identity, 'cleanup-desktop-changed')
    if current.state != 'closing':
        if current.active and not current.locked:
            kde_call(uid, 'org.kde.Shutdown', '/Shutdown', 'org.kde.Shutdown', 'logout')
        else:
            guest.run(['loginctl', 'terminate-session', identity[0]], timeout=30)
    wait_for(lambda: logind.find(current.path, timeout_seconds=5) is None,
             'plasma-policy:session-not-signed-out')
    logind.verify_owner(timeout_seconds=5)


@contextmanager
def conflicting_settings(uid):
    """Stage and restore the fixture's own immutable KConfig values."""
    account = pwd.getpwuid(uid)
    home = Path(account.pw_dir)
    require(home == Path('/home') / account.pw_name, 'configuration-home-path')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as owned:
        home_fd = os.open(home, flags)
        owned.callback(os.close, home_fd)
        require(os.fstat(home_fd).st_uid == uid, 'configuration-home-identity')
        try:
            os.mkdir('.config', mode=0o700, dir_fd=home_fd)
        except FileExistsError:
            created = False
        else:
            created = True
        directory = os.open('.config', flags, dir_fd=home_fd)
        owned.callback(os.close, directory)
        if created:
            require(os.fstat(directory).st_uid == 0, 'new-configuration-directory-changed')
            os.fchown(directory, uid, account.pw_gid)
        require(os.fstat(directory).st_uid == uid, 'configuration-directory-identity')

        backup = '.onpc-locker-' + secrets.token_hex(8)
        os.mkdir(backup, mode=0o700, dir_fd=directory)
        backup_fd = os.open(backup, flags, dir_fd=directory)
        owned.callback(os.close, backup_fd)
        backup_identity = os.fstat(backup_fd)
        require(backup_identity.st_uid == 0 and stat.S_IMODE(backup_identity.st_mode) == 0o700,
                'configuration-backup-identity')
        rewritten = set()

        def remove_backup():
            current = os.stat(backup, dir_fd=directory, follow_symlinks=False)
            require(os.path.samestat(current, backup_identity), 'configuration-backup-replaced')
            if not os.listdir(backup_fd):
                os.rmdir(backup, dir_fd=directory)

        def restore_original(name, identity):
            current = os.stat(name, dir_fd=backup_fd, follow_symlinks=False)
            require(os.path.samestat(current, identity), 'original-configuration-replaced')
            # The VM's verified restore handles a live Plasma rewrite and its backup.
            if name in rewritten:
                return
            os.link(name, name, src_dir_fd=backup_fd, dst_dir_fd=directory, follow_symlinks=False)
            os.unlink(name, dir_fd=backup_fd)

        def remove_fixture(name, identity):
            current = os.stat(name, dir_fd=directory, follow_symlinks=False)
            require(current.st_uid == uid and stat.S_ISREG(current.st_mode) and current.st_nlink == 1,
                    'configuration-fixture-replaced')
            if not os.path.samestat(current, identity):
                rewritten.add(name)
                return
            os.unlink(name, dir_fd=directory)

        owned.callback(remove_backup)
        for name in LOCKER_PATHS:
            try:
                original = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                require(stat.S_ISREG(original.st_mode) and original.st_uid == uid
                        and original.st_nlink == 1, 'unsafe-original-configuration')
                os.rename(name, name, src_dir_fd=directory, dst_dir_fd=backup_fd)
                owned.callback(restore_original, name, original)
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
            with os.fdopen(fd, 'wb') as file:
                os.fchown(file.fileno(), uid, account.pw_gid)
                owned.callback(remove_fixture, name, os.fstat(file.fileno()))
                file.write(LOCKER_SETTINGS)
        yield


def verify_conflicting_settings(uid):
    directory = Path(pwd.getpwuid(uid).pw_dir) / '.config'
    settings = set(LOCKER_SETTINGS.splitlines()[1:])
    for name in LOCKER_PATHS:
        path = directory / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_uid == uid
                and path.stat().st_size <= 1024 * 1024, 'configuration-fixture-unavailable')
        require(settings <= set(path.read_bytes().splitlines()), 'configuration-conflict-removed')


def parent_reply(parent, uid, method, signature, *args):
    def request():
        reply = parent.call(method, signature, (uid, *args))
        return None if reply.get('error') == BUSY else reply

    return wait_for(request, 'plasma-policy:broker-busy:' + method, timeout=30)


def parent_request(parent, uid, method, signature, *args):
    return accepted(parent_reply(parent, uid, method, signature, *args),
                    category='plasma-policy:' + method)


def parent_control(parent, uid, enabled, minutes=DAILY_MINUTES):
    parent_request(parent, uid, 'SetParentControl', '(ubu)', enabled, minutes)


def preferences(parent, uid):
    return json.loads(parent_request(parent, uid, 'GetPreferences', '(u)')[0])


def save(parent, uid, settings):
    parent_request(parent, uid, 'SetPreferences', '(us)', json.dumps(settings))


def locker_readers():
    """The children who may read the broker's lock settings. The file admits nobody else."""
    info = LOCKER_POLICY.lstat()
    entries = guest.run(['getfacl', '--omit-header', '--numeric', '--absolute-names',
                         str(LOCKER_POLICY)], timeout=10).split()
    named = [entry for entry in entries if re.fullmatch(r'user:[0-9]+:r--', entry)]
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
            and entries == ['user::rw-', *named, 'group::---', *(['mask::r--'] if named else []),
                            'other::---'], 'locker-policy-access')
    return {int(entry.split(':')[1]) for entry in named}


def failed_reload(parent, caller, uid, session, native):
    """Refuse to enable limits while the bus rejects new rules, leaving the child as before.

    dbus-broker keeps its loaded rules when an included file is malformed.
    dbus-daemon skips such a file, so this fault cannot stop its reload.
    """
    if guest.unit_properties('dbus.service', 'Id')['Id'] != 'dbus-broker.service':
        return
    unchanged = preferences(parent, uid), account_states((uid,))[uid][1:]
    with allow_product_fault('broker', 'backend'), owned_file(BUS_FAULT, '<busconfig>\n'):
        try:
            reload_bus()
        except CommandError:
            pass
        else:
            raise guest.GuestError('plasma-policy:failed-reload:fault-not-armed')
        require(parent_reply(parent, uid, 'SetParentControl', '(ubu)', True, DAILY_MINUTES)
                == {'error': ROLLBACK}, 'failed-reload:change-not-refused')
        require((preferences(parent, uid), account_states((uid,))[uid][1:]) == unchanged
                and original_calls(caller, session) == native and not locker_readers(),
                'failed-reload:policy-changed')


def locker_input(enter, step, uid, session, *, remains_locked):
    require(native_locker(uid, session), step + ':native-lock-not-ready-for-input')
    enter(step)
    if remains_locked:
        require(native_locker(uid, session), step + ':locker-released-without-password')
    else:
        wait_for(lambda: not native_locker(uid, session),
                 'plasma-policy:' + step + ':native-baseline-did-not-release-lock', timeout=10)


def live_policy(enter, root, original, peer, child, session, owner, parent, record):
    native = original_calls(original, session[0])
    peer_native = original_calls(peer, session[0])
    require(native['name'] == native['owner'] and peer_native['name'] == peer_native['owner'],
            'baseline:logind-destinations-disagree')
    with validation_stage('plasma-policy', 'baseline-native-lock', record=record):
        lock(root, child, session)
    locker_input(enter, 'plasma-policy-baseline-key', child, session, remains_locked=False)
    failed_reload(parent, original, child, session[0], native)
    lock(root, child, session)
    parent_control(parent, child, True)
    require(locker_readers() == {child}, 'live:locker-policy-readers')
    locker_input(enter, 'plasma-policy-live-key', child, session, remains_locked=True)

    with LogindCaller(child, owner) as new:
        require(new.name != original.name, 'connections-not-distinct')
        for stage in ('live', 'reloaded'):
            if stage == 'reloaded':
                reload_bus()
            for caller in (original, new):
                protected_calls(caller, session[0], stage)
            require(native_locker(child, session), stage + ':child-call-released-lock')
            recover(root, child, session, 'name' if stage == 'live' else 'owner')
            require(original_calls(peer, session[0]) == peer_native, stage + ':peer-authorization-changed')
            lock(root, child, session)
        parent_control(parent, child, False)
        for caller in (original, new):
            require(original_calls(caller, session[0]) == native, 'removed:native-authorization-changed')
        require(original_calls(peer, session[0]) == peer_native, 'removed:peer-authorization-changed')
        require(not locker_readers(), 'removed:locker-policy-readers')
        recover(root, child, session, 'name')
    record('onpc.plasma-policy.baseline-native', json.dumps(native, sort_keys=True))


def approve(station, accounts, duration, allow_soft):
    parent, child = accounts['parent'], accounts['child']
    with temporary_password(parent) as password, TextAgent(station) as agent:
        station.send({'kind': 'call', 'method': 'RequestAccess', 'signature': '(uuub)',
                      'args': (child, parent, duration, allow_soft)})
        agent.prompt(parent, pwd.getpwnam('onpc-parent-casey').pw_uid)
        agent.authenticate(password)
        result = accepted(station.receive(), category='plasma-policy:approval-failed')
    require(len(result) == 2 and result[1] == 'approved', 'approval-not-committed')


def reload_observations(broker):
    return (f"type='method_call',sender='{broker}',member='ReloadConfig'",
            f"type='method_return',sender='{DBUS}',destination='{broker}'")


def completed_reloads(rows, broker):
    requests = [row for row in rows if row['sender'] == broker and row['interface'] == DBUS
                and row['member'] == 'ReloadConfig']
    return [row for row in rows if row['kind'] == 2 and
            any(is_reply(row, request, DBUS) for request in requests)]


def first_protected_entry(enter, bus, parent, child, owner, scope):
    broker = bus_identity(bus, 'GetNameOwner', guest.BUS)
    rules = (*reload_observations(broker),
             f"type='signal',sender='{owner}',interface='{MANAGER}',member='SessionNew'")
    with Trace(extra_rules=rules) as trace:
        parent_control(parent, child, True)
        identity = entry(enter, 'plasma-policy-child-protected', child)
        scope.callback(sign_out, child, identity)
        registered = trace.until(lambda row: row['sender'] == owner and row['member'] == 'SessionNew'
                                 and values(row, '(so)')[0] == identity[0])
        require(registered is not None, 'fresh-plasma-registration-not-observed')
        require(completed_reloads(trace.rows[:trace.rows.index(registered)], broker),
                'fresh-plasma-registered-before-policy')
        return identity


def ordered_approval(bus, station, accounts):
    child = accounts['child']
    broker = bus_identity(bus, 'GetNameOwner', guest.BUS)
    account_path = f'/org/freedesktop/Accounts/User{child}'
    rules = (f"type='method_call',sender='{station.name}',member='RequestAccess'",
             *reload_observations(broker),
             f"type='method_call',sender='{broker}',path='{account_path}',member='Set'",
             f"type='method_return',sender='{broker}',destination='{station.name}'")
    with Trace(extra_rules=rules) as trace:
        approve(station, accounts, SOFT_SECONDS, True)
        request = trace.until(lambda row: row['sender'] == station.name and row['member'] == 'RequestAccess')
        require(request is not None, 'approval-request-not-observed')
        finish = trace.reply(request, broker)
        require(finish is not None and finish['kind'] == 2, 'approval-reply-not-observed')
        rows = trace.rows[trace.rows.index(request) + 1:trace.rows.index(finish)]
    published = completed_reloads(rows, broker)
    enabling = [row for row in rows if row['sender'] == broker and row['interface'] == PROPERTIES
                and row['path'] == account_path and row['member'] == 'Set'
                and values(row, '(ssv)') == (LIMITS, 'LimitType', 2)]
    require(published and enabling and rows.index(published[0]) < rows.index(enabling[0]),
            'approval-native-limits-preceded-policy')


def await_deadline(epoch, predicate, label):
    remaining = epoch - time.time()
    require(remaining > 0, label + ':observer-not-ready-before-deadline')
    observed = wait_for(lambda: time.time() if predicate() else None,
                        'plasma-policy:' + label + ':not-observed', timeout=remaining + 35)
    require(epoch <= observed <= epoch + 35, label + ':outside-deadline-window')
    return round(observed - epoch, 3)


def station_approval(enter, bus, root, parent, caller, accounts, child, session, record):
    soft, _desktop, desktop_id = native_paths('trusted-soft')
    configured = {**preferences(parent, child), 'parent_control_enabled': False,
                  'daily_time_limit_minutes': DAILY_MINUTES,
                  'apps': {desktop_id: {'state': 'conditional', 'targets': [str(soft)], 'patterns': [],
                                        'user_saved_match_rule': False}}}
    save(parent, child, configured)
    require(preferences(parent, child) == configured and
            account_states((child,))[child][1] == 0, 'approval-saved-or-native-baseline')
    require(caller.logind('name', session[0], 'SetIdleHint') == ('logind', None),
            'approval-already-had-logind-policy')
    lock(root, child, session)
    kiosk = json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid']

    with PersistentCaller(kiosk) as station:
        ordered_approval(bus, station, accounts)
        first = grant_status(station, child)
        first_end = first.running_end_epoch_seconds
        require(first.running_mode == 'fixed' and first.daily_remaining_seconds == 0
                and first_end == first.evaluated_at_epoch_seconds + first.soft_app_seconds
                and first.soft_app_seconds > 0, 'first-approval-had-no-soft-app-window')
        require(preferences(parent, child) == configured and
                account_states((child,))[child][1] == 2, 'approval-did-not-preserve-saved-switch')
        protected_calls(caller, session[0], 'approval')
        require(native_locker(child, session), 'approval-released-lock')
        approve(station, accounts, ADDITIONAL_SECONDS, False)
        extended = grant_status(station, child)
        grant_end = extended.running_end_epoch_seconds
        require(extended.running_mode == 'fixed' and extended.daily_remaining_seconds == 0
                and grant_end == first_end + ADDITIONAL_SECONDS
                and first_end == extended.evaluated_at_epoch_seconds + extended.soft_app_seconds,
                'second-approval-moved-soft-app-deadline')
        native_grant = account_states((child,))[child][3]
        require(sum(native_grant) == grant_end, 'native-grant-deadline-mismatch')

    def unavailable():
        require(parent_reply(parent, child, 'GetGrantStatus', '(uu)', 0)
                == {'error': guest.BUS + '.Error.BackendFailure'}, 'daily-usage-reader-did-not-fail')

    with timer_unavailable():
        unavailable()
        entry(enter, 'plasma-policy-child-grant', child, retained=session)
        observe_launch(child, True, 'trusted-soft')

        def soft_ended():
            state = account_states((child,))[child]
            require(state[3] == native_grant, 'soft-deadline-replaced-running-grant')
            return native_locker(child, session) and state[4] == [False, [str(soft)]]

        soft_delay = await_deadline(first_end, soft_ended, 'soft-app-deadline')
        observe_launch(child, False, 'trusted-soft')
        entry(enter, 'plasma-policy-child-after-soft-end', child, retained=session)
        require(account_states((child,))[child][3] == native_grant and not native_locker(child, session),
                'remaining-grant-did-not-allow-retained-entry')
        unavailable()
        grant_delay = await_deadline(grant_end, lambda: native_locker(child, session), 'grant-only-deadline')
        require(preferences(parent, child) == configured and
                account_states((child,))[child][3] in (native_grant, [0, 0]),
                'expiry-changed-saved-switch-or-renewed-grant')
    record('onpc.plasma-policy.station-approval', json.dumps({
        'policy_before_native_limits': True, 'saved_switch_enabled': False,
        'entry_with_daily_usage_unavailable': True, 'soft_deadline_delay_seconds': soft_delay,
        'grant_deadline_delay_seconds': grant_delay,
    }, sort_keys=True))


def verify(record, enter):
    guest.guard()
    guest.plasma_login_service()
    started = time.time()
    accounts = provision_native('trusted-soft', trusted_variants=('trusted-hard', 'trusted-soft'))
    child, other, parent_uid = (accounts[role] for role in ('child', 'other', 'parent'))
    guest.enable_diagnostics()
    system = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    owner = bus_identity(system, 'GetNameOwner', LOGIN)
    require(Gio.dbus_is_unique_name(owner), 'logind-owner')
    baseline = account_states((child, other))

    def stage(name):
        return validation_stage('plasma-policy', name, record=record)

    with (ExitStack() as scope, PersistentCaller(parent_uid) as parent,
          LogindCaller(0, owner) as root, LogindCaller(other, owner) as peer):
        original = {uid: preferences(parent, uid) for uid in (child, other)}
        require(all(not original[uid]['parent_control_enabled'] and not original[uid]['apps']
                    and baseline[uid][1] == 0 and baseline[uid][3] == [0, 0] for uid in original),
                'clean-fixture-policy-required')
        try:
            for uid in (child, other):
                scope.enter_context(conflicting_settings(uid))

            with stage('live-policy'):
                session = entry(enter, 'plasma-policy-child-initial', child)
                with LogindCaller(child, owner) as old:
                    try:
                        verify_conflicting_settings(child)
                        live_policy(enter, root, old, peer, child, session, owner, parent, record)
                    finally:
                        sign_out(child, session)

            with stage('second-managed-uid'):
                session = entry(enter, 'plasma-policy-peer-initial', other)
                try:
                    verify_conflicting_settings(other)
                    lock(root, other, session)
                    parent_control(parent, other, True)
                    require(locker_readers() == {other}, 'second-managed-uid:locker-policy-readers')
                    locker_input(enter, 'plasma-policy-peer-key', other, session, remains_locked=True)
                    protected_calls(peer, session[0], 'second-managed-uid')
                    recover(root, other, session, 'name')
                finally:
                    sign_out(other, session)
                    parent_control(parent, other, False)

            with stage('protected-first-entry'):
                session = first_protected_entry(enter, system, parent, child, owner, scope)
                verify_conflicting_settings(child)
                with LogindCaller(child, owner) as first:
                    protected_calls(first, session[0], 'protected-first-entry')
                    wait_locked(child, session)
                    locker_input(enter, 'plasma-policy-fresh-key', child, session, remains_locked=True)
                    recover(root, child, session, 'owner')
                parent_control(parent, child, False)

            with stage('station-grant-only'):
                with LogindCaller(child, owner) as caller:
                    station_approval(enter, system, root, parent, caller, accounts, child, session, record)
            require(bus_identity(system, 'GetNameOwner', LOGIN) == owner, 'logind-owner-changed')
        finally:
            with stage('restore-policy'):
                for uid in (child, other):
                    parent_request(parent, uid, 'RevokeOneTimeGrant', '(u)')
                    parent_control(parent, uid, False, original[uid]['daily_time_limit_minutes'])
                    save(parent, uid, original[uid])
                    require(preferences(parent, uid) == original[uid], 'preferences-not-restored')
                restored = account_states((child, other))
                require(all(restored[uid][1:] == baseline[uid][1:] for uid in restored),
                        'native-policy-not-restored')
    if guest.os_release().get('ID') == 'fedora':
        audit = guest.access_audit(related_only=True, since=started)
        print(json.dumps({'event': 'plasma-policy-selinux-audit', **audit}, sort_keys=True),
              file=sys.stderr, flush=True)
        require(audit.get('available'), 'audit-unavailable')
        require(not audit['denials'], 'related-selinux-denial')


if __name__ == '__main__':
    if sys.argv[1:] == ['--logind-caller']:
        logind_worker()
    else:
        require(len(sys.argv) == 3 and sys.argv[1] == '--locker-ready' and
                sys.argv[2] in ('child', 'other'), 'worker-arguments')
        uid = identities()[sys.argv[2]]
        current = desktop(uid)
        logind, _usage = installed_adapters()
        native = original_desktop(logind, uid, locked=True)
        require(current is not None and current[:2] == (native.session_id, str(native.started_monotonic))
                and visible_native_lock(uid, current[:2]), 'locker-input-target-not-ready')
        print('locker-ready', flush=True)
