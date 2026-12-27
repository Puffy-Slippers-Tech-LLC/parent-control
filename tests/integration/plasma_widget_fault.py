#!/usr/bin/python3
"""Engineering-only Plasma widget faults for E2E-078 and E2E-079.

The countdown widget is optional (ONPC-CORE-TIME-003). These actions remove it
without touching the package, Plasma or the request app, and read its actual
absence on the child's live bus:

- `isolate` renames only the installed applet directory to a hidden sibling
  while the child is signed out; `restore` renames the same directory back.
- `hold` gives the child's running Plasma shell unit a runtime `Restart=no`
  drop-in and starts a shell observer on the child's bus; `crash` kills the
  recorded shell as the child, keeping KWin and the session; `release` removes
  the hold and starts the shell unit, as the held automatic restart would.

One root-only record per fault binds each action to this attempt, boot and the
recorded identities. Continued shell absence needs the observer's unbroken
heartbeat as well as fresh reads. Broker diagnostics are private reads of the
product log, never a customer assertion.
"""
import json
import os
import pwd
from datetime import datetime, timezone
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

import system_guest as guest

PLUGIN = 'com.puffyslippers.ohnoParentControl'
CLOCK = 'org.kde.plasma.digitalclock'
APPLET = Path('/usr/share/plasma/plasmoids') / PLUGIN
# A sibling outside every Plasma package directory, on the same filesystem.
ISOLATED = Path('/usr/share/plasma/.onpc-e2e-isolated-applet')
PACKAGE = 'oh-no-parent-control'
REQUEST_APP = Path('/usr/bin/oh-no-parent-control-child')
REQUEST_ENTRY = Path('/usr/share/applications/com.puffyslippers.OhNoParentControl.ChildRequest.desktop')
SHELL_BINARY = Path('/usr/bin/plasmashell')
APPLET_RECORD = guest.PAYLOAD / 'private/plasma-widget-applet.json'
SHELL_RECORD = guest.PAYLOAD / 'private/plasma-widget-shell.json'
BOOT = Path('/proc/sys/kernel/random/boot_id')
CHILD = 'onpc-child-riley'
SHELL = 'org.kde.plasmashell'
KWIN = 'org.kde.KWin'
SHELL_UNIT = 'plasma-plasmashell.service'
HOLD = 'onpc-e2e-restart-hold.conf'
OBSERVER_UNIT = 'onpc-e2e-shell-observer.service'
OBSERVER_LOG = 'onpc-e2e-shell-observer.jsonl'
# The observer reads the shell's owner every two seconds; a longer silence is a gap.
HEARTBEAT_NS = 2_000_000_000
GAP_NS = 10_000_000_000
TIMEOUT = 90
OBSERVER = r'''
import json, os, sys, time
from gi.repository import Gio, GLib
NAME = 'org.kde.plasmashell'
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
def write(kind, **value):
    os.write(fd, (json.dumps({'kind': kind, 'ns': time.monotonic_ns(), **value}) + '\n').encode())
    os.fsync(fd)
def owner():
    try:
        return bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                             'GetNameOwner', GLib.Variant('(s)', (NAME,)), GLib.VariantType.new('(s)'),
                             Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
    except GLib.Error as error:
        if error.matches(Gio.dbus_error_quark(), Gio.DBusError.NAME_HAS_NO_OWNER):
            return ''
        raise
def changed(_connection, _sender, _path, _interface, _signal, parameters):
    _name, old, new = parameters.unpack()
    write('owner', old=old, new=new)
# Subscribe before the first read, so no change can fall between them.
bus.signal_subscribe('org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged',
                     '/org/freedesktop/DBus', NAME, Gio.DBusSignalFlags.NONE, changed)
write('ready', owner=owner())
def poll():
    write('poll', owner=owner())
    return True
GLib.timeout_add(%d, poll)
GLib.MainLoop().run()
''' % (HEARTBEAT_NS // 1_000_000)


def require(condition, category):
    guest.require(condition, 'plasma-widget:' + category)


def boot():
    return BOOT.read_text().strip()


def now():
    return datetime.now(timezone.utc).isoformat()


def write_record(path, value, *, create=False):
    directory = path.parent
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == info.st_gid == 0
            and stat.S_IMODE(info.st_mode) == 0o700, 'record-directory')
    flags = os.O_WRONLY | os.O_NOFOLLOW | (os.O_CREAT | os.O_EXCL if create else os.O_TRUNC)
    fd = os.open(path, flags, 0o600)
    try:
        os.write(fd, json.dumps(value, sort_keys=True).encode())
        os.fsync(fd)
    finally:
        os.close(fd)


