"""Desktop, SSH and text-console sign-in by command over the owned VM's guarded SSH.

This module is also sent to the guest in a stdin packet. AccountsService
selects the desktop before the worker's guarded graphical authentication.
Logind, the process list and the boot journal independently prove the result.
For console routes the module uses the stock SSH client and server and the
stock getty on VT6. The worker types the account name and password at the
text console after each recipient check here.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import time


ACCOUNTS = {'parent': 'onpc-parent-jamie', 'standard': 'onpc-child-jordan', 'child': 'onpc-child-riley'}
# The worker's credential roles for the VT keyboard route.
WORKER_ROLES = {'parent': 'parent', 'standard': 'other-child'}
# Session id, session type and the processes that prove the desktop runs.
# 'default' changes no routing; GDM opens the distribution's GNOME session.
DESKTOPS = {
    'plasma': ('plasma', 'wayland', ('kwin_wayland', 'plasmashell')),
    'xfce': ('xfce', 'x11', ('xfwm4',)),
    'sway': ('sway', 'wayland', ('sway',)),
    'default': (None, 'wayland', ('gnome-shell',)),
}
# SDDM chooses these sessions in its own menu; logind's Desktop is the
# session file's DesktopNames. Kubuntu's GNOME is Ubuntu's session.
SDDM_DESKTOPS = {'plasma': 'KDE', 'gnome': 'ubuntu:GNOME', 'xfce': 'XFCE', 'sway': 'sway'}
SDDM_CURSOR = '/run/onpc-e2e-sddm-{role}.cursor'
OPEN_DESKTOP = '/run/onpc-e2e-open-desktop-{role}'
SDDM_STATE = Path('/var/lib/sddm/state.conf')
PLASMALOGIN_STATE = Path('/var/lib/plasmalogin/.local/state/plasma-login-greeterstaterc')
# Owned automatic sign-in for one account, removed again with readback.
AUTOLOGIN_FILES = {manager: Path(f'/etc/{manager}.conf.d/90-onpc-e2e-autologin.conf')
                   for manager in ('sddm', 'plasmalogin')}
DISPLAY_MANAGER_FILE = Path('/etc/X11/default-display-manager')
DISPLAY_MANAGER_LINK = Path('/etc/systemd/system/display-manager.service')
DISPLAY_MANAGER_RECORD = Path('/var/lib/onpc-e2e-display-manager.json')
MANAGER_SERVICES = {manager: Path(f'/usr/lib/systemd/system/{manager}.service')
                    for manager in ('gdm', 'sddm', 'plasmalogin')}
AUTOMATIC_DENIAL = re.compile(r'onpc\.session-limit \S+ outcome=denied-unsupported-route '
                              r'service=(sddm|gdm|plasmalogin)-autologin target=\[Child user\]')
DESKTOP_REFUSAL = 'onpc.session-limit account outcome=denied-unsupported-route service={} target=[Child user]'
DEFAULT_GNOME = ('gnome', 'gnome-wayland', 'ubuntu', 'ubuntu-wayland')
SESSION_DIRECTORIES = {'wayland': '/usr/share/wayland-sessions', 'x11': '/usr/share/xsessions'}
SWAY_PACKAGES = '/var/lib/onpc-apps/sway'
REFRESH = ('the VM baseline lacks the general desktop apps; run '
           'tools/installapps --vm NAME --overwrite-baseline for this general VM')
GATE_IDENTIFIER = 'oh-no-parent-control-session-gate'
GATE_REFUSAL = 'onpc.session-gate outcome=refused reason=limited target=[Child user]'
# pam_syslog prefixes the product's PAM records, so match their end.
PAM_DENIAL = 'onpc.pam limited sign-in outcome=denied route='
TTY = 'tty6'
TTY_NUMBER = os.makedev(4, 6)
GETTY = 'getty@tty6.service'
CURSOR = '/run/onpc-e2e-console-{role}.cursor'
SESSION_PROPERTIES = ('User', 'Class', 'Type', 'State', 'Active', 'Desktop', 'Service', 'Remote', 'TTY')
WAIT_SECONDS = 60
GREETER_WAIT_SECONDS = 120
START_WAIT_SECONDS = 240
STABLE_SECONDS = 5
TIMEOUT_SECONDS = 900

# binding -> (role, action, desktop)
BINDINGS = {'desktop-capability': (None, 'capability', None),
            'desktop-parent-plasma-visit': ('parent', 'visit', 'plasma'),
            'console-ssh-root': (None, 'ssh-root', None)}
for _role in ACCOUNTS:
    for _desktop in DESKTOPS:
        for _result in ('runs',) if _desktop == 'default' else ('runs', 'refused'):
            _binding = f'desktop-{_role}-{_desktop}-{_result}'
            BINDINGS[_binding] = (_role, _result, _desktop)
            BINDINGS[_binding + '-prepare'] = (_role, 'prepare', _desktop)
    for _desktop in ('plasma', 'default'):
        BINDINGS[f'desktop-{_role}-saved-{_desktop}'] = (_role, 'saved', _desktop)
    for _result in ('refused', 'signed-in'):
        BINDINGS[f'console-ssh-{_role}-{_result}'] = (_role, 'ssh-' + _result, None)
for _role in WORKER_ROLES:
    for _step in ('login-ready', 'password-ready', 'refused', 'signed-in'):
        BINDINGS[f'console-vt-{_role}-{_step}'] = (_role, 'vt-' + _step, None)
for _role in ACCOUNTS:
    for _desktop in SDDM_DESKTOPS:
        for _action in ('sddm-prepare', 'sddm-runs', 'sddm-refused'):
            BINDINGS[f'desktop-{_role}-{_desktop}-{_action}'] = (_role, _action, _desktop)
for _desktop in ('gnome', 'xfce', 'sway'):
    for _action in ('plasmalogin-prepare', 'plasmalogin-refused'):
        BINDINGS[f'desktop-child-{_desktop}-{_action}'] = ('child', _action, _desktop)
for _action in ('plasmalogin-opened', 'plasmalogin-left', 'plasmalogin-saved'):
    BINDINGS[f'desktop-child-gnome-{_action}'] = ('child', _action, 'gnome')
BINDINGS.update({'autologin-child-enable': ('child', 'autologin-enable', None),
                 'autologin-child-refused': ('child', 'autologin-refused', None),
                 'autologin-restore': ('child', 'autologin-restore', None),
                 'display-manager-sddm-install': (None, 'install-sddm', None),
                 'display-manager-plasmalogin-install': (None, 'install-plasmalogin', None),
                 'display-manager-sddm': (None, 'select-sddm', None),
                 'display-manager-plasmalogin': (None, 'select-plasmalogin', None),
                 'display-manager-gdm': (None, 'select-gdm', None),
                 'display-manager-restore': (None, 'restore-display-manager', None),
                 'display-manager-gnome-exemptions': (None, 'gnome-exemptions', None)})
LABELS = {'capability': 'Checking the baseline desktops for desktop sign-in',
          'prepare': 'Selecting the desktop for the guarded graphical sign-in',
          'runs': 'Checking the entered desktop and signing out',
          'visit': 'Visiting a desktop by command when the baseline has it',
          'refused': 'Checking that a desktop sign-in is refused',
          'saved': 'Reading the saved desktop choice',
          'ssh-root': 'Checking administrator SSH access',
          'ssh-refused': 'Checking that an SSH password sign-in is refused',
          'ssh-signed-in': 'Signing in over SSH with a password',
          'vt-login-ready': 'Opening the text-console login prompt',
          'vt-password-ready': 'Checking the text-console password prompt',
          'vt-refused': 'Checking that the text-console sign-in is refused',
          'vt-signed-in': 'Checking the text-console sign-in and signing out',
          'sddm-prepare': 'Arming the SDDM desktop entry observation',
          'sddm-runs': 'Reading the SDDM desktop from logind and signing out',
          'sddm-refused': 'Checking that the SDDM desktop entry is refused',
          'plasmalogin-prepare': 'Arming the Plasma Login Manager desktop entry observation',
          'plasmalogin-refused': 'Checking that the Plasma Login Manager desktop entry is refused',
          'plasmalogin-opened': 'Reading the opened desktop and showing the greeter in front of it',
          'plasmalogin-left': 'Checking that the open desktop is still running and signing out of it',
          'plasmalogin-saved': 'Reading the desktop Plasma Login Manager remembers',
          'autologin-enable': 'Enabling automatic sign-in for the next boot',
          'autologin-refused': 'Checking the refused automatic sign-in of this boot',
          'autologin-restore': 'Turning automatic sign-in off again',
          'install-sddm': 'Installing SDDM from local packages beside GDM',
          'install-plasmalogin': 'Installing Plasma Login Manager from local packages beside GDM',
          'select-sddm': 'Selecting the installed SDDM',
          'select-plasmalogin': 'Selecting the installed Plasma Login Manager',
          'select-gdm': 'Selecting the installed GDM',
          'restore-display-manager': 'Restoring the original display manager',
          'gnome-exemptions': 'Checking the effective GNOME Wayland entries at GDM'}
SSH_PASSWORD_ACTIONS = ('ssh-refused', 'ssh-signed-in')
# Each display manager change and the managers it can leave configured.
DISPLAY_MANAGER_CHANGES = {'install-sddm': ('gdm',), 'install-plasmalogin': ('gdm',),
                           'select-sddm': ('sddm',), 'select-plasmalogin': ('plasmalogin',), 'select-gdm': ('gdm',),
                           'restore-display-manager': ('gdm', 'plasmalogin')}
BOOTSTRAP = """import json, sys
packet = json.load(sys.stdin)
namespace = {'__name__': 'sign_in_routes_guest'}
exec(compile(packet.pop('program'), '<sign-in-routes>', 'exec'), namespace)
print(json.dumps(namespace['guest_main'](packet), sort_keys=True))
"""


class SignInError(RuntimeError):
    pass


def require(value, code):
    if not value:
        raise SignInError('sign-in:' + code)


def run(argv, timeout=30):
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          check=True, timeout=timeout).stdout


def wait_for(predicate, code, seconds=WAIT_SECONDS):
    deadline = time.monotonic() + seconds
    while True:
        value = predicate()
        if value:
            return value
        require(time.monotonic() < deadline, code)
        time.sleep(.5)


def sessions(uid=None, *, closing=False):
    """Live logind sessions, or only the account's user sessions; closing means logged out."""
    result = {}
    for row in run(['/usr/bin/loginctl', 'list-sessions', '--no-legend', '--no-pager']).splitlines():
        identity = row.split()[0]
        try:
            raw = run(['/usr/bin/loginctl', 'show-session', identity, '--no-pager',
                       *(f'--property={name}' for name in SESSION_PROPERTIES)])
        except subprocess.CalledProcessError:
            continue  # The session ended between list and show.
        props = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
        if (closing or props.get('State') != 'closing') and (uid is None or props.get('User') == str(uid)
                                                and props.get('Class', '').startswith('user')):
            result[identity] = props
    return result


