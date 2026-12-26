"""Installed account/routing admission, separate from final-exec and UI proof."""

import ctypes
from contextlib import ExitStack, contextmanager
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import os
from pathlib import Path
import pwd
import select
import signal
import stat
import subprocess
import sys

import system_guest as guest


PLASMA_SERVICES = ('sddm', 'plasmalogin')
SERVICES = ('gdm-password', *PLASMA_SERVICES, 'login', 'sshd', 'su-l')
USERS = {'ordinary': 'onpc-parent-jamie', 'other': 'onpc-child-jordan',
         'kiosk': 'oh-no-parent-control'}
INTERFACE = 'org.freedesktop.Accounts.User'
DEDICATED = ('oh-no-parent-control', 'wayland')
PAM_SYSTEM_ERR = 4
PAM_PERM_DENIED = 6
PAM_AUTH_ERR = 7
PAM_SESSION_ERR = 14
DURABLE_SERVICES = ('gdm-password', *PLASMA_SERVICES, 'systemd-user')
LOGIN_CHECK = Path('/usr/libexec/oh-no-parent-control-login-check')
PLASMA_ENTRY = Path('/usr/share/wayland-sessions/plasma.desktop')
PLASMA_OVERRIDE = Path('/usr/local/share/wayland-sessions/plasma.desktop')
BREEZE_IMPORT = 'QML_IMPORT_PATH=/usr/share/oh-no-parent-control/plasmalogin'
BREEZE_COMPONENTS = '/usr/lib64/qt6/qml/org/kde/breeze/components'
# The station check's answer to each launch request a Plasma greeter could make.
STATION_ROUTES = {
    'account': 'allowed', 'session': 'allowed', 'wrong-uid': 'account',
    'absent-route': 'plasma-route', 'retired-station-command': 'plasma-route',
    'unwrapped-choice': 'plasma-route', 'stale-choice': 'plasma-route'}


def display_service():
    """The active login manager's normal sign-in service."""
    return guest.display_pam_services()[0]


def admission_service():
    """A service whose account step alone takes and checks the station lease.

    A Plasma login manager's account step also needs the launch request of its
    own root helper. Synthetic callers there use the shared login account gate,
    which takes the same admission lease.
    """
    display = display_service()
    return 'login' if display in PLASMA_SERVICES else display


def station_shell():
    """Plasma Login Manager hides accounts whose shell is the usual nologin path."""
    return ('/usr/libexec/oh-no-parent-control-nologin' if display_service() == 'plasmalogin'
            else '/usr/sbin/nologin')


def vendor_caller(service, role):
    """Fedora's login manager label is needed to take the station's shared lease."""
    return (role == 'kiosk' and guest.package_path().suffix == '.rpm' and
            (service in ('gdm-password', *PLASMA_SERVICES) or service == admission_service()))


def empty_token_conversation(user, *, token=b''):
    """A real libpam conversation; station probes retain the empty default.

    PAM takes ownership of calloc/strdup responses on success. Keep the callback
    alive until pam_end; reject unknown styles and bound the provider's batch.
    Ordinary-account collateral probes may supply their existing fixture token.
    """
    class Message(ctypes.Structure):
        _fields_ = [('style', ctypes.c_int), ('message', ctypes.c_char_p)]

    class Response(ctypes.Structure):
        _fields_ = [('response', ctypes.c_void_p), ('code', ctypes.c_int)]

    callback_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int,
        ctypes.POINTER(ctypes.POINTER(Message)), ctypes.POINTER(ctypes.POINTER(Response)),
        ctypes.c_void_p)
    libc = ctypes.CDLL('libc.so.6')
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.calloc.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]
    libc.strdup.restype = ctypes.c_void_p
    libc.free.argtypes = [ctypes.c_void_p]

    @callback_type
    def reply(count, messages, output, _data):
        if count < 1 or count > 16 or not messages or not output:
            return 19  # PAM_CONV_ERR
        styles = [messages[index].contents.style for index in range(count)]
        if any(style not in (1, 2, 3, 4) for style in styles):
            return 19
        allocation = libc.calloc(count, ctypes.sizeof(Response))
        if not allocation:
            return 5  # PAM_BUF_ERR
        responses = ctypes.cast(allocation, ctypes.POINTER(Response))
        for index, style in enumerate(styles):
            if style in (1, 2):
                value = libc.strdup(token if style == 1 else user.encode())
                if not value:
                    for previous in range(index):
                        libc.free(responses[previous].response)
                    libc.free(allocation)
                    return 5
                responses[index].response = value
        output[0] = responses
        return 0

    return reply