def read_record(path, marker, states):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == info.st_gid == 0
            and stat.S_IMODE(info.st_mode) == 0o600, 'record-owner')
    value = json.loads(path.read_text())
    require(value.get('run') == marker['run'] and value.get('boot') == boot()
            and value.get('state') in states, 'record-identity')
    return value


def identity(path):
    info = path.lstat()
    return [info.st_dev, info.st_ino]


def child():
    account = pwd.getpwnam(CHILD)
    require(account.pw_uid >= 1000, 'child-identity')
    return account


def environment(account):
    runtime = Path('/run/user') / str(account.pw_uid)
    info = runtime.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == account.pw_uid, 'runtime-owner')
    info = (runtime / 'bus').lstat()
    require(stat.S_ISSOCK(info.st_mode) and info.st_uid == account.pw_uid, 'bus-owner')
    return {'HOME': account.pw_dir, 'USER': account.pw_name, 'LANG': 'C.UTF-8', 'PATH': '/usr/bin:/bin',
            'XDG_RUNTIME_DIR': str(runtime), 'DBUS_SESSION_BUS_ADDRESS': 'unix:path=' + str(runtime / 'bus')}


def as_child(account, argv, *, timeout=30):
    """One command as the child on its own user bus; fixed failure categories only."""
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
                              timeout=timeout, env=environment(account), user=account.pw_uid,
                              group=account.pw_gid,
                              extra_groups=os.getgrouplist(account.pw_name, account.pw_gid)).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        require(False, 'child-command')


def busctl(account, *arguments, reply_type):
    reply = json.loads(as_child(account, ['/usr/bin/busctl', '--user', '--json=short', '--timeout=10s',
                                          'call', *arguments]))
    require(reply.get('type') == reply_type and len(reply.get('data', ())) == 1, 'bus-reply')
    return reply['data'][0]


def owner_pid(account, name):
    """The process owning a name on the child's bus, or None without an owner."""
    bus = ('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus')
    if not busctl(account, *bus, 'NameHasOwner', 's', name, reply_type='b'):
        return None
    return busctl(account, *bus, 'GetConnectionUnixProcessID', 's', name, reply_type='u')


def started(pid):
    """A process's start time in clock ticks since boot, or None once it is gone."""
    try:
        return int(Path(f'/proc/{pid}/stat').read_text().rsplit(') ', 1)[1].split()[19])
    except (FileNotFoundError, ProcessLookupError):
        return None


def process(account, name):
    pid = owner_pid(account, name)
    require(pid is not None, 'missing-' + name.rsplit('.', 1)[1].lower())
    return [pid, started(pid)]


def unit(account, name, *properties):
    """The requested properties of a user unit; an omitted (empty) value reads as ''."""
    rows = dict(line.split('=', 1) for line in as_child(account, [
        '/usr/bin/systemctl', '--user', 'show', *('--property=' + item for item in properties), name]).splitlines()
        if '=' in line)
    require(set(rows) <= set(properties), 'unit-properties')
    return {item: rows.get(item, '') for item in properties}