def processes():
    """(pid, name, real uid, controlling terminal) of every process."""
    found = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            name = (entry / 'comm').read_text().strip()
            stat = (entry / 'stat').read_text()
            status = (entry / 'status').read_text()
        except OSError:
            continue  # The process exited during the scan.
        uid = next((line.split()[1] for line in status.splitlines() if line.startswith('Uid:')), None)
        found.append((int(entry.name), name, uid, int(stat[stat.rindex(')') + 2:].split()[4])))
    return found


def journal_cursor():
    return json.loads(run(['/usr/bin/journalctl', '-b', '--no-pager', '-n', '1', '-o', 'json']))['__CURSOR']


def journal_after(cursor):
    raw = run(['/usr/bin/journalctl', '-b', '--no-pager', '-n', '5000', '-o', 'json',
               '--output-fields=MESSAGE,SYSLOG_IDENTIFIER,_UID', '--after-cursor=' + cursor])
    return [record for record in map(json.loads, raw.splitlines()) if type(record.get('MESSAGE')) is str]


def pam_denied(cursor, route):
    return any(record['MESSAGE'].endswith(PAM_DENIAL + route) for record in journal_after(cursor))


# Desktops -------------------------------------------------------------------

def offline_packages(directory):
    """The local package files installapps listed in its manifest, while all still match it."""
    import hashlib
    directory = Path(directory)
    try:
        files = json.loads((directory / 'manifest.json').read_text())['files']
        intact = bool(files) and all(hashlib.sha256((directory / entry['name']).read_bytes())
                                     .hexdigest() == entry['sha256'] for entry in files)
    except (OSError, ValueError, KeyError, TypeError):
        intact = False
    require(intact, 'offline-packages-missing; ' + REFRESH)
    return [str(directory / entry['name']) for entry in files]


def gdm_x11():
    """GDM starts X11 sessions only with its X helper and an X server."""
    return (any(os.access(path, os.X_OK) for path in
                ('/usr/libexec/gdm-x-session', '/usr/lib/gdm3/gdm-x-session'))
            and any(os.access(path, os.X_OK) for path in ('/usr/bin/Xorg', '/usr/libexec/Xorg')))