def pam_account(service, role, *, hold=None):
    """Use libpam's installed configuration, with no authentication or session.

    The caller bounds this worker. No password, replacement PAM configuration,
    shell change or executable fixture can cause an inconclusive login failure
    to masquerade as the installed account gate's permission denial.
    """
    result = pam_callback(service, role, 'account', hold=hold)
    return {'account': result['status'], 'end': result['end']}


def pam_callback(service, role, callback, *, durable=False, hold=None, token=b''):
    """Call exactly one installed PAM boundary and retire its real handle."""
    guest.guard()
    services = DURABLE_SERVICES if durable else SERVICES
    guest.require(service in services and role in USERS and
                  callback in ('account', 'session', 'authentication-account') and
                  (durable or callback == 'account') and
                  (callback != 'authentication-account' or
                   (service == 'gdm-password' and hold is None and
                    (role == 'kiosk' and token == b'' or
                     role in ('ordinary', 'other') and isinstance(token, bytes) and
                     1 <= len(token) <= 256 and b'\0' not in token))),
                  'kiosk-admission:arguments')
    if (service in ('gdm-password', *PLASMA_SERVICES) and role == 'kiosk' and
            guest.package_path().suffix == '.rpm'):
        from system_kiosk_confinement import caller_identity
        guest.require(Path('/proc/self/attr/current').read_text().strip().rstrip('\0') ==
                      caller_identity(service)[0], 'kiosk-admission:caller-context')
    # pam_start otherwise falls back to "other" for a missing service.
    configurations = [Path(root) / service for root in ('/etc/pam.d', '/usr/lib/pam.d')]
    path = next((path for path in configurations if path.exists() or path.is_symlink()), None)
    guest.require(path is not None, 'kiosk-admission:missing-service')
    info = path.lstat()
    guest.require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
                  not info.st_mode & 0o022, 'kiosk-admission:unsafe-service')
    account = pwd.getpwnam(USERS[role])
    guest.require(account.pw_uid > 0, 'kiosk-admission:identity')
    pam = ctypes.CDLL('libpam.so.0')

    class Conversation(ctypes.Structure):
        _fields_ = [('conv', ctypes.c_void_p), ('appdata_ptr', ctypes.c_void_p)]

    pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                             ctypes.POINTER(Conversation), ctypes.POINTER(ctypes.c_void_p)]
    for name in ('pam_acct_mgmt', 'pam_open_session', 'pam_close_session', 'pam_end'):
        getattr(pam, name).argtypes = [ctypes.c_void_p, ctypes.c_int]
        getattr(pam, name).restype = ctypes.c_int
    pam.pam_start.restype = ctypes.c_int
    reply = empty_token_conversation(account.pw_name, token=token) if callback == 'authentication-account' else None
    handle = ctypes.c_void_p()
    conversation = Conversation(ctypes.cast(reply, ctypes.c_void_p).value if reply else None, None)
    guest.require(pam.pam_start(service.encode(), account.pw_name.encode(),
                               ctypes.byref(conversation), ctypes.byref(handle)) == 0,
                  'kiosk-admission:pam-start')
    status = 4  # PAM_SYSTEM_ERR if the account call fails before returning.
    closed = None
    authenticated = accounted = None
    try:
        if callback == 'authentication-account':
            pam.pam_authenticate.argtypes = [ctypes.c_void_p, ctypes.c_int]
            pam.pam_authenticate.restype = ctypes.c_int
            authenticated = status = pam.pam_authenticate(handle, 0)
            if authenticated == 0:
                accounted = status = pam.pam_acct_mgmt(handle, 0)
        else:
            operation = pam.pam_acct_mgmt if callback == 'account' else pam.pam_open_session
            status = operation(handle, 0)
        if hold is not None:
            hold(status)
    finally:
        try:
            if callback == 'session' and status == 0:
                closed = pam.pam_close_session(handle, 0)
        finally:
            ended = pam.pam_end(handle, status)
    if callback == 'authentication-account':
        return {'authenticate': authenticated, 'account': accounted, 'end': ended}
    return {'callback': callback, 'status': status, 'close': closed, 'end': ended}