def plasma_session(account):
    """The child's one logged-in local Plasma Wayland session and its properties."""
    rows = guest.run(['loginctl', 'list-sessions', '--no-legend', '--no-pager'], timeout=15).splitlines()
    names = ('User', 'Active', 'State', 'Type', 'Desktop', 'Class', 'Remote', 'Seat', 'LockedHint')
    found = []
    for row in rows:
        session = row.split()[0]
        try:
            # logind omits empty properties, such as a manager session's seat.
            props = dict(line.split('=', 1) for line in guest.run(
                ['loginctl', 'show-session', session, '--no-pager', *('--property=' + name for name in names)],
                timeout=15).splitlines() if '=' in line)
        except guest.CommandError:
            continue  # The session ended between the list and the read.
        # Each signed-in user also has a seatless `manager` session.
        if (props.get('User') == str(account.pw_uid) and props.get('Class') == 'user'
                and props.get('State') != 'closing'):
            found.append((session, props))
    require(len(found) <= 1, 'child-sessions')
    if not found:
        return None
    session, props = found[0]
    require(props.get('Type') == 'wayland' and props.get('Desktop') == 'KDE' and props.get('Remote') == 'no'
            and props.get('Seat') == 'seat0', 'child-session')
    return session, props


def unlocked_session(account):
    current = plasma_session(account)
    require(current is not None and current[1].get('Active') == 'yes' and current[1].get('State') == 'active'
            and current[1].get('LockedHint') == 'no', 'child-desktop-unlocked')
    return current[0]


def shell_layout(account):
    """Whether the live shell knows the plugin, and every panel's screen and widget types."""
    text = ('print(JSON.stringify({known: Array.prototype.indexOf.call(knownWidgetTypes, %s) >= 0, '
            'panels: panels().map(function (p) { return {screen: p.screen, '
            'widgets: p.widgets().map(function (w) { return w.type; })}; })}));' % json.dumps(PLUGIN))
    value = json.loads(busctl(account, SHELL, '/PlasmaShell', 'org.kde.PlasmaShell', 'evaluateScript',
                              's', text, reply_type='s').strip())
    require(type(value.get('known')) is bool and type(value.get('panels')) is list, 'shell-layout')
    return value


def package_intact():
    rpm = guest.package_path().suffix == '.rpm'
    status = guest.run(['rpm', '-q', '--queryformat', '%{NAME}', PACKAGE] if rpm else
                       ['dpkg-query', '--show', '--showformat=${Status}', PACKAGE], timeout=30)
    require(status == (PACKAGE if rpm else 'install ok installed'), 'package-not-installed')
    require(REQUEST_APP.is_file() and REQUEST_ENTRY.is_file() and SHELL_BINARY.is_file(), 'request-app-missing')


def broker_events(event, since):
    """Broker rows of one event written at or after an ISO time on this guest's clock."""
    from product_logs import read_events

    moment = datetime.fromisoformat(since)
    return [row for row in read_events('broker') if row.get('event') == event
            and datetime.fromisoformat(row['timestamp']) >= moment]


# --- Uninstalled applet (E2E-078) ---

def isolate():
    marker = guest.guard()
    account = child()
    require(not APPLET_RECORD.exists() and not os.path.lexists(ISOLATED), 'stale-isolation')
    # Plasma reads its widget packages when the shell starts.
    require(plasma_session(account) is None, 'child-signed-in')
    info = APPLET.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == info.st_gid == 0
            and (APPLET / 'metadata.json').is_file(), 'applet-owner')
    package_intact()
    value = {'run': marker['run'], 'boot': boot(), 'applet': identity(APPLET), 'state': 'isolating',
             'isolated_at': now()}
    write_record(APPLET_RECORD, value, create=True)
    os.rename(APPLET, ISOLATED)
    require(identity(ISOLATED) == value['applet'] and not os.path.lexists(APPLET), 'applet-not-isolated')
    value['state'] = 'isolated'
    write_record(APPLET_RECORD, value)
    package_intact()
    return {'applet_isolated': True, 'package_installed': True, 'request_app_present': True}


def isolated(marker):
    value = read_record(APPLET_RECORD, marker, ('isolated',))
    require(not os.path.lexists(APPLET) and identity(ISOLATED) == value['applet'], 'applet-returned')
    return value