def session_file(desktop):
    session, kind, _ = DESKTOPS[desktop]
    return f'{SESSION_DIRECTORIES[kind]}/{session}.desktop'


def installed(desktop):
    return Path(session_file(desktop)).is_file()


class Accounts:
    """AccountsService public properties and setters for one fixture account."""

    def __init__(self, uid):
        self.address = ['org.freedesktop.Accounts', f'/org/freedesktop/Accounts/User{uid}',
                        'org.freedesktop.Accounts.User']

    def get(self, name):
        return json.loads(run(['/usr/bin/busctl', '--system', '--json=short', 'get-property',
                               *self.address, name]))['data']

    def set(self, name, signature, value):
        run(['/usr/bin/busctl', '--system', 'call', *self.address, 'Set' + name, signature,
             str(value).lower() if signature == 'b' else value])
        wait_for(lambda: self.get(name) == value, 'accounts-readback', 10)

    def routing(self):
        return [self.get('Session'), self.get('SessionType')]


def greeter_state():
    """The sole active greeter session whose Shell runs, or None and a fixed reason."""
    current = sessions()
    if any(props.get('Class', '').startswith('user') and props.get('Remote') == 'no'
           and props.get('Type') in ('wayland', 'x11') for props in current.values()):
        return None, 'desktop-open'
    greeters = [key for key, props in current.items()
                if props.get('Class') == 'greeter' and props.get('State') == 'active']
    if len(greeters) != 1:
        return None, f'{len(greeters)}-greeters'
    owner = current[greeters[0]].get('User')
    if not any(name == 'gnome-shell' and uid == owner for _, name, uid, _ in processes()):
        return None, 'shell-missing'
    return greeters[0], 'unsettled'


def greeter_session():
    return greeter_state()[0]


def wait_for_greeter():
    """Return once one greeter has stayed up for STABLE_SECONDS.

    After a sign-out GDM can replace its new greeter within seconds (seen after
    Plasma), so a later step must not bind to the first one it sees.
    """
    deadline = time.monotonic() + GREETER_WAIT_SECONDS
    last, since = None, None
    while True:
        current, reason = greeter_state()
        if current is None or current != last:
            last, since = current, time.monotonic()
        elif time.monotonic() - since >= STABLE_SECONDS:
            return current
        require(time.monotonic() < deadline, 'greeter-not-settled-' + reason)
        time.sleep(.5)


def desktop_processes(uid, names):
    return sorted({name for _, name, owner, _ in processes() if name in names and owner == str(uid)})


def refusal_record(cursor, uid, kind):
    if kind == 'x11':
        return 'pam-x11' if pam_denied(cursor, 'x11') else None
    return 'session-gate' if any(
        record.get('SYSLOG_IDENTIFIER') == GATE_IDENTIFIER and record.get('_UID') == str(uid)
        and record['MESSAGE'] == GATE_REFUSAL for record in journal_after(cursor)) else None


def keep_kms_console_off():
    """Keep Fedora's automatic KMS console off for this boot.

    It starts on the VT an ended session leaves in front and takes DRM master
    there: a greeter starting before it lets go fails with EBUSY, and GDM gives
    up after three failures. During a console sign-in it can also replace the
    stock getty.
    """
    provider = run(['/usr/bin/systemctl', 'show', '--property=Id', '--value', 'autovt@tty6.service'])
    if provider.startswith('kmsconvt@'):
        run(['/usr/bin/systemctl', 'mask', '--runtime', 'kmsconvt@.service'])
        run(['/usr/bin/systemctl', 'stop', 'kmsconvt@*.service'], timeout=60)


def restart_display_manager():
    keep_kms_console_off()
    run(['/usr/bin/systemctl', 'restart', 'display-manager.service'], timeout=90)


def desktop_routing(accounts, desktop):
    require(accounts.get('AutomaticLogin') is False, 'automatic-login-preset')
    wait_for(greeter_session, 'greeter-not-ready', GREETER_WAIT_SECONDS)
    session, kind, _ = DESKTOPS[desktop]
    if session is not None:
        accounts.set('Session', 's', session)
        accounts.set('SessionType', 's', kind)


def desktop_running(uid, desktop, service):
    _, kind, names = DESKTOPS[desktop] if service.startswith('gdm-') else sddm_desktop(desktop, service)

    def running():
        current = sessions(uid)
        require(len(current) <= 1, 'ambiguous-session')
        if not current:
            return None
        identity, props = next(iter(current.items()))
        if props.get('State') != 'active' or not desktop_processes(uid, names):
            return None
        # GDM leaves logind's Desktop empty here; the desktop's own processes identify it.
        for name, wanted in (('Service', service), ('Type', kind), ('Remote', 'no')):
            # Session fields are fixed system values; name the mismatch for diagnosis.
            value = props.get(name) or ''
            require(value == wanted, f'unexpected-{name.lower()}-'
                    + (re.sub(r'[^a-z0-9]+', '-', value.lower()).strip('-')[:32] or 'none'))
        return identity

    identity = wait_for(running, 'desktop-not-running', START_WAIT_SECONDS)
    time.sleep(STABLE_SECONDS)
    require(running() == identity, 'desktop-not-stable')
    return identity, desktop_processes(uid, names)


def desktop_sign_out(uid, desktop, running):
    identity, found = running
    require(found, 'desktop-not-stable')
    run(['/usr/bin/loginctl', 'terminate-session', identity])
    # GDM can wait for X11 teardown or replace its first greeter after Plasma.
    wait_for(lambda: not sessions(uid, closing=True), 'sign-out-incomplete', GREETER_WAIT_SECONDS)
    restart_display_manager()
    wait_for_greeter()
    return {'result': 'ran', 'type': DESKTOPS[desktop][1], 'processes': found, 'signed_out': True}


def saved_default(accounts):
    """Whether GDM will preselect the distribution's GNOME session."""
    return (accounts.get('SessionType') in ('', 'wayland')
            and all(accounts.get(name) in ('', *DEFAULT_GNOME) for name in ('Session', 'XSession')))


def desktop_refused(uid, desktop, cursor):
    _, kind, names = DESKTOPS[desktop]

    def refused():
        require(not desktop_processes(uid, names), 'desktop-opened')
        record = refusal_record(cursor, uid, kind)
        # Wayland must return to the greeter after the session gate exits.
        return record if record and not sessions(uid) and (kind == 'x11' or greeter_session()) else None

    record = wait_for(refused, 'desktop-not-refused', START_WAIT_SECONDS)
    if kind == 'x11':
        # PAM can leave GDM on the failed password prompt. Reopen the greeter
        # only after independently observing the refusal and no desktop.
        restart_display_manager()
    wait_for_greeter()
    require(not sessions(uid) and not desktop_processes(uid, names), 'desktop-reopened')
    # The product resets a refused Wayland choice, so the next sign-in
    # preselects GNOME. PAM refuses X11 before that reset can run.
    require(kind == 'x11' or saved_default(Accounts(uid)), 'refused-desktop-remembered')
    return {'result': 'refused', 'record': record}