def root_uids(pid):
    """Check real, effective, saved and filesystem IDs independently of PAM."""
    rows = (Path('/proc') / str(pid) / 'status').read_text().splitlines()
    values = next((line.split()[1:] for line in rows if line.startswith('Uid:')), [])
    guest.require(values == ['0'] * 4, 'kiosk-admission:held-root-credentials')
    return [int(value) for value in values]


def held_worker(service):
    """Keep the actual installed PAM handle until controller EOF, at most 240s."""
    guest.guard()
    root_uids(os.getpid())

    def hold(status):
        guest.require(status == 0, 'kiosk-admission:held-account-status')
        ready = {'pid': os.getpid(), 'uids': root_uids(os.getpid()), 'account': status}
        print(json.dumps(ready, sort_keys=True), flush=True)
        poll = select.poll()
        poll.register(0, select.POLLIN | select.POLLHUP)
        guest.require(bool(poll.poll(240000)), 'kiosk-admission:held-expired')
        guest.require(os.read(0, 1) == b'', 'kiosk-admission:held-release-protocol')
        root_uids(os.getpid())

    result = pam_account(service, 'kiosk', hold=hold)
    print(json.dumps(result, sort_keys=True), flush=True)
    guest.require(result == {'account': 0, 'end': 0}, 'kiosk-admission:held-end-status')