def widget_absent():
    """On the child's active unlocked desktop the running shell has panels, but no plugin or widget."""
    marker = guest.guard()
    isolated(marker)
    account = child()
    session = unlocked_session(account)
    deadline = time.monotonic() + TIMEOUT
    # Just after sign-in the shell starts, then answers scripts before its layout has a panel.
    while True:
        layout = {'panels': []}
        if owner_pid(account, SHELL) is not None:
            try:
                layout = shell_layout(account)
            except guest.GuestError:
                pass  # Still starting; the deadline bounds the wait.
        if any(panel['screen'] >= 0 and CLOCK in panel['widgets'] for panel in layout['panels']):
            break
        require(time.monotonic() < deadline, 'panel-missing')
        time.sleep(1)
    require(not layout['known'] and not any(PLUGIN in panel['widgets'] for panel in layout['panels']),
            'widget-present')
    require(unlocked_session(account) == session, 'child-session-changed')
    return {'widget_absent': True, 'shell_running': True, 'panels': True}


def widget_warning():
    """Since isolation the broker reported the unavailable widget; the limits went on regardless."""
    marker = guest.guard()
    value = isolated(marker)
    deadline = time.monotonic() + TIMEOUT
    while not any(row['fields'].get('stage') == 'widget'
                  for row in broker_events('core.plasma-panel', value['isolated_at'])):
        require(time.monotonic() < deadline, 'widget-warning-missing')
        time.sleep(2)
    return {'widget_unavailable_reported': True}


def restore():
    marker = guest.guard()
    value = read_record(APPLET_RECORD, marker, ('isolating', 'isolated', 'restored'))
    if value['state'] != 'restored':
        require(not os.path.lexists(APPLET) and identity(ISOLATED) == value['applet'], 'applet-changed')
        os.rename(ISOLATED, APPLET)
        value['state'] = 'restored'
        write_record(APPLET_RECORD, value)
    require(identity(APPLET) == value['applet'] and not os.path.lexists(ISOLATED), 'applet-not-restored')
    package_intact()
    return {'applet_restored': True}


# --- Crashed shell (E2E-079) ---

def hold_path(account):
    return Path(environment(account)['XDG_RUNTIME_DIR']) / 'systemd/user' / (SHELL_UNIT + '.d') / HOLD


def observer_path(account):
    return Path(environment(account)['XDG_RUNTIME_DIR']) / OBSERVER_LOG


def observations(account, value):
    """The observer's records, from its owned file, while its recorded invocation still runs."""
    current = unit(account, OBSERVER_UNIT, 'ActiveState', 'InvocationID')
    require(current == {'ActiveState': 'active', 'InvocationID': value['observer']}, 'observer-stopped')
    path = observer_path(account)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == account.pw_uid and info.st_nlink == 1
                and [info.st_dev, info.st_ino] == value['observer_log'] and info.st_size < 4 * 1024 * 1024,
                'observer-log')
        data = os.read(fd, info.st_size)
    finally:
        os.close(fd)
    return [json.loads(line) for line in data.decode().splitlines()]


def kept(account, value):
    """KWin and the child's original session are still running."""
    require(process(account, KWIN) == value['kwin'], 'kwin-replaced')
    current = plasma_session(account)
    require(current is not None and current[0] == value['session'], 'child-session-changed')
    return current[1]