def valid_desktop_receipt(receipt, binding):
    return (type(receipt) is dict and receipt.keys() == {'binding', 'uid', 'cursor'}
            and receipt['binding'] == binding and type(receipt['uid']) is int
            and receipt['uid'] >= 1000 and type(receipt['cursor']) is str
            and 0 < len(receipt['cursor']) <= 512
            and receipt['cursor'].isascii() and receipt['cursor'].isprintable())


def desktop_visit(account, desktop):
    """The unlimited Parent's existing package-removal compatibility check."""
    uid = account.pw_uid
    accounts = Accounts(uid)
    original = accounts.routing()
    try:
        desktop_routing(accounts, desktop)
        try:
            accounts.set('AutomaticLogin', 'b', True)
            restart_display_manager()
            running = desktop_running(uid, desktop, 'gdm-autologin')
        finally:
            accounts.set('AutomaticLogin', 'b', False)
        return desktop_sign_out(uid, desktop, running)
    finally:
        accounts.set('Session', 's', original[0])
        accounts.set('SessionType', 's', original[1])


def capability():
    """General VMs carry Plasma, Xfce and downloaded Sway packages from installapps."""
    require(installed('plasma') and installed('xfce') and not installed('sway'),
            'desktop-apps-missing; ' + REFRESH)
    offline_packages(SWAY_PACKAGES)
    return {'result': 'capable', 'x11': gdm_x11()}


def desktop_attempt(account, action, desktop, binding, receipt):
    if action == 'saved':
        accounts = Accounts(account.pw_uid)
        session = accounts.get('Session')
        require(session == 'plasma' if desktop == 'plasma' else saved_default(accounts),
                'unexpected-saved-desktop')
        return {'result': 'saved', 'session': session}
    if action == 'visit' and not installed(desktop):
        return {'result': 'not-applicable', 'reason': desktop + '-not-installed'}
    if DESKTOPS[desktop][1] == 'x11' and not gdm_x11():
        require(receipt is None and action != 'prepare', 'desktop-x11-changed')
        return {'result': 'not-applicable', 'reason': 'gdm-x11-unavailable'}
    # Sway is installed by the case itself; the other desktops come from the baseline.
    require(desktop == 'default' or installed(desktop),
            'desktop-missing' + ('' if desktop == 'sway' else '; ' + REFRESH))
    if action == 'visit':
        return desktop_visit(account, desktop)
    accounts = Accounts(account.pw_uid)
    if action == 'prepare':
        keep_kms_console_off()
        desktop_routing(accounts, desktop)
        return {'result': 'prepared', 'receipt': {'binding': binding.removesuffix('-prepare'),
                'uid': account.pw_uid, 'cursor': journal_cursor()}}
    require(valid_desktop_receipt(receipt, binding) and receipt['uid'] == account.pw_uid,
            'desktop-attempt-order')
    require(accounts.get('AutomaticLogin') is False, 'automatic-login-enabled')
    if action == 'refused':
        return desktop_refused(account.pw_uid, desktop, receipt['cursor'])
    running = desktop_running(account.pw_uid, desktop, 'gdm-password')
    return desktop_sign_out(account.pw_uid, desktop, running)


# SDDM, automatic sign-in and the display manager -------------------------------

def sddm_desktop(desktop, provider='sddm'):
    """(session, type, processes) of a desktop chosen in a Plasma greeter's own menu."""
    return (('ubuntu' if provider == 'sddm' else 'gnome', 'wayland', ('gnome-shell',)) if desktop == 'gnome'
            else DESKTOPS[desktop])


def login_manager():
    """The configured login manager: gdm, sddm or plasmalogin."""
    return Path(os.readlink(DISPLAY_MANAGER_LINK)).name.removesuffix('.service').replace('gdm3', 'gdm')


def plasma_greeter(provider='sddm', opened=None):
    """The sole active Plasma greeter while no local desktop but session `opened` is open, or None."""
    current = {key: props for key, props in sessions().items() if key != opened}
    if any(props.get('Class', '').startswith('user') and props.get('Remote') == 'no'
           and props.get('Type') in ('wayland', 'x11') for props in current.values()):
        return None
    greeters = [key for key, props in current.items() if props.get('Class') == 'greeter'
                and props.get('State') == 'active' and props.get('Service') == provider + '-greeter']
    return greeters[0] if len(greeters) == 1 else None


def remembered_desktop(account, provider):
    """The desktop the greeter preselects, as its state file records it.

    SDDM keeps one for everyone, Plasma Login Manager one for each account."""
    from configparser import ConfigParser
    state = ConfigParser(interpolation=None)
    path = SDDM_STATE if provider == 'sddm' else PLASMALOGIN_STATE
    if path.exists():
        state.read_string(path.read_text())
    if provider == 'sddm':
        return state.get('Last', 'Session', fallback='')
    return json.loads(state.get('General', 'LastLoggedInSession', fallback='') or '{}').get(account.pw_name, '')