@contextmanager
def held_account(record):
    """Yield only a live, root, directly owned worker holding a real PAM handle.

    Normal release is controller EOF followed by pam_end and a normal exit.
    Exceptional cleanup signals only the pidfd of this directly spawned child
    (or its still-unreaped child PID if acquiring that pidfd itself failed).
    """
    from system_kiosk_confinement import exited, lifecycle_event, lifecycle_wait, pam_caller_command

    guest.guard()
    with ExitStack() as resources:
        caller = ['/usr/bin/python3', '-B']
        if guest.package_path().suffix == '.rpm':
            caller = resources.enter_context(pam_caller_command(guest.PAYLOAD, 'gdm-password'))
        child = subprocess.Popen(
            [*caller, str(Path(__file__).resolve()), 'held-account', admission_service()],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, close_fds=True)
        pidfd = None
        try:
            pidfd = os.pidfd_open(child.pid)
            ready = lifecycle_event(child.stdout.fileno())
            guest.require(type(ready) is dict and ready == {
                'pid': child.pid, 'uids': [0, 0, 0, 0], 'account': 0},
                'kiosk-admission:held-ready')
            root_uids(child.pid)
            guest.require(not exited(pidfd), 'kiosk-admission:held-premature-exit')
            record('onpc.kiosk.admission.held-ready', json.dumps(ready, sort_keys=True))
            yield child.pid
            guest.require(not exited(pidfd), 'kiosk-admission:held-premature-exit')
            root_uids(child.pid)
            child.stdin.close()
            finished = lifecycle_event(child.stdout.fileno())
            record('onpc.kiosk.admission.held-ended', json.dumps(finished, sort_keys=True))
            guest.require(type(finished) is dict and finished == {'account': 0, 'end': 0},
                          'kiosk-admission:held-end-status')
            child.returncode = lifecycle_wait(child.pid, pidfd)
            guest.require(child.returncode == 0, 'kiosk-admission:held-exit-status')
        finally:
            failure = sys.exc_info()[1]
            cleanup_errors = []
            try:
                child.stdin.close()
            except BaseException as error:
                cleanup_errors.append(error)
            try:
                if child.poll() is None:
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        if pidfd is None:
                            child.kill()  # Direct unreaped child; no reusable PID lookup.
                        else:
                            try:
                                signal.pidfd_send_signal(pidfd, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                        child.wait(timeout=10)
            except BaseException as error:
                cleanup_errors.append(error)
            try:
                child.stdout.close()
            except BaseException as error:
                cleanup_errors.append(error)
            if pidfd is not None:
                try:
                    os.close(pidfd)
                except BaseException as error:
                    cleanup_errors.append(error)
            if cleanup_errors:
                if failure is None:
                    raise cleanup_errors[0]
                failure.add_note('kiosk-admission:held-cleanup-failed')


def probe(service, role, expected, stage, record):
    """Check an exact account status, or any refusal when expected is None."""
    guest.guard()
    guest.require(service in SERVICES and role in USERS and
                  (type(expected) is int or expected is None),
                  'kiosk-admission:arguments')
    with ExitStack() as resources:
        caller = ['/usr/bin/python3', '-B']
        if vendor_caller(service, role):
            from system_kiosk_confinement import pam_caller_command
            # Match the distribution caller for the shared admission lock;
            # this is engineering setup, not a private-runtime MAC assertion.
            caller = resources.enter_context(pam_caller_command(guest.PAYLOAD, service))
        raw = guest.commands.run([
            *caller, str(Path(__file__).resolve()), 'pam-account', service, role],
            timeout=45, merge_stderr=False)
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise guest.GuestError('kiosk-admission:worker-result') from None
    guest.require(type(result) is dict and set(result) == {'account', 'end'} and
                  all(type(value) is int for value in result.values()),
                  'kiosk-admission:worker-result')
    # Retain the actual native statuses even when the assertion fails.
    record('onpc.kiosk.admission.' + stage, json.dumps(result, sort_keys=True))
    accepted = result['account'] > 0 if expected is None else result['account'] == expected
    guest.require(accepted and result['end'] == 0,
                  'kiosk-admission:unexpected-status:' + stage)


def terminal_admission_probes(stage, record, *, early_refusal, refused=False):
    """Check ordinary controls and, after removal refusal, kiosk rejection.

    Early refusals publish no quarantine. Use the qualified child-invoked
    login-shell gate there: an account-only login callback is not a complete
    terminal login. Later refusals also retain the vendor account-expiry gate.
    """
    service = 'su-l' if early_refusal else 'login'
    for role in ('ordinary', 'other'):
        probe(service, role, 0, stage + '.' + role, record)
    if refused:
        probe(service, 'kiosk', None, stage + '.kiosk', record)


def durable_probe(service, role, callback, expected, stage, record):
    """Observe the lifecycle's distribution-only barriers after payload erasure.

    Session probes deliberately call only open_session: they test the durable
    refusal, not successful GDM account/session composition or public entry.
    """
    guest.guard()
    guest.require(service in DURABLE_SERVICES and role in USERS and
                  callback in ('account', 'session') and type(expected) is int,
                  'kiosk-admission:arguments')
    with ExitStack() as resources:
        caller = ['/usr/bin/python3', '-B']
        if service != 'systemd-user' and role == 'kiosk' and guest.package_path().suffix == '.rpm':
            from system_kiosk_confinement import pam_caller_command
            # This baseline native caller route uses no erased product config.
            caller = resources.enter_context(pam_caller_command(guest.PAYLOAD, service))
        raw = guest.commands.run([
            *caller, str(Path(__file__).resolve()), 'pam-durable', service, role, callback],
            timeout=45, merge_stderr=False)
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise guest.GuestError('kiosk-admission:worker-result') from None
    guest.require(type(result) is dict and
                  set(result) == {'callback', 'status', 'close', 'end'} and
                  type(result['callback']) is str and
                  type(result['status']) is int and type(result['end']) is int and
                  (result['close'] is None or type(result['close']) is int),
                  'kiosk-admission:worker-result')
    record('onpc.kiosk.admission.' + stage, json.dumps(result, sort_keys=True))
    guest.require(result == {'callback': callback, 'status': expected,
                            'close': 0 if callback == 'session' and expected == 0 else None,
                            'end': 0}, 'kiosk-admission:unexpected-status:' + stage)


def empty_authentication_probe(expected_account, stage, record, *, expected_authenticate=0):
    """Observe empty-token authentication and its subsequent account authority."""
    guest.guard()
    guest.require(type(expected_authenticate) is int and expected_authenticate >= 0 and
                  ((expected_authenticate == 0 and type(expected_account) is int and
                    expected_account >= 0) or
                   (expected_authenticate != 0 and expected_account is None)),
                  'kiosk-admission:arguments')
    with ExitStack() as resources:
        caller = ['/usr/bin/python3', '-B']
        if guest.package_path().suffix == '.rpm':
            from system_kiosk_confinement import pam_caller_command
            caller = resources.enter_context(pam_caller_command(guest.PAYLOAD, 'gdm-password'))
        raw = guest.commands.run([
            *caller, str(Path(__file__).resolve()), 'pam-authentication-account'],
            timeout=45, merge_stderr=False)
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise guest.GuestError('kiosk-admission:worker-result') from None
    guest.require(type(result) is dict and set(result) == {'authenticate', 'account', 'end'} and
                  type(result['authenticate']) is int and type(result['end']) is int and
                  (result['account'] is None or type(result['account']) is int),
                  'kiosk-admission:worker-result')
    record('onpc.kiosk.admission.' + stage, json.dumps(result, sort_keys=True))
    guest.require(result == {'authenticate': expected_authenticate,
                            'account': expected_account, 'end': 0},
                  'kiosk-admission:unexpected-status:' + stage)


def routing(uid):
    from system_assertions import account_properties
    values = account_properties(uid, INTERFACE, {'Session': 's', 'SessionType': 's'})
    return values['Session'], values['SessionType']


def set_routing(uid, values):
    for method, value in zip(('SetSession', 'SetSessionType'), values):
        guest.run(['busctl', '--system', 'call', 'org.freedesktop.Accounts',
                   f'/org/freedesktop/Accounts/User{uid}', INTERFACE, method, 's', value])
    guest.require(routing(uid) == values, 'kiosk-admission:routing-write')


def routing_variations():
    """Finite one-input controls, each interpreted from dedicated Wayland."""
    alternate = ('plasma' if display_service() in PLASMA_SERVICES else
                 'gnome' if guest.package_path().suffix == '.rpm' else 'ubuntu')
    guest.require((Path('/usr/share/wayland-sessions') / (alternate + '.desktop')).is_file(),
                  'kiosk-admission:alternate-session-missing')
    return {'normal': DEDICATED, 'alternate-session': (alternate, DEDICATED[1]),
            'empty-fields': ('', ''), 'alternate-transport': (DEDICATED[0], 'x11')}


def routing_outage_probe(record, *, expected=0):
    """Real installed account callbacks while the caller owns discovery loss.

    Discovery is not an admission dependency. The caller restores its exact
    service state before checking fresh public use.
    """
    guest.require(type(expected) is int and expected in (0, 4), 'kiosk-admission:outage-expectation')
    probe('gdm-password', 'ordinary', 0, 'routing-outage.ordinary', record)
    probe('gdm-password', 'kiosk', expected, 'routing-outage.station', record)


def identity_helper_recovery():
    """One unavailable executable, restored before the caller's public history."""
    from system_kiosk_confinement import wait_kiosk_inactive

    guest.guard()
    guest.enable_diagnostics()
    wait_kiosk_inactive(pwd.getpwnam(USERS['kiosk']))
    results = []

    def record(stage, value):
        results.append({'stage': stage, 'value': value})
        print(json.dumps(results[-1], sort_keys=True), file=sys.stderr, flush=True)

    helper = Path('/usr/libexec/oh-no-parent-control-login-check')
    fd = os.open(helper, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        def identity(info):
            return (info.st_dev, info.st_ino, info.st_uid, info.st_gid,
                    info.st_nlink, info.st_mode, info.st_size)

        before = identity(os.fstat(fd))
        guest.require(stat.S_ISREG(before[5]) and before[2:5] == (0, 0, 1)
                      and stat.S_IMODE(before[5]) == 0o755 and 0 < before[6] <= 65536,
                      'identity-helper:unsafe-file')
        original = os.pread(fd, 65537, 0)

        def current(expected):
            guest.require(identity(os.fstat(fd)) == expected == identity(helper.lstat())
                          and os.pread(fd, 65537, 0) == original,
                          'identity-helper:file-changed')

        current(before)
        probe('gdm-password', 'kiosk', 0, 'helper.healthy', record)
        unavailable = (*before[:5], stat.S_IFREG | 0o644, before[6])
        try:
            current(before)
            os.fchmod(fd, 0o644)
            current(unavailable)
            probe('gdm-password', 'kiosk', 4, 'helper.unavailable', record)
            probe('gdm-password', 'ordinary', 0, 'helper.ordinary', record)
        finally:
            # Restore only the exact file and mode this attempt changed. No
            # helper replacement, account/routing edit or admission-state erase.
            current(unavailable)
            os.fchmod(fd, 0o755)
            current(before)
        probe('gdm-password', 'kiosk', 0, 'helper.restored-fresh', record)
        current(before)
    finally:
        os.close(fd)
    wait_kiosk_inactive(pwd.getpwnam(USERS['kiosk']))
    return {'qualified': True, 'restored': True, 'controls': results,
            'public_acceptance': False}


@contextmanager
def recorded_refusal(message, category):
    """Require the product's own journal record of what the caller does here."""
    from system_entry_ordering import journal_cursor, journal_lines
    from system_graphical_expiry import wait_for

    cursor = journal_cursor()
    yield
    # pam_syslog prefixes the module and phase to the native module's records.
    wait_for(lambda: any(line.endswith(message) for _, line in journal_lines(cursor)),
             f'kiosk-admission:{category}-not-recorded', timeout=15)


def verify_gates(record):
    """Observe installed account gates without changing retained routing state."""
    guest.guard()
    guest.enable_diagnostics()
    kiosk, ordinary = (pwd.getpwnam(USERS[role]) for role in ('kiosk', 'ordinary'))
    guest.require(kiosk.pw_uid != ordinary.pw_uid and kiosk.pw_shell == station_shell(),
                  'kiosk-admission:identities')
    # su-l's ordinary positive follows the kiosk refusal below. Each probe has
    # a fresh PAM handle; the post-refusal control also detects collateral
    # denial, so no duplicate ordinary-before probe is needed.
    display = display_service()
    for service in (display, 'login', 'sshd'):
        probe(service, 'ordinary', 0, service + '.ordinary-before', record)
    if display in PLASMA_SERVICES:
        # A standalone PAM caller has no root helper launch request. Require
        # the shared route's fail-closed result and its specific journal record.
        with recorded_refusal('onpc.pam kiosk identity stage=account outcome=unavailable '
                              'reason=plasma-route', 'station-route'):
            probe(display, 'kiosk', PAM_SYSTEM_ERR, 'station-unauthenticated', record)
    probe(admission_service(), 'kiosk', 0, 'dedicated-before', record)
    # The actual child-invoked su-l route is qualified separately. These
    # callbacks protect its native predicate, not terminal/SSH execution.
    probe('su-l', 'kiosk', PAM_PERM_DENIED, 'su-l.denied', record)
    probe('su-l', 'ordinary', 0, 'su-l.ordinary-after', record)


def verify(record):
    guest.guard()
    guest.enable_diagnostics()
    kiosk, ordinary = (pwd.getpwnam(USERS[role]) for role in ('kiosk', 'ordinary'))
    guest.require(kiosk.pw_uid != ordinary.pw_uid and kiosk.pw_shell == station_shell(),
                  'kiosk-admission:identities')
    original = routing(kiosk.pw_uid)
    ordinary_routing = routing(ordinary.pw_uid)
    # Observe effective per-user SSH configuration only; this invokes no child
    # SSH operation and supplies no qualification of that login route.
    ssh = guest.run(['/usr/sbin/sshd', '-T', '-C',
                     'user=' + kiosk.pw_name + ',host=localhost,addr=127.0.0.1'])
    settings = {name.lower(): value for name, value in
                (line.split(' ', 1) for line in ssh.splitlines() if ' ' in line)}
    guest.require(settings.get('usepam') == 'yes' and
                  settings.get('pamservicename', 'sshd') == 'sshd',
                  'kiosk-admission:ssh-pam-routing')
    record('onpc.kiosk.admission.ssh-installed-pam', True)
    try:
        verify_gates(record)
        # Saved preferences cannot attest to GDM's selected executable. Account
        # admission must accept each value without changing the saved default.
        for stage, values in routing_variations().items():
            # The first cell is the prepared dedicated routing. When it is
            # already selected, verify_gates just observed its real admission;
            # avoid two no-op setters and another identical PAM worker.
            if stage == 'normal' and values == original:
                guest.require(routing(kiosk.pw_uid) == original,
                              'kiosk-admission:routing-changed:' + stage)
                continue
            set_routing(kiosk.pw_uid, values)
            probe(admission_service(), 'kiosk', 0, stage + '.allowed', record)
            guest.require(routing(kiosk.pw_uid) == values,
                          'kiosk-admission:routing-changed:' + stage)
            record('onpc.kiosk.admission.' + stage + '.unchanged', True)
        set_routing(kiosk.pw_uid, original)
        probe(admission_service(), 'kiosk', 0, 'dedicated-after', record)
        guest.require(routing(kiosk.pw_uid) == original and
                      routing(ordinary.pw_uid) == ordinary_routing,
                      'kiosk-admission:routing-changed')
    finally:
        # Public setters restore only this attempt's deliberate kiosk mutation.
        if routing(kiosk.pw_uid) != original:
            set_routing(kiosk.pw_uid, original)


def station_routes():
    """Ask the installed station check about each launch request.

    Only a login manager's root helper carries a launch request, so this worker
    supplies one. The account record, session entries and logind stay real.
    """
    from system_kiosk_confinement import installed_configuration

    guest.guard()
    loader = SourceFileLoader('installed_login_check', str(LOGIN_CHECK))
    check = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(check)
    sys.path.append('/usr/lib/oh-no-parent-control/broker')
    from oh_no_parent_control import desktops, greeter_return

    service = display_service()
    uid = pwd.getpwnam(USERS['kiosk']).pw_uid
    choice = os.fsencode(installed_configuration(PLASMA_ENTRY, 'Desktop Entry')['Exec'])
    gate = os.fsencode(check.GATE)
    wrapped = gate + b' ' + choice
    os.environ.update(
        PAM_USER=USERS['kiosk'], PAM_SERVICE=service, XDG_SESSION_TYPE='wayland',
        DESKTOP_SESSION=str(PLASMA_OVERRIDE) if desktops.login_manager(service).entry_is_path
        else PLASMA_OVERRIDE.stem)
    outcomes = {}
    for name, stage, command, bound in (
            ('account', 'account', wrapped, uid), ('session', 'session', wrapped, uid),
            ('wrong-uid', 'account', wrapped, uid + 1), ('absent-route', 'account', None, uid),
            ('retired-station-command', 'account', gate, uid),
            ('unwrapped-choice', 'account', choice, uid),
            ('stale-choice', 'session', wrapped + b' --previous', uid)):
        records = []
        check.record = lambda _stage, outcome, reason='none': records.append(
            outcome if outcome == 'allowed' else reason)
        greeter_return.helper_attempt = lambda _manager, _username: (command, 0)
        os.environ['ONPC_PAM_UID'] = str(bound)
        status = check.main(['--kiosk-' + stage])
        guest.require(len(records) == 1 and (status == 0) == (records == ['allowed']),
                      'kiosk-admission:station-route-result:' + name)
        outcomes[name] = records[0]
    return outcomes


def verify_plasma_admission(record):
    """Station entry through a Plasma login manager, one changed input at a time."""
    from system_graphical_expiry import wait_for
    from system_plasma_expiry import stopped_broker
    from system_product_failures import allow_product_fault

    guest.guard()

    def routes(stage, **changed):
        result = json.loads(guest.commands.run(
            ['/usr/bin/python3', '-B', str(Path(__file__).resolve()), 'station-routes'],
            timeout=45, merge_stderr=False))
        record('onpc.kiosk.admission.' + stage, json.dumps(result, sort_keys=True))
        guest.require(result == {**STATION_ROUTES, **changed}, 'kiosk-admission:' + stage)

    routes('station-routes')
    # The station must still open to show why requests are unavailable.
    with allow_product_fault('child', 'dependency'), stopped_broker(lambda _identity: None):
        routes('station-routes-without-policy')
    with recorded_refusal('onpc.pam diagnostic stage=station-session reason=proof-missing '
                          f'code={PAM_SESSION_ERR}', 'missing-lease'):
        durable_probe(display_service(), 'kiosk', 'session', PAM_SESSION_ERR,
                      'station-missing-lease', record)

    gated, local = PLASMA_OVERRIDE.read_bytes(), PLASMA_ENTRY.read_bytes()
    try:
        # An administrator's own entry stays theirs, so it cannot open the station.
        with recorded_refusal('onpc.session-gate sync outcome=not-gated session=plasma', 'local-entry'):
            PLASMA_OVERRIDE.write_bytes(local)
        guest.require(PLASMA_OVERRIDE.read_bytes() == local, 'kiosk-admission:local-entry-changed')
        routes('station-local-entry', session='plasma-route')
        PLASMA_OVERRIDE.unlink()
        wait_for(lambda: PLASMA_OVERRIDE.is_file() and PLASMA_OVERRIDE.read_bytes() == gated,
                 'kiosk-admission:entry-not-restored', timeout=30)
        routes('station-restored-entry')
    finally:
        if not PLASMA_OVERRIDE.is_file() or PLASMA_OVERRIDE.read_bytes() != gated:
            PLASMA_OVERRIDE.write_bytes(gated)
    if display_service() == 'plasmalogin':
        verify_greeter_import(record)


def verify_greeter_import(record):
    """The station tile's Breeze import belongs to the greeter alone."""
    from system_kiosk_confinement import PROC, user_command
    from system_wellbeing_qualification import owned_manager

    def show(account, unit, name):
        return user_command(account, ['/usr/bin/systemctl', '--user', 'show', '--value',
                                      '--property=' + name, unit]).decode().strip()

    pid = show(pwd.getpwnam('plasmalogin'), 'plasma-login.service', 'MainPID')
    guest.require(pid.isdecimal() and int(pid) > 1 and
                  BREEZE_IMPORT.encode() in (PROC / pid / 'environ').read_bytes().split(b'\0'),
                  'kiosk-admission:greeter-import')
    # KWin starts the locker, so its unit's environment is also the locker's.
    account = pwd.getpwnam(USERS['ordinary'])
    with owned_manager(account, category='kiosk-admission:desktop-import'):
        environments = [user_command(account, ['/usr/bin/systemctl', '--user',
                                               'show-environment']).decode()]
        for unit in ('plasma-kwin_wayland.service', 'plasma-plasmashell.service',
                     'plasma-ksmserver.service'):
            guest.require(show(account, unit, 'LoadState') == 'loaded',
                          'kiosk-admission:desktop-unit-missing')
            environments.append(show(account, unit, 'Environment'))
    guest.require(not any('QML_IMPORT_PATH' in value for value in environments),
                  'kiosk-admission:desktop-import')
    changed = guest.commands.run(['rpm', '--verify', 'plasma-workspace'], check=False,
                                 timeout=60, merge_stderr=False).decode()
    guest.require(BREEZE_COMPONENTS not in changed, 'kiosk-admission:stock-components-changed')
    record('onpc.kiosk.admission.greeter-import', 'greeter-only; stock-components-unchanged')


if __name__ == '__main__':
    if sys.argv[1:] == ['identity-helper-recovery']:
        print(json.dumps(identity_helper_recovery(), sort_keys=True))
    elif len(sys.argv) == 3 and sys.argv[1] == 'ordinary-authentication':
        token = sys.stdin.buffer.read(257)
        print(json.dumps(pam_callback('gdm-password', sys.argv[2], 'authentication-account',
                                      durable=True, token=token), sort_keys=True))
    elif len(sys.argv) == 3 and sys.argv[1] == 'held-account':
        held_worker(sys.argv[2])
    elif sys.argv[1:] == ['station-routes']:
        print(json.dumps(station_routes(), sort_keys=True))
    elif sys.argv[1:] == ['pam-authentication-account']:
        print(json.dumps(pam_callback('gdm-password', 'kiosk', 'authentication-account', durable=True),
                         sort_keys=True))
    elif len(sys.argv) == 5 and sys.argv[1] == 'pam-durable':
        print(json.dumps(pam_callback(sys.argv[2], sys.argv[3], sys.argv[4], durable=True),
                         sort_keys=True))
    else:
        guest.require(len(sys.argv) == 4 and sys.argv[1] == 'pam-account',
                      'kiosk-admission:arguments')
        original_uids = os.getresuid()
        try:
            if sys.argv[2] == 'su-l':
                guest.guard()
                caller = pwd.getpwnam(USERS['other'])
                guest.require(caller.pw_uid > 0, 'kiosk-admission:caller-identity')
                # Match setuid su's child real UID, retaining effective/saved root.
                # Fedora's vendor stack otherwise short-circuits account checks
                # for a root real UID before reaching the product module.
                os.setresuid(caller.pw_uid, 0, 0)
                guest.require(os.getresuid() == (caller.pw_uid, 0, 0),
                              'kiosk-admission:caller-credentials')
            result = pam_account(sys.argv[2], sys.argv[3])
        finally:
            os.setresuid(*original_uids)
        print(json.dumps(result, sort_keys=True))