def hold():
    marker = guest.guard()
    account = child()
    require(not SHELL_RECORD.exists(), 'stale-hold')
    session = unlocked_session(account)
    shell = process(account, SHELL)
    state = unit(account, SHELL_UNIT, 'ActiveState', 'MainPID', 'InvocationID', 'Restart', 'NRestarts')
    require(state['ActiveState'] == 'active' and int(state['MainPID']) == shell[0]
            and re.fullmatch(r'[0-9a-f]{32}', state['InvocationID']) and state['Restart'] != 'no', 'shell-unit')
    path = hold_path(account)
    require(not os.path.lexists(path) and not os.path.lexists(observer_path(account)), 'stale-hold')
    value = {'run': marker['run'], 'boot': boot(), 'state': 'holding', 'session': session, 'shell': shell,
             'kwin': process(account, KWIN), 'unit': state, 'hold': None, 'observer': None, 'observer_log': None}
    write_record(SHELL_RECORD, value, create=True)
    as_child(account, ['/usr/bin/mkdir', '-p', str(path.parent)])
    as_child(account, ['/usr/bin/python3', '-I', '-c', 'import os, sys\n'
                       'fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)\n'
                       'os.write(fd, b"[Service]\\nRestart=no\\n")\nos.fsync(fd)', str(path)])
    value['hold'] = identity(path)
    write_record(SHELL_RECORD, value)
    as_child(account, ['/usr/bin/systemctl', '--user', 'daemon-reload'], timeout=60)
    require(unit(account, SHELL_UNIT, 'Restart')['Restart'] == 'no', 'hold-not-applied')
    as_child(account, ['/usr/bin/systemd-run', '--user', '--quiet', '--collect', '--unit=' + OBSERVER_UNIT,
                       '/usr/bin/python3', '-I', '-c', OBSERVER, str(observer_path(account))])
    value['observer'] = unit(account, OBSERVER_UNIT, 'InvocationID')['InvocationID']
    deadline = time.monotonic() + 30
    while not os.path.lexists(observer_path(account)) or not observations(
            account, {**value, 'observer_log': identity(observer_path(account))}):
        require(time.monotonic() < deadline, 'observer-not-ready')
        time.sleep(.5)
    value['observer_log'] = identity(observer_path(account))
    ready = observations(account, value)[0]
    require(ready['kind'] == 'ready' and ready['owner'] != '', 'observer-not-ready')
    # The shell, its unit and the session are the ones recorded before the hold.
    require(process(account, SHELL) == shell and unlocked_session(account) == session, 'shell-replaced')
    value['state'] = 'held'
    write_record(SHELL_RECORD, value)
    return {'restart_held': True, 'observer_ready': True}


def crash():
    marker = guest.guard()
    account = child()
    value = read_record(SHELL_RECORD, marker, ('held',))
    require(unlocked_session(account) == value['session'] and process(account, SHELL) == value['shell'],
            'shell-replaced')
    kept(account, value)
    observations(account, value)
    value.update(state='crashing', crashed_at=now(), crashed_ns=time.monotonic_ns())
    write_record(SHELL_RECORD, value)
    # Only the recorded process, as the child: it can neither catch nor delay this signal.
    as_child(account, ['/usr/bin/kill', '-KILL', str(value['shell'][0])])
    deadline = time.monotonic() + 30
    while (started(value['shell'][0]) == value['shell'][1] or owner_pid(account, SHELL) is not None
           or unit(account, SHELL_UNIT, 'ActiveState')['ActiveState'] not in ('failed', 'inactive')):
        require(time.monotonic() < deadline, 'shell-not-crashed')
        time.sleep(.5)
    value['state'] = 'crashed'
    write_record(SHELL_RECORD, value)
    props = kept(account, value)
    require(props.get('Active') == 'yes' and props.get('LockedHint') == 'no', 'child-desktop-changed')
    absent(account, value)
    return {'shell_crashed': True, 'restart_held': True, 'kwin_kept': True, 'session_kept': True}