def greeter_attempt(role, account, provider, action, desktop):
    """A desktop entered from a Plasma greeter's session menu, or its refusal.

    Prepare arms the journal before the guarded password entry; the greeter
    itself chooses the session, so nothing here changes routing. A refusal must
    leave the same greeter and remembered desktop as prepare found them.
    """
    uid = account.pw_uid
    session, kind, names = sddm_desktop(desktop, provider)
    cursor_path = Path(SDDM_CURSOR.format(role=role))
    require(login_manager() == provider, provider + '-not-display-manager')
    require((Path(SESSION_DIRECTORIES[kind]) / f'{session}.desktop').is_file(),
            'desktop-missing' + ('' if desktop == 'sway' else '; ' + REFRESH))
    if action in ('opened', 'left'):
        return open_desktop(role, account, provider, action, desktop)
    if action == 'saved':
        require(Path(remembered_desktop(account, provider)).name.removesuffix('.desktop') == session,
                'unexpected-saved-desktop')
        return {'result': 'saved'}
    if action == 'prepare':
        require(not sessions(uid) and not cursor_path.exists(), 'desktop-attempt-order')
        greeter = wait_for(lambda: plasma_greeter(provider), 'greeter-not-ready', GREETER_WAIT_SECONDS)
        descriptor = os.open(cursor_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            json.dump([journal_cursor(), remembered_desktop(account, provider), greeter], stream)
        return {'result': 'prepared'}
    if action == 'refused':
        require(cursor_path.is_file(), 'desktop-attempt-order')
        cursor, remembered, greeter = json.loads(cursor_path.read_text())
        cursor_path.unlink()

        def refused():
            require(not desktop_processes(uid, names), 'desktop-opened')
            # Exhaustion or an unverifiable session would also leave the greeter open.
            return (any(row.get('_UID') == '0' and row['MESSAGE'] == DESKTOP_REFUSAL.format(provider)
                        for row in journal_after(cursor)) and not sessions(uid) and plasma_greeter(provider))

        wait_for(refused, 'desktop-not-refused', START_WAIT_SECONDS)
        time.sleep(STABLE_SECONDS)
        require(not sessions(uid) and not desktop_processes(uid, names), 'desktop-reopened')
        require(plasma_greeter(provider) == greeter, 'sign-in-screen-restarted')
        require(remembered_desktop(account, provider) == remembered, 'refused-desktop-remembered')
        return {'result': 'refused', 'record': 'sign-in-check'}
    require(not cursor_path.exists(), 'desktop-attempt-order')
    identity, found = desktop_running(uid, desktop, 'sddm')
    value = sessions(uid)[identity].get('Desktop', '')
    require(value == SDDM_DESKTOPS[desktop],
            'unexpected-desktop-' + (re.sub(r'[^a-z0-9]+', '-', value.lower()).strip('-')[:32] or 'none'))
    run(['/usr/bin/loginctl', 'terminate-session', identity])
    # Signed out once logind closes the session; leftover processes may keep it closing.
    wait_for(lambda: not sessions(uid), 'sign-out-incomplete', GREETER_WAIT_SECONDS)
    # SDDM reports an ended session's helper as crashed and shows no new
    # greeter, so restart it as the GDM route does.
    restart_display_manager()
    wait_for(plasma_greeter, 'greeter-not-ready', GREETER_WAIT_SECONDS)
    return {'result': 'ran', 'type': kind, 'desktop': value, 'processes': found, 'signed_out': True}


def open_desktop(role, account, provider, action, desktop):
    """Leave an entered GNOME desktop open behind the greeter, or sign out of that same one later."""
    uid, path = account.pw_uid, Path(OPEN_DESKTOP.format(role=role))
    if action == 'opened':
        identity, _found = desktop_running(uid, desktop, provider)
        require(sessions(uid)[identity].get('Desktop') == 'GNOME', 'unexpected-desktop')
        # The sign-in's own greeter leaves within seconds; one asked for earlier goes with it.
        wait_for(lambda: not any(props.get('Class') == 'greeter' for props in sessions().values()),
                 'sign-in-screen-remains')
        display = 'org.freedesktop.DisplayManager'
        seats = json.loads(run(['/usr/bin/busctl', '--system', '--json=short', 'get-property', display,
                                '/org/freedesktop/DisplayManager', display, 'Seats']))['data']
        require(len(seats) == 1, 'ambiguous-seat')
        run(['/usr/bin/busctl', '--system', 'call', display, seats[0], display + '.Seat', 'SwitchToGreeter'])
        wait_for(lambda: plasma_greeter(provider, identity), 'greeter-not-ready', GREETER_WAIT_SECONDS)
        require(list(sessions(uid)) == [identity], 'desktop-closed')
        path.write_text(identity)
        return {'result': 'opened'}
    identity = path.read_text()
    path.unlink()
    names = sddm_desktop(desktop, provider)[2]
    require(list(sessions(uid)) == [identity] and desktop_processes(uid, names), 'desktop-closed')
    runtime = f'/run/user/{uid}'
    run(['/usr/bin/setpriv', f'--reuid={uid}', f'--regid={account.pw_gid}', '--init-groups', '/usr/bin/env',
         'XDG_RUNTIME_DIR=' + runtime, f'DBUS_SESSION_BUS_ADDRESS=unix:path={runtime}/bus',
         '/usr/bin/gnome-session-quit', '--logout', '--no-prompt'])
    wait_for(lambda: not sessions(uid) and not desktop_processes(uid, names), 'sign-out-incomplete',
             GREETER_WAIT_SECONDS)
    return {'result': 'left'}


def automatic_sign_in(account, action):
    """Owned automatic sign-in for one account on the current display manager."""
    manager = login_manager()
    setting = AUTOLOGIN_FILES.get(manager)  # GDM's is an AccountsService property.
    content = f'[Autologin]\nUser={account.pw_name}\nSession=plasma\n'
    accounts = Accounts(account.pw_uid)
    if action == 'autologin-enable':
        require(not any(path.exists() for path in AUTOLOGIN_FILES.values())
                and accounts.get('AutomaticLogin') is False, 'automatic-login-preset')
        if setting is None:
            accounts.set('AutomaticLogin', 'b', True)
        else:
            setting.parent.mkdir(exist_ok=True)
            descriptor = os.open(setting, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            with os.fdopen(descriptor, 'w') as stream:
                stream.write(content)
            require(setting.read_text() == content, 'automatic-login-readback')
        return {'result': 'enabled', 'manager': manager}
    if action == 'autologin-restore':
        for path in AUTOLOGIN_FILES.values():
            if path.exists():
                require(path.read_text() == content, 'automatic-login-foreign')
                path.unlink()
        if accounts.get('AutomaticLogin') is not False:
            accounts.set('AutomaticLogin', 'b', False)
        require(not any(path.exists() for path in AUTOLOGIN_FILES.values())
                and accounts.get('AutomaticLogin') is False, 'automatic-login-readback')
        return {'result': 'restored'}
    # The boot journal and logind cover this boot from before the display manager.
    service = manager + '-autologin'

    def denied():
        raw = run(['/usr/bin/journalctl', '-b', '--no-pager', '-o', 'json', '--output-fields=MESSAGE'],
                  timeout=60)
        # journald gives non-text messages as byte arrays; like journal_after, skip them.
        messages = [record['MESSAGE'] for record in map(json.loads, raw.splitlines())
                    if type(record.get('MESSAGE')) is str]
        return any(match and match[1] + '-autologin' == service
                   for match in map(AUTOMATIC_DENIAL.match, messages))

    # GDM may still be starting; it shows no greeter after the refusal, even
    # without the product, so only a Plasma greeter's account list is required.
    wait_for(denied, 'automatic-login-not-refused', START_WAIT_SECONDS)
    wait_for(lambda: not sessions(account.pw_uid) and (manager == 'gdm' or plasma_greeter(manager)),
             'automatic-login-desktop', GREETER_WAIT_SECONDS)
    return {'result': 'refused', 'service': service}


def configured_display_manager():
    """The manager's service link and Debian's selection file, which Fedora does not have."""
    return {'file': DISPLAY_MANAGER_FILE.read_text() if DISPLAY_MANAGER_FILE.exists() else None,
            'link': os.readlink(DISPLAY_MANAGER_LINK)}


def install_login_manager(manager):
    """Add a Plasma login manager from its local packages beside the product and the selected GDM.

    The package triggers must finish the product's Plasma setup in this one
    transaction and leave GDM selected.
    """
    script = Path(f'/etc/xdg/plasma-workspace/env/zz-oh-no-parent-control-{manager}.sh')
    receipt = Path('/var/lib/oh-no-parent-control') / ('installed-plasma-' + script.name)
    require(Path('/usr/bin/oh-no-parent-control').is_file() and installed('plasma')
            and login_manager() == 'gdm', 'login-manager-preset')
    require(not any(os.path.lexists(path) for path in (MANAGER_SERVICES[manager], script, receipt)),
            'login-manager-already-installed-or-activated')
    original = configured_display_manager()
    paths = offline_packages(f'/var/lib/onpc-apps/{manager}')
    if paths[0].endswith('.rpm'):
        command = ['/usr/bin/dnf', '-y', 'install', '--setopt=install_weak_deps=False', '--disablerepo=*']
    else:
        command = ['/usr/bin/apt-get', '-o', 'DPkg::Lock::Timeout=120', 'install', '-y', '--no-install-recommends']
    environment = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8',
                   'DEBIAN_FRONTEND': 'noninteractive'}
    subprocess.run([*command, *paths], stdin=subprocess.DEVNULL, capture_output=True,
                   check=True, timeout=840, env=environment)
    require(MANAGER_SERVICES[manager].is_file() and script.is_file() and receipt.is_file()
            and receipt.read_bytes().splitlines() == [sha256(script.read_bytes()).hexdigest().encode('ascii')],
            'login-manager-package-trigger-did-not-activate')
    require(configured_display_manager() == original, 'login-manager-installation-changed-selection')
    return {'result': 'installed', 'display_manager': login_manager()}


def select_display_manager(action):
    """Select an added Plasma manager instead of GDM, or GDM on Fedora KDE, or restore the recorded one exactly."""
    if action == 'restore-display-manager':
        selected = json.loads(DISPLAY_MANAGER_RECORD.read_text())
    else:
        manager = action.removeprefix('select-')
        require(not DISPLAY_MANAGER_RECORD.exists()
                and login_manager() == ('plasmalogin' if manager == 'gdm' else 'gdm'),
                'display-manager-preset')
        require(MANAGER_SERVICES[manager].is_file(), manager + '-missing; ' + REFRESH)
        original = configured_display_manager()
        selected = {'file': None if original['file'] is None else f'/usr/bin/{manager}\n',
                    'link': str(MANAGER_SERVICES[manager])}
        DISPLAY_MANAGER_RECORD.write_text(json.dumps(original))
    if selected['file'] is not None:
        DISPLAY_MANAGER_FILE.write_text(selected['file'])
    DISPLAY_MANAGER_LINK.unlink()
    DISPLAY_MANAGER_LINK.symlink_to(selected['link'])
    run(['/usr/bin/systemctl', 'daemon-reload'], timeout=60)
    require(configured_display_manager() == selected, 'display-manager-readback')
    if action == 'restore-display-manager':
        DISPLAY_MANAGER_RECORD.unlink()
    return {'result': 'selected', 'display_manager': login_manager()}


def gnome_exemptions():
    """Read the effective stock GNOME Wayland entries in GDM's search order."""
    from configparser import ConfigParser

    require(login_manager() == 'gdm' and any(MANAGER_SERVICES[manager].is_file()
                                             for manager in ('sddm', 'plasmalogin')), 'mixed-manager-preset')
    directories = (Path('/usr/share/gdm/greeter/wayland-sessions'),
                   Path('/usr/local/share/wayland-sessions'), Path(SESSION_DIRECTORIES['wayland']))
    found = set()
    for name in (*DEFAULT_GNOME, 'gnome-classic', 'gnome-classic-wayland'):
        entry = next((directory / f'{name}.desktop' for directory in directories
                      if (directory / f'{name}.desktop').is_file()), None)
        if entry is None:
            continue
        record = ConfigParser(interpolation=None)
        record.read_string(entry.read_text())
        command = record.get('Desktop Entry', 'Exec', fallback='').split()
        require(command and Path(command[0]).name != GATE_IDENTIFIER
                and record.get('Desktop Entry', 'X-Oh-No-Parent-Control-Gate', fallback='') != 'true',
                'gdm-gnome-session-not-exempt-' + name)
        found.add(name)
    require(found.intersection(DEFAULT_GNOME), 'gdm-gnome-session-missing')
    return {'result': 'gnome-exempt'}


# SSH ------------------------------------------------------------------------

def ssh_password(name, password, known_hosts):
    """One stock-client password login on its own terminal; returns status and output words."""
    import pty
    import select
    import signal
    argv = ['/usr/bin/ssh', '-F', '/dev/null', '-o', 'PreferredAuthentications=password',
            '-o', 'PubkeyAuthentication=no', '-o', 'NumberOfPasswordPrompts=1',
            '-o', 'ConnectTimeout=10', '-o', 'StrictHostKeyChecking=yes', '-o', 'UpdateHostKeys=no',
            '-o', 'GlobalKnownHostsFile=/dev/null', '-o', 'UserKnownHostsFile=' + str(known_hosts),
            '-o', 'IdentityAgent=none', '-o', 'LogLevel=ERROR', '-T', name + '@127.0.0.1',
            '/usr/bin/id', '-u']
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execve(argv[0], argv, {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
        finally:
            os._exit(127)
    prompt = (name + "@127.0.0.1's password: ").encode()
    output, answered = bytearray(), False
    deadline = time.monotonic() + WAIT_SECONDS
    try:
        while True:
            remaining = deadline - time.monotonic()
            require(remaining > 0, 'ssh-timeout')
            if not select.select([fd], [], [], remaining)[0]:
                continue
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                chunk = b''  # The terminal closes when the client exits.
            if not chunk:
                break
            output += chunk
            require(len(output) <= 65536, 'ssh-output-bound')
            if not answered and output.endswith(prompt):
                os.write(fd, password.encode() + b'\n')
                answered = True
                output.clear()  # Keep only the server's answer.
        status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        pid = None
    finally:
        os.close(fd)
        if pid is not None:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
    require(answered, 'ssh-no-password-prompt')
    return status, output.decode(errors='replace').split()


def ssh_attempt(account, expected, password):
    import tempfile
    uid = account.pw_uid

    def ssh_sessions():
        return [key for key, props in sessions(uid).items() if props.get('Service') == 'sshd']

    require(not ssh_sessions(), 'ssh-session-preset')
    with tempfile.TemporaryDirectory(dir='/run') as directory:
        known_hosts = Path(directory, 'known_hosts')
        host_key = Path('/etc/ssh/ssh_host_ed25519_key.pub').read_text().split()[:2]
        known_hosts.write_text('127.0.0.1 ' + ' '.join(host_key) + '\n')
        cursor = journal_cursor()
        status, words = ssh_password(account.pw_name, password, known_hosts)
    if expected == 'signed-in':
        require(status == 0 and words[-1:] == [str(uid)], 'ssh-not-signed-in')
    else:
        require(status == 255 and str(uid) not in words, 'ssh-not-refused')
        wait_for(lambda: pam_denied(cursor, 'non-gdm service=sshd'), 'ssh-refusal-record-missing', 15)
    wait_for(lambda: not ssh_sessions(), 'ssh-session-remains', 15)
    return {'result': expected}


# Text console ----------------------------------------------------------------

def console_processes(name):
    return [pid for pid, comm, _, tty in processes() if comm == name and tty == TTY_NUMBER]


def screen_rows():
    """The VT6 screen as text rows, from the kernel's console memory."""
    data = Path('/dev/vcsa6').read_bytes()
    lines, columns = data[0], data[1]
    cells = data[4:4 + 2 * lines * columns:2]
    rows = [cells[index:index + columns].decode('latin-1').rstrip()
            for index in range(0, len(cells), columns)]
    return [row for row in rows if row]


def echo_disabled():
    import termios
    descriptor = os.open('/dev/' + TTY, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        return not termios.tcgetattr(descriptor)[3] & termios.ECHO
    finally:
        os.close(descriptor)


def console_active():
    return Path('/sys/class/tty/tty0/active').read_text().strip() == TTY


def select_console():
    """Start the stock getty on VT6 and show it; never retry uncertain navigation."""
    keep_kms_console_off()
    run(['/usr/bin/chvt', '6'])
    run(['/usr/bin/systemctl', 'start', GETTY])


def return_to_greeter():
    greeters = [key for key, props in sessions().items() if props.get('Class') == 'greeter']
    require(len(greeters) == 1, 'greeter-missing')
    run(['/usr/bin/loginctl', 'activate', greeters[0]])
    wait_for(lambda: sessions().get(greeters[0], {}).get('Active') == 'yes', 'greeter-not-active')


def vt_attempt(role, account, step):
    uid = account.pw_uid
    cursor_path = Path(CURSOR.format(role=role))
    recipient = {'role': WORKER_ROLES[role], 'console': TTY}
    if step == 'login-ready':
        require(not sessions(uid) and not cursor_path.exists(), 'console-preset')
        select_console()
        wait_for(lambda: console_active() and console_processes('agetty')
                 and not console_processes('login') and screen_rows()
                 and screen_rows()[-1].endswith('login:'), 'login-prompt-missing')
        return {'result': step, 'vt_recipient': {**recipient, 'prompt': 'login'}}
    if step == 'password-ready':
        # login wipes the typed name from its argv; the screen row proves it.
        def prompt():
            logins = console_processes('login')
            rows = screen_rows()
            return (console_active() and len(logins) == 1 and echo_disabled() and len(rows) >= 2
                    and rows[-1].endswith('Password:') and rows[-2].endswith('login: ' + account.pw_name)
                    and logins[0])

        recipient_pid = wait_for(prompt, 'password-prompt-missing')
        time.sleep(.5)
        require(prompt() == recipient_pid, 'password-prompt-changed')
        # The result step reads the journal after this point; refuse a replay.
        descriptor = os.open(cursor_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(journal_cursor())
        return {'result': step, 'vt_recipient': {**recipient, 'prompt': 'password', 'echo_disabled': True}}
    require(cursor_path.is_file(), 'console-order')
    cursor = cursor_path.read_text()
    cursor_path.unlink()
    if step == 'refused':
        wait_for(lambda: pam_denied(cursor, 'non-gdm service=login') and not sessions(uid),
                 'console-not-refused')
        return_to_greeter()
        require(not sessions(uid), 'console-not-refused')
        return {'result': 'refused'}

    def signed_in():
        current = [key for key, props in sessions(uid).items()
                   if props.get('Service') == 'login' and props.get('TTY') == TTY
                   and props.get('Type') == 'tty' and props.get('Remote') == 'no']
        require(len(current) <= 1, 'ambiguous-console-session')
        return current[0] if current else None

    identity = wait_for(signed_in, 'console-not-signed-in')
    run(['/usr/bin/loginctl', 'terminate-session', identity])
    wait_for(lambda: identity not in sessions(), 'console-sign-out-incomplete')
    return_to_greeter()
    return {'result': 'signed-in', 'signed_out': True}


# Guest entry and controller leaf ---------------------------------------------

def guest_main(packet):
    try:
        binding = packet.get('binding')
        require(binding in BINDINGS and os.geteuid() == 0, 'binding')
        role, action, desktop = BINDINGS[binding]
        fields = {'binding'}
        if action in SSH_PASSWORD_ACTIONS:
            fields.add('password')
        receipt = packet.get('receipt')
        if action in ('runs', 'refused') and receipt is not None:
            fields.add('receipt')
        require(packet.keys() == fields, 'packet')
        # The transport's marker guard binds every command to the owned run and
        # VM; the system-test guard would also demand the package, which case 139 removes.
        result = {'operation': binding, 'outcome': 'passed', 'interface': 'system session'}
        if action == 'capability':
            return {**result, **capability()}
        if action == 'ssh-root':
            # The transport itself is the administrator's SSH login; it keeps working.
            require(len(os.environ.get('SSH_CONNECTION', '').split()) == 4, 'root-ssh')
            return {**result, 'result': 'root-signed-in'}
        if action in DISPLAY_MANAGER_CHANGES:
            return {**result, **(install_login_manager(action.removeprefix('install-'))
                                 if action.startswith('install-') else select_display_manager(action))}
        if action == 'gnome-exemptions':
            return {**result, **gnome_exemptions()}
        account = pwd.getpwnam(ACCOUNTS[role])
        require(account.pw_uid >= 1000, 'fixture-identity')
        if action.startswith(('sddm-', 'plasmalogin-')):
            return {**result, **greeter_attempt(role, account, *action.split('-'), desktop)}
        if action.startswith('autologin-'):
            return {**result, **automatic_sign_in(account, action)}
        if action in SSH_PASSWORD_ACTIONS:
            return {**result, **ssh_attempt(account, action[4:], packet['password'])}
        if action.startswith('vt-'):
            return {**result, **vt_attempt(role, account, action[3:])}
        return {**result, **desktop_attempt(account, action, desktop, binding, receipt)}
    except SignInError as error:
        return {'error': str(error)}
    except Exception as error:
        # Account names and command output stay out of shared evidence; the
        # exception type and a failed program's name are fixed identifiers.
        detail = type(error).__name__
        if isinstance(error, subprocess.SubprocessError) and getattr(error, 'cmd', None):
            detail += '-' + Path(str(error.cmd[0])).name
        return {'error': 'sign-in:unexpected-' + re.sub(r'[^a-z0-9]+', '-', detail.lower()).strip('-')[:64]}


def expected_reply(result, binding, role, action, desktop):
    """Whether a guest reply has exactly the shape this binding declares."""
    body = {key: value for key, value in result.items()
            if key not in ('operation', 'outcome', 'interface')}
    value = body.get('result')
    if action == 'capability':
        return body.keys() == {'result', 'x11'} and value == 'capable' and type(body['x11']) is bool
    if action == 'saved':
        return body.keys() == {'result', 'session'} and value == 'saved' and type(body['session']) is str
    if action == 'sddm-runs':
        _, kind, names = sddm_desktop(desktop)
        return (body.keys() == {'result', 'type', 'desktop', 'processes', 'signed_out'}
                and value == 'ran' and body['type'] == kind and body['desktop'] == SDDM_DESKTOPS[desktop]
                and body['signed_out'] is True and type(body['processes']) is list and body['processes']
                and set(body['processes']) <= set(names))
    if action in ('sddm-refused', 'plasmalogin-refused'):
        return body == {'result': 'refused', 'record': 'sign-in-check'}
    if action in ('plasmalogin-opened', 'plasmalogin-left', 'plasmalogin-saved'):
        return body == {'result': action.removeprefix('plasmalogin-')}
    if action in DISPLAY_MANAGER_CHANGES:
        return (body.keys() == {'result', 'display_manager'}
                and value == ('installed' if action.startswith('install-') else 'selected')
                and body['display_manager'] in DISPLAY_MANAGER_CHANGES[action])
    if action == 'gnome-exemptions':
        return body == {'result': 'gnome-exempt'}
    if action == 'autologin-enable':
        return (body.keys() == {'result', 'manager'} and value == 'enabled'
                and body['manager'] in ('gdm', *AUTOLOGIN_FILES))
    if action == 'autologin-refused':
        return (body.keys() == {'result', 'service'} and value == 'refused'
                and body['service'] in ('gdm-autologin', *(name + '-autologin' for name in AUTOLOGIN_FILES)))
    if action in ('sddm-prepare', 'plasmalogin-prepare', 'autologin-restore'):
        return body == {'result': 'restored' if action == 'autologin-restore' else 'prepared'}
    if action == 'prepare':
        return (body.keys() == {'result', 'receipt'} and value == 'prepared'
                and valid_desktop_receipt(body['receipt'], binding.removesuffix('-prepare')))
    if desktop is not None and value == 'not-applicable':
        return body.keys() == {'result', 'reason'} and (
            body['reason'] == 'gdm-x11-unavailable' and DESKTOPS[desktop][1] == 'x11'
            or body['reason'] == desktop + '-not-installed' and action == 'visit')
    if action == 'refused':
        return body == {'result': 'refused',
                        'record': 'pam-x11' if DESKTOPS[desktop][1] == 'x11' else 'session-gate'}
    if action in ('runs', 'visit'):
        session, kind, names = DESKTOPS[desktop]
        return (body.keys() == {'result', 'type', 'processes', 'signed_out'}
                and value == 'ran' and body['type'] == kind and body['signed_out'] is True
                and type(body['processes']) is list and body['processes']
                and set(body['processes']) <= set(names))
    if action in ('vt-login-ready', 'vt-password-ready'):
        prompt = action[3:].removesuffix('-ready')
        return body == {'result': action[3:], 'vt_recipient': {
            'role': WORKER_ROLES[role], 'console': TTY, 'prompt': prompt,
            **({'echo_disabled': True} if prompt == 'password' else {})}}
    return body == {'ssh-root': {'result': 'root-signed-in'}, 'ssh-refused': {'result': 'refused'},
                    'ssh-signed-in': {'result': 'signed-in'}, 'vt-refused': {'result': 'refused'},
                    'vt-signed-in': {'result': 'signed-in', 'signed_out': True}}[action]


def observe(transport, binding, *, receipt=None):
    """Shared controller leaf; the transport already binds the owned VM and attempt."""
    import watch_activity
    from private_artifacts import require as expect

    expect(binding in BINDINGS, 'sign-in:binding')
    role, action, desktop = BINDINGS[binding]
    packet = {'program': Path(__file__).read_text(), 'binding': binding}
    if receipt is not None:
        expect(action in ('runs', 'refused') and valid_desktop_receipt(receipt, binding),
               'sign-in:desktop-attempt-order')
        packet['receipt'] = receipt
    if action in SSH_PASSWORD_ACTIONS:
        from test_account_password import read_password
        packet['password'] = read_password()
        watch_activity.secret(packet['password'])
    detail = ', '.join(value for value in (role, desktop) if value)
    with watch_activity.operation(LABELS[action] + (f' [{detail}]' if detail else '')):
        raw = transport.call(['/usr/bin/python3', '-I', '-c', BOOTSTRAP],
                             input=json.dumps(packet).encode('ascii'), timeout=TIMEOUT_SECONDS)
    expect(type(raw) is bytes and 0 < len(raw) <= 2048, 'sign-in:response-bound')
    result = json.loads(raw)
    expect(type(result) is dict, 'sign-in:response')
    if 'error' in result:
        # Only fixed guest codes, optionally with the fixed refresh guidance.
        code, _, guidance = str(result['error']).partition('; ')
        expect(False, str(result['error']) if re.fullmatch(r'sign-in:[a-z0-9-]+', code)
               and guidance in ('', REFRESH) else 'sign-in:operation-failed')
    common = {'operation': binding, 'outcome': 'passed', 'interface': 'system session'}
    expect({key: result.get(key) for key in common} == common
           and expected_reply(result, binding, role, action, desktop), 'sign-in:response')
    return result