def absent(account, value):
    """No shell since the crash: unbroken observer heartbeat, no owner, no new unit invocation."""
    records = observations(account, value)
    require(records[0]['kind'] == 'ready' and all(record['kind'] in ('ready', 'owner', 'poll')
                                                  for record in records), 'observer-records')
    # A poll can read the owner just before the kill; absence starts at the observed loss.
    loss = next((index for index, record in enumerate(records) if record['kind'] == 'owner'
                 and record['ns'] >= value['crashed_ns'] and not record['new']), None)
    require(loss is not None, 'shell-loss-unobserved')
    require(not any(record.get('new') or record['kind'] == 'poll' and record['owner']
                    for record in records[loss + 1:]), 'shell-returned')
    # The heartbeat covers the whole interval since the crash, up to this read.
    beats = [record['ns'] for record in records if record['kind'] in ('ready', 'poll')]
    covered = [beat for beat in beats if beat >= value['crashed_ns'] - GAP_NS]
    require(covered and covered[0] <= value['crashed_ns'] and time.monotonic_ns() - covered[-1] <= GAP_NS
            and all(later - earlier <= GAP_NS for earlier, later in zip(covered, covered[1:])),
            'observer-gap')
    require(owner_pid(account, SHELL) is None, 'shell-returned')
    state = unit(account, SHELL_UNIT, 'ActiveState', 'InvocationID', 'NRestarts')
    require(state['ActiveState'] in ('failed', 'inactive') and state['InvocationID'] in ('', value['unit']['InvocationID'])
            and state['NRestarts'] == value['unit']['NRestarts'], 'shell-restarted')
    kept(account, value)


def shell_absent():
    marker = guest.guard()
    account = child()
    absent(account, read_record(SHELL_RECORD, marker, ('crashed',)))
    return {'shell_absent': True, 'continuously_observed': True}


def release():
    marker = guest.guard()
    account = child()
    value = read_record(SHELL_RECORD, marker, ('crashed',))
    absent(account, value)
    as_child(account, ['/usr/bin/systemctl', '--user', 'stop', OBSERVER_UNIT], timeout=60)
    log = observer_path(account)
    require(identity(log) == value['observer_log'], 'observer-log')
    log.unlink()
    path = hold_path(account)
    require(identity(path) == value['hold'] and path.read_bytes() == b'[Service]\nRestart=no\n', 'hold-changed')
    path.unlink()
    as_child(account, ['/usr/bin/systemctl', '--user', 'daemon-reload'], timeout=60)
    require(unit(account, SHELL_UNIT, 'Restart')['Restart'] == value['unit']['Restart'], 'hold-not-released')
    value.update(state='released', released_at=now())
    write_record(SHELL_RECORD, value)
    as_child(account, ['/usr/bin/systemctl', '--user', 'start', SHELL_UNIT], timeout=120)
    deadline = time.monotonic() + TIMEOUT
    while (pid := owner_pid(account, SHELL)) is None:
        require(time.monotonic() < deadline, 'shell-not-started')
        time.sleep(.5)
    state = unit(account, SHELL_UNIT, 'ActiveState', 'MainPID', 'InvocationID')
    require(state['ActiveState'] == 'active' and int(state['MainPID']) == pid
            and state['InvocationID'] != value['unit']['InvocationID'], 'shell-not-started')
    kept(account, value)
    return {'restart_released': True, 'shell_running': True}


def shell_signals():
    """While the shell was gone the broker reported only that it was missing.

    The returned widget is read on the desktop; the broker's recovery line is
    best-effort and not a contract.
    """
    marker = guest.guard()
    value = read_record(SHELL_RECORD, marker, ('released',))
    crashed, released = (datetime.fromisoformat(value[key]) for key in ('crashed_at', 'released_at'))
    require(crashed < released, 'record-order')
    missing = [row for row in broker_events('core.plasma-panel', value['crashed_at'])
               if datetime.fromisoformat(row['timestamp']) < released]
    require(missing and all(row['fields'].get('stage') == 'shell' for row in missing), 'shell-warning')
    return {'missing_shell_reported': True}


if __name__ == '__main__':
    actions = {'isolate': isolate, 'widget-absent': widget_absent, 'widget-warning': widget_warning,
               'restore': restore, 'hold': hold, 'crash': crash, 'shell-absent': shell_absent,
               'release': release, 'shell-signals': shell_signals}
    guest.require(len(sys.argv) == 2 and sys.argv[1] in actions, 'plasma-widget:arguments')
    print(json.dumps(actions[sys.argv[1]](), sort_keys=True))
