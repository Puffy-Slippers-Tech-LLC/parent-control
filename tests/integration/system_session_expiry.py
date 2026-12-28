"""Installed expiry diagnostics inside the exclusively leased test guest.

PAM probes use the installed stack and real pam_systemd from a transient service,
outside the SSH session. They do not claim to be a graphical GDM login. Only the
outer VM lease restores the guest; no process or session is discovered for killing.
"""

import ctypes
import configparser
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import pwd
import re
import sys
import tempfile
import time

import system_guest as guest
from system_assertions import accepted, account_property, account_state, account_states, call

LIMITS = 'com.endlessm.ParentalControls.SessionLimits'
GDM_PASSWORD = 'gdm-password'
UNPAIRED_SERVICES = ('login', 'sshd')
AUTOLOGIN_SERVICES = ('gdm-autologin', 'sddm-autologin', 'plasmalogin-autologin')
SERVICES = (GDM_PASSWORD, *AUTOLOGIN_SERVICES, *UNPAIRED_SERVICES)
PLASMA_SERVICES = ('sddm', 'plasmalogin')
# Automatic and unpaired sign-ins refuse limited children at the account step.
PAM_PERM_DENIED = 6
PAM_NEW_AUTHTOK_REQD = 12
PAM_CHANGE_EXPIRED_AUTHTOK = 0x20
NON_GDM_DENIAL = 'onpc.pam limited sign-in outcome=denied route=non-gdm service='
# Installed admission and scope discovery must have time to run while the
# guest is busy. The native module tests exercise the exact one-second cap.
PAM_GRANT_SECONDS = 150
PAM_SCOPE_TIMEOUT = PAM_GRANT_SECONDS + 60
PAM_SCOPE_CLASS = 'background-light'
# Cover both reply/readback pairs, the switch readback and the next
# authentication with room left before the original grant expires.
REQUEST_EXTENSION_SECONDS = 600


class PamScopeObserver:
    """Read native session/scope state without exec after pam_selinux opens it."""

    def __init__(self):
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def call(self, destination, path, interface, method, signature, values, result):
        return self.bus.call_sync(destination, path, interface, method,
            self.GLib.Variant(signature, values), self.GLib.VariantType.new(result),
            self.Gio.DBusCallFlags.NONE, 10000, None).unpack()[0]

    def property(self, destination, path, interface, name):
        return self.call(destination, path, 'org.freedesktop.DBus.Properties',
                         'Get', '(ss)', (interface, name), '(v)')

    def scope(self, session):
        guest.require(re.fullmatch(r'[a-zA-Z0-9_-]+', session), 'expiry:pam-session-identity')
        path = self.call('org.freedesktop.login1', '/org/freedesktop/login1',
                         'org.freedesktop.login1.Manager', 'GetSession', '(s)', (session,), '(o)')
        guest.require(self.property('org.freedesktop.login1', path,
                      'org.freedesktop.login1.Session', 'Class') == PAM_SCOPE_CLASS,
                      'expiry:pam-session-class')
        scope = self.property('org.freedesktop.login1', path,
                              'org.freedesktop.login1.Session', 'Scope')
        guest.require(isinstance(scope, str) and
                      re.fullmatch(r'session-[a-zA-Z0-9_-]+\.scope', scope),
                      'expiry:scope-witness-identity')
        path = self.call('org.freedesktop.systemd1', '/org/freedesktop/systemd1',
                         'org.freedesktop.systemd1.Manager', 'GetUnit', '(s)', (scope,), '(o)')
        runtime = self.property('org.freedesktop.systemd1', path,
                                'org.freedesktop.systemd1.Scope', 'RuntimeMaxUSec')
        guest.require(type(runtime) is int and 0 <= runtime < 2 ** 64,
                      'expiry:scope-runtime-response')
        return scope, path, 'infinity' if runtime == 2 ** 64 - 1 else str(runtime) + 'us'

    def active(self, path):
        return self.property('org.freedesktop.systemd1', path,
                             'org.freedesktop.systemd1.Unit', 'ActiveState') == 'active'


def identities():
    guest.guard()
    guest.enable_diagnostics()
    names = {'child': 'onpc-child-riley', 'other': 'onpc-child-jordan',
             'parent': 'onpc-parent-jamie'}
    result = {role: pwd.getpwnam(name).pw_uid for role, name in names.items()}
    guest.require(len(set(result.values())) == 3, 'expiry:fixture-identities')
    return result


def grant(uid, seconds):
    guest.guard()
    # Fixture setup uses the same public property that the product writes. It
    # is not recorded as an approved request or a customer interaction.
    issued = int(time.time())
    set_fixture_grant(uid, (issued, seconds))
    return issued + seconds


def set_fixture_grant(uid, value):
    guest.guard()
    issued, seconds = value
    guest.run(['busctl', '--system', 'set-property', 'org.freedesktop.Accounts',
               f'/org/freedesktop/Accounts/User{uid}', LIMITS, 'ActiveExtension',
               '(tu)', str(issued), str(seconds)])
    guest.require(account_property(uid, LIMITS, 'ActiveExtension') == [issued, seconds],
                  'expiry:fixture-grant-readback')


def wait_for_grant_expiry(expires_at):
    end = time.monotonic() + PAM_SCOPE_TIMEOUT
    while (remaining := expires_at - time.time()) > 0:
        budget = end - time.monotonic()
        guest.require(budget > 0, 'expiry:pam-grant-did-not-expire')
        time.sleep(min(remaining, budget, 1))


@contextmanager
def interrupted_usage_reader():
    """Stop the installed usage service under an attempt-owned activation mask."""
    # Use the dependency's actual D-Bus activation unit; never guess an alias
    # or mask an arbitrary unit supplied by fixture state.
    activation = configparser.ConfigParser()
    activation.read('/usr/share/dbus-1/system-services/org.freedesktop.MalcontentTimer1.service')
    unit = activation.get('D-BUS Service', 'SystemdService')
    guest.require(unit == 'malcontent-timerd.service', 'usage-read:activation-unit')
    mask = Path('/run/systemd/system') / unit
    identity = guest.runtime_service_mask(unit, category='usage-read')
    try:
        # The daemon can finish at its 30-second inactivity boundary. Allow
        # systemd's native 90-second stop budget plus transport headroom rather
        # than racing that normal exit with a 30-second command deadline.
        guest.run(['systemctl', 'stop', unit])
        stopped = guest.parse_properties(guest.run([
            'systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'MainPID']),
            ('ActiveState', 'MainPID'), category='usage-read:service-state')
        guest.require(stopped['ActiveState'] in ('inactive', 'failed') and stopped['MainPID'] == '0',
                      'usage-read:service-not-stopped')
        yield
        guest.runtime_service_mask(unit, category='usage-read', identity=identity)
    finally:
        guest.remove_runtime_service_mask(unit, identity, category='usage-read')
        guest.run(['systemctl', 'start', unit], timeout=30)
    guest.require(not mask.exists() and not mask.is_symlink(), 'usage-read:mask-retained')


def verify_usage_reader_recovery(record):
    """Obligation 143: real child-scoped usage read, outage and identical retry.

    No policy, grant, clock or usage records are injected. The broker has no
    cached estimate: an unavailable read must return an error, never a balance.
    The outer installed runner owns account isolation and baseline restoration.
    """
    from system_product_failures import allow_product_fault

    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    operation = ('GetTimeStatus', '(uu)', (child, 120))
    before = account_states((child, accounts['other']))
    initial = accepted(call(parent, *operation), category='usage-read:initial-query')
    guest.require(len(initial) == 4 and initial[2] == 120
                  and initial[3] == max(initial[:2]) + 120,
                  'usage-read:initial-estimate')
    record('onpc.usage-read.initial', 'real-child-scoped-query-succeeded')

    with interrupted_usage_reader():
        with allow_product_fault('broker', 'backend'):
            reply = call(parent, *operation)
        guest.require(reply == {'error': guest.BUS + '.Error.BackendFailure'},
                      'usage-read:outage-not-refused')
        guest.require(account_states(before) == before,
                      'usage-read:outage-account-writes')
        record('onpc.usage-read.refused', 'backend-unavailable; no-balance; accounts-unchanged')

    recovered = accepted(call(parent, *operation), category='usage-read:retry-query')
    guest.require(len(recovered) == 4 and recovered[2] == 120
                  and recovered[3] == max(recovered[:2]) + 120,
                  'usage-read:recovered-estimate')
    guest.require(account_states(before) == before, 'usage-read:recovery-account-writes')
    record('onpc.usage-read.recovered', 'identical-query-succeeded; accounts-unchanged; mask-removed')


def pam_probe(service, report):
    guest.require(service in SERVICES, 'expiry:pam-service')
    accounts = identities()
    uid = accounts['child']
    # PAM may set the next exec security context for the child's session.
    # Initialize the public D-Bus observer before that boundary and make no
    # subprocess calls while the session is open.
    observer = PamScopeObserver()
    pam = ctypes.CDLL('libpam.so.0')

    class Conversation(ctypes.Structure):
        _fields_ = [('conv', ctypes.c_void_p), ('appdata_ptr', ctypes.c_void_p)]

    pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                             ctypes.POINTER(Conversation), ctypes.POINTER(ctypes.c_void_p)]
    pam.pam_putenv.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    pam.pam_getenv.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    pam.pam_getenv.restype = ctypes.c_char_p
    for name in ('pam_acct_mgmt', 'pam_open_session', 'pam_close_session', 'pam_end'):
        getattr(pam, name).argtypes = [ctypes.c_void_p, ctypes.c_int]
    handle, conversation = ctypes.c_void_p(), Conversation()
    guest.require(pam.pam_start(service.encode(), pwd.getpwuid(uid).pw_name.encode(),
                               ctypes.byref(conversation), ctypes.byref(handle)) == 0,
                  'expiry:pam-start')

    def witness(stage, **values):
        print(json.dumps({'stage': stage, **values}), file=report, flush=True)

    opened = False
    try:
        if service == GDM_PASSWORD:
            # Match GDM's required Wayland type. This class still creates a
            # scope, but excludes desktop cap repair and starts no user manager.
            for setting in (b'XDG_SESSION_TYPE=wayland',
                            f'XDG_SESSION_CLASS={PAM_SCOPE_CLASS}'.encode('ascii')):
                guest.require(pam.pam_putenv(handle, setting) == 0, 'expiry:pam-environment')
        deadline = grant(uid, PAM_GRANT_SECONDS)
        account = pam.pam_acct_mgmt(handle, 0)
        witness('account', status=account, remaining_seconds=round(deadline - time.time(), 3))
        if service != GDM_PASSWORD:
            guest.require(account == PAM_PERM_DENIED, 'expiry:pam-account-not-refused')
            return
        guest.require(account == 0, 'expiry:pam-account-denied')
        session = pam.pam_open_session(handle, 0)
        if session != 0:
            witness('session-open-failed', status=session)
        guest.require(session == 0, 'expiry:pam-open-session')
        opened = True
        session_id = pam.pam_getenv(handle, b'XDG_SESSION_ID')
        guest.require(session_id is not None, 'expiry:pam-session-identity')
        scope, scope_path, runtime = observer.scope(session_id.decode())
        witness('scope-created', runtime_max=runtime, scope=scope)
        guest.require(runtime == 'infinity', 'expiry:finite-gdm-scope')
        wait_for_grant_expiry(deadline)
        guest.require(observer.active(scope_path),
                      'expiry:scope-ended-at-old-deadline')
        witness('past-deadline', scope_active=True)
    finally:
        if opened:
            guest.require(pam.pam_close_session(handle, 0) == 0, 'expiry:pam-close')
        pam.pam_end(handle, 0)


def verify_pam_scopes(record):
    """Share policy setup; each PAM stack still owns its native scope witness."""
    accounts = identities()
    display = guest.display_pam_services()[0]
    if display == GDM_PASSWORD:
        services = (GDM_PASSWORD, 'gdm-autologin', *UNPAIRED_SERVICES)
    else:
        # A Plasma login manager admits a child only through its own root
        # helper's launch request, which this synthetic caller cannot make.
        services = (display + '-autologin', *UNPAIRED_SERVICES)
    child, parent = accounts['child'], accounts['parent']
    before = account_state(accounts['other'])
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 0)))
    try:
        for service in services:
            observe_pam_scope(service, record)
            guest.require(account_state(accounts['other']) == before, 'expiry:other-account-changed')
    finally:
        accepted(call(parent, 'SetParentControl', '(ubu)', (child, False, 60)))


def observe_pam_scope(service, record):
    marker = guest.guard()
    unit = 'onpc-expiry-' + marker['run'] + '-' + service
    cursor = None
    if service in UNPAIRED_SERVICES:
        cursor = json.loads(guest.run(['journalctl', '-b', '--no-pager', '-n', '1', '-o', 'json'],
                                      timeout=10))['__CURSOR']
    with ExitStack() as resources:
        directory = resources.enter_context(tempfile.TemporaryDirectory(
            prefix='pam-scope-', dir=guest.PAYLOAD / 'private'))
        report = Path(directory) / 'observations.jsonl'
        caller = '/usr/bin/python3'
        caller_properties = []
        if service == GDM_PASSWORD and guest.package_path().suffix == '.rpm':
            from system_kiosk_confinement import caller_identity, pam_caller_executable

            # Start in GDM's domain before its PAM stack sets the next-exec
            # context. PID 1 starts the labeled worker just as it starts GDM.
            context, _ = caller_identity(service)
            caller = resources.enter_context(pam_caller_executable(guest.PAYLOAD, service))
            caller_properties = ['--property=SELinuxContext=' + context]
        # Keep the worker off the runner's PTY, which pam_selinux would try
        # to relabel. The report stays available after PAM moves the worker
        # out of this unit and into the logind session scope.
        guest.commands.run([
            'systemd-run', '--quiet', '--wait', '--collect',
            '--unit=' + unit, '--property=Type=exec',
            f'--property=RuntimeMaxSec={PAM_SCOPE_TIMEOUT + 15}',
            *caller_properties,
            '--setenv=ONPC_EXPECTED_RUN=' + marker['run'],
            '--setenv=PYTHONDONTWRITEBYTECODE=1',
            str(caller), '-B', str(guest.PAYLOAD / 'system_session_expiry.py'),
            '--pam', service, str(report)], timeout=PAM_SCOPE_TIMEOUT + 30, check=False,
            merge_stderr=False)
        status = guest.commands.last_returncode
        if status != 0:
            try:
                guest.commands.run(['journalctl', '--no-pager', '-b', '-u', unit, '-n', '30'],
                                   timeout=10, check=False, merge_stderr=False)
            except guest.CommandError:
                print('onpc-system: expiry PAM probe journal unavailable', flush=True)
        guest.require(report.is_file(), 'expiry:pam-witness-file')
        observations = [json.loads(line) for line in report.read_text(encoding='utf-8').splitlines()]
    record('onpc.expiry.pam.' + service, json.dumps([
        {key: value for key, value in observation.items() if key != 'scope'}
        for observation in observations], sort_keys=True))
    if service != GDM_PASSWORD:
        guest.require(status == 0 and len(observations) == 1 and observations[0]['stage'] == 'account'
                      and observations[0]['status'] == PAM_PERM_DENIED, 'expiry:pam-refusal-witness')
        if cursor is not None:
            # pam_syslog prefixes the module and phase to the product's record.
            deadline = time.monotonic() + 10
            while not any(line.endswith(NON_GDM_DENIAL + service) for line in guest.run(
                    ['journalctl', '--no-pager', '-b', '-o', 'cat', '--after-cursor=' + cursor],
                    timeout=10).splitlines()):
                guest.require(time.monotonic() < deadline, 'expiry:non-gdm-refusal-record')
                time.sleep(0.25)
        return
    guest.require(len(observations) >= 2 and observations[0]['stage'] == 'account'
                  and observations[0]['status'] == 0
                  and observations[1]['stage'] == 'scope-created', 'expiry:pam-witnesses')
    guest.require(status == 0 and observations[1]['runtime_max'] == 'infinity'
                  and observations[-1] == {'stage': 'past-deadline', 'scope_active': True},
                  'expiry:gdm-runtime-witness')


def installed_manager():
    guest.guard()
    previous_path = sys.path[:]
    sys.path[:0] = ['/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker']
    try:
        from oh_no_parent_control.extension_manager import ExtensionManager
    finally:
        sys.path[:] = previous_path
    return ExtensionManager()


def request_global_extension_disable(manager, account):
    """Submit the public setting change without racing its authorized recovery."""
    manager._run_as(account, 'gsettings', 'set', 'org.gnome.shell',
                    'disable-user-extensions', 'true')


def wait_for_extension_recovery(manager, account, category):
    deadline = time.monotonic() + 90
    while True:
        if (not manager._boolean(account, 'disable-user-extensions')
                and manager._runtime_state(account) == (True, True)):
            return
        guest.require(time.monotonic() < deadline, category)
        time.sleep(0.25)


def pam_password_account(uid, service):
    """The limited child, or for a lock screen's service also the exempt parent."""
    accounts = identities()
    return uid == accounts['child'] or (service in guest.LOCKER_PAM_SERVICES and uid == accounts['parent'])


def pam_password_status(uid, password, *, account_only=False, service=GDM_PASSWORD, renewed=None):
    """Bound each installed PAM transaction in its own recorded process.

    Credentials travel only through stdin, never command arguments, artifacts,
    or exception text. Native PAM modules must not be able to stall the entire
    runtime suite inside its long-lived Python observer. `renewed` instead
    changes a password whose renewal the service's account step requires.
    """
    from system_caller import FixturePassword
    guest.guard()
    guest.require(isinstance(password, FixturePassword) and isinstance(renewed, FixturePassword | None)
                  and pam_password_account(uid, service), 'expiry:pam-password-fixture')
    phase = 'renew' if renewed is not None else 'account' if account_only else 'authenticate'
    # Authentication can use two 35-second time reads and 120-second recovery,
    # and the account step waits as long for a change in progress. Retain a
    # finite outer bound with room for the remaining PAM stack.
    timeout = 210
    print('onpc-system: stage=pam-password-' + phase + ' outcome=started', flush=True)
    raw = guest.commands.run([
        '/usr/bin/python3', '-B', str(guest.PAYLOAD / 'system_session_expiry.py'),
        '--pam-password', phase],
        input=json.dumps({'uid': uid, 'service': service, 'passwords': [
            item._value.decode('ascii') for item in (password, renewed) if item is not None]}).encode(),
        timeout=timeout, merge_stderr=False)
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise guest.GuestError('expiry:pam-password-result') from None
    guest.require(type(result) is int and 0 <= result <= 31, 'expiry:pam-password-status')
    return result


def pam_password_in_process(uid, secrets, phase, service):
    """One login or lock-screen service's installed PAM step, with a real PAM secret.

    A lock screen authenticates as its own account, without root's privileges.
    No desktop is opened. PAM owns and frees the malloc-backed responses, as
    required by pam_conv; prompt text and credentials never enter evidence.
    Hidden prompts take the secrets in turn; the last one answers the rest,
    as for a renewal's current, new and retyped passwords.
    """
    guest.guard()
    locker = service in guest.LOCKER_PAM_SERVICES
    guest.require(pam_password_account(uid, service) and phase in ('authenticate', 'account', 'renew')
                  and (locker and phase == 'authenticate' or service in (GDM_PASSWORD, *PLASMA_SERVICES))
                  and len(secrets) == (2 if phase == 'renew' else 1)
                  and all(1 <= len(secret) <= 256 and b'\0' not in secret for secret in secrets),
                  'expiry:pam-password-fixture')
    answers = list(secrets)
    pam, libc = ctypes.CDLL('libpam.so.0'), ctypes.CDLL(None)
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.calloc.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]
    libc.strdup.restype = ctypes.c_void_p
    libc.free.argtypes = [ctypes.c_void_p]

    class Message(ctypes.Structure):
        _fields_ = [('style', ctypes.c_int), ('text', ctypes.c_char_p)]

    class Response(ctypes.Structure):
        _fields_ = [('text', ctypes.c_void_p), ('code', ctypes.c_int)]

    callback_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int,
        ctypes.POINTER(ctypes.POINTER(Message)), ctypes.POINTER(ctypes.POINTER(Response)),
        ctypes.c_void_p)
    username = pwd.getpwuid(uid).pw_name.encode()

    @callback_type
    def converse(count, messages, output, _data):
        if not 1 <= count <= 32:
            return 19  # PAM_CONV_ERR
        memory = libc.calloc(count, ctypes.sizeof(Response))
        if not memory:
            return 5  # PAM_BUF_ERR
        responses = ctypes.cast(memory, ctypes.POINTER(Response))
        try:
            for index in range(count):
                style = messages[index].contents.style
                if style in (1, 2):
                    secret = answers.pop(0) if style == 1 and len(answers) > 1 else answers[0]
                    responses[index].text = libc.strdup(secret if style == 1 else username)
                    if not responses[index].text:
                        raise MemoryError
                elif style not in (3, 4):
                    raise ValueError
            output[0] = responses
            return 0
        except Exception:
            for index in range(count):
                libc.free(responses[index].text)
            libc.free(memory)
            return 19

    class Conversation(ctypes.Structure):
        _fields_ = [('callback', callback_type), ('data', ctypes.c_void_p)]

    pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                             ctypes.POINTER(Conversation), ctypes.POINTER(ctypes.c_void_p)]
    for name in ('pam_authenticate', 'pam_acct_mgmt', 'pam_chauthtok', 'pam_end'):
        getattr(pam, name).argtypes = [ctypes.c_void_p, ctypes.c_int]
    handle, conversation = ctypes.c_void_p(), Conversation(converse, None)
    if locker:
        from system_caller import drop_identity
        drop_identity(uid)
    guest.require(pam.pam_start(service.encode(), username, ctypes.byref(conversation),
                               ctypes.byref(handle)) == 0, 'expiry:pam-password-start')
    try:
        if phase == 'authenticate':
            return pam.pam_authenticate(handle, 0)
        status = pam.pam_acct_mgmt(handle, 0)
        if phase == 'renew':
            guest.require(status == PAM_NEW_AUTHTOK_REQD, 'expiry:pam-renewal-not-required')
            status = pam.pam_chauthtok(handle, PAM_CHANGE_EXPIRED_AUTHTOK)
        return status
    finally:
        pam.pam_end(handle, 0)


def verify_zero_time_pam(record):
    from system_caller import FixturePassword
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    password = FixturePassword()
    password.install(child)
    accepted(call(parent, 'RevokeOneTimeGrant', '(u)', (child,)))
    denied = (pam_password_status(child, password),
              pam_password_status(child, password, account_only=True))
    record('onpc.expiry.pam-denied-status', json.dumps({
        'authentication': denied[0], 'account': denied[1]}, sort_keys=True))
    # Our authentication hook returns PAM_ACCT_EXPIRED (13). The stock
    # pam_malcontent account hook returns PAM_AUTH_ERR (7) for exhausted time;
    # preserve that authoritative denial rather than demanding another code.
    guest.require(denied == (13, 7), 'expiry:zero-time-pam-not-expired')
    grant(child, 600)
    try:
        allowed = (pam_password_status(child, password),
                   pam_password_status(child, password, account_only=True))
        guest.require(allowed == (0, 0), 'expiry:positive-time-pam-denied')
        record('onpc.expiry.pam-admission', json.dumps({
            'zero_time_authentication': denied[0], 'zero_time_account': denied[1],
            'positive_time_authentication': allowed[0], 'positive_time_account': allowed[1],
        }, sort_keys=True))
    finally:
        accepted(call(parent, 'RevokeOneTimeGrant', '(u)', (child,)))

    # Daily allowance admits a child without a kiosk grant. Observe automatic
    # recovery before testing admission so this setup does not race the broker's
    # transaction lock. System 301 isolates authentication-triggered recovery.
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 1440)))
    manager = installed_manager()
    account, _ = manager._account(child)
    previous = (manager._list(account, 'enabled-extensions'),
                manager._list(account, 'disabled-extensions'))
    before = account_states((child, accounts['other']))
    invocation = guest.run(['systemctl', 'show', guest.BROKER,
                           '--property=InvocationID', '--value'])
    try:
        request_global_extension_disable(manager, account)
        wait_for_extension_recovery(manager, account, 'expiry:daily-extension-not-recovered')
        status = pam_password_status(child, password)
        record('onpc.expiry.daily-pam-status', str(status))
        guest.require(status == 0, 'expiry:daily-time-pam-denied')
        guest.require(not manager._boolean(account, 'disable-user-extensions')
                      and manager._runtime_state(account) == (True, True)
                      and manager._list(account, 'enabled-extensions') == previous[0]
                      and manager._list(account, 'disabled-extensions') == previous[1],
                      'expiry:daily-pam-did-not-recover-extension')
        guest.require(account_states(before) == before
                      and guest.run(['systemctl', 'show', guest.BROKER,
                                     '--property=InvocationID', '--value']) == invocation,
                      'expiry:daily-recovery-changed-policy-or-restarted-broker')
        record('onpc.expiry.daily-pam-recovery',
               'authenticated; no-grant; automatic-recovery-before-pam; configured-and-active; policy-and-selections-preserved')
    finally:
        accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 0)))


def verify_request_extension(record, manager, account):
    """Authenticated real broker calls for child and kiosk, in the retained session.

    This observes the installed API and Polkit path; it is not UI click evidence.
    """
    from system_caller import FixturePassword, PersistentCaller, TextAgent
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    other_parent = pwd.getpwnam('onpc-parent-casey').pw_uid
    kiosk = json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid']
    password = FixturePassword()
    password.install(parent)
    before_other = account_state(accounts['other'])
    deadline = None
    # Create both callers and register their agents before the first timed
    # grant starts. Process/bus startup must not consume its extension window.
    with PersistentCaller(child) as child_caller, TextAgent(child_caller) as child_agent, \
            PersistentCaller(kiosk) as kiosk_caller, TextAgent(kiosk_caller) as kiosk_agent:
        for surface, caller, agent, seconds in (
                ('child', child_caller, child_agent, REQUEST_EXTENSION_SECONDS),
                ('kiosk', kiosk_caller, kiosk_agent, 600)):
            caller.send({
                'kind': 'call', 'method': 'RequestOwnAccess' if surface == 'child' else 'RequestAccess',
                'signature': '(uub)' if surface == 'child' else '(uuub)',
                'args': (parent, seconds, False) if surface == 'child'
                        else (child, parent, seconds, False),
            })
            agent.prompt(parent, other_parent)
            if surface == 'kiosk':
                # The monitor can restore the switch while the prompt is open.
                # system_extension_kiosk attributes the approval's own recovery.
                request_global_extension_disable(manager, account)
            agent.authenticate(password)
            result = accepted(caller.receive())
            guest.require(result[1] == 'approved', 'expiry:request-not-approved:' + surface)
            extension = account_property(child, LIMITS, 'ActiveExtension')
            guest.require(extension[0] > 0 and extension[1] >= seconds,
                          'expiry:request-grant-missing:' + surface)
            if deadline is None:
                guest.require(extension[1] == seconds, 'expiry:unexpected-initial-approved-duration')
                deadline = sum(extension)
            else:
                guest.require(time.time() < deadline and sum(extension) > deadline,
                              'expiry:extension-not-before-original-deadline')
            record('onpc.expiry.request.' + surface, 'polkit-authenticated; approved; grant-readback')
    guest.require(account_state(accounts['other']) == before_other, 'expiry:request-other-account-changed')
    return deadline


def verify_runtime_rollback(record):
    """Inject bounded response/readback/activation failures over real dconf.

    Only the selected installed manager instance is instrumented. A test-owned
    runtime mask holds the broker's competing monitor stopped across these
    one-shot faults, allowing actual rollback operations and readback to run.
    """
    from system_product_failures import allow_product_fault

    accounts = identities()
    manager = installed_manager()
    account, _ = manager._account(accounts['child'])
    live = manager._shell_owner(account) is not None

    class FaultManager(type(manager)):
        def __init__(self, fault):
            super().__init__()
            self.fault, self.armed, self.fired = fault, False, False

        def _set_boolean(self, account, key, value):
            if key == 'disable-user-extensions' and value is False and not self.fired:
                self.armed = True
            super()._set_boolean(account, key, value)
            if self.fault == 'write-response' and self.armed and not self.fired:
                self.fired = True
                raise RuntimeError('injected extension write response failure')

        def _boolean(self, account, key):
            value = super()._boolean(account, key)
            if self.fault == 'readback' and self.armed and not self.fired and value is False:
                self.fired = True
                return True
            return value

        def _set_live(self, *args, **kwargs):
            super()._set_live(*args, **kwargs)
            self.fail_activation()

        def _set_offline(self, *args):
            super()._set_offline(*args)
            self.fail_activation()

        def fail_activation(self):
            if self.fault == 'activation' and not self.fired:
                self.fired = True
                raise RuntimeError('injected extension activation failure')

    before = account_states((accounts['child'], accounts['other']))
    # The deliberate broker outage interrupts the live extension's D-Bus
    # queries while each injected rollback is exercised.
    with allow_product_fault('child', 'dependency'), guest.isolated_broker_for_faults():
        if live:
            manager._set_version_check(account, False, live=True)
            guest.require(not manager._boolean(account, 'disable-extension-version-validation'),
                          'expiry:version-validation-reset-unverified')
            active_after_reset = manager._runtime_state(account) == (True, True)
            manager.set_enabled(accounts['child'], True, recover_global_switch=True)
            guest.require(manager._boolean(account, 'disable-extension-version-validation')
                          and manager._runtime_state(account) == (True, True),
                          'expiry:version-validation-reload-unverified')
            record('onpc.expiry.version-validation-reload',
                   'already-active; reload-verified' if active_after_reset else
                   'inactive-after-reset; reload-verified')
        for fault in ('write-response', 'readback', 'activation'):
            manager._set_boolean(account, 'disable-user-extensions', True)
            if live:
                deadline = time.monotonic() + 10
                while manager._runtime_state(account)[1]:
                    guest.require(time.monotonic() < deadline, 'expiry:rollback-disable-not-observed')
                    time.sleep(0.1)
            previous = (manager._list(account, 'enabled-extensions'),
                        manager._list(account, 'disabled-extensions'))
            runtime = manager._runtime_state(account) if live else None
            faulty = FaultManager(fault)
            failed = False
            try:
                faulty.set_enabled(accounts['child'], True, recover_global_switch=True)
            except RuntimeError:
                failed = True
            guest.require(failed and faulty.fired, 'expiry:injected-failure-not-exercised')
            guest.require(manager._boolean(account, 'disable-user-extensions') is True
                          and manager._list(account, 'enabled-extensions') == previous[0]
                          and manager._list(account, 'disabled-extensions') == previous[1]
                          and (not live or manager._runtime_state(account) == runtime),
                          'expiry:injected-failure-rollback-unverified')
            manager.set_enabled(accounts['child'], True, recover_global_switch=True)
            mode = 'live' if live else 'offline'
            record('onpc.expiry.rollback.' + mode + '.' + fault,
                   'injected; real-settings-and-runtime-rollback-verified')
    guest.require(account_states(before) == before,
                  'expiry:rollback-changed-account-policy-or-grant')


def verify_unavailable_enforcement(record):
    """A real startup activation failure must prevent a new grant.

    Temporarily withhold the verified extension metadata in the leased guest.
    Keep its exact inode in a new private fixture and restore it before broker
    recovery. No other file, process, or desktop is discovered for cleanup.
    """
    from system_product_failures import allow_product_fault

    accounts = identities()
    manager = installed_manager()
    child, parent = accounts['child'], accounts['parent']
    account, _ = manager._account(child)
    manager._verify_installation()
    metadata = manager.installation / 'metadata.json'
    # Both enforcement and graphical preparation run this probe in one attempt.
    # Retain each private directory for outer VM cleanup without reusing it.
    fixture = Path(tempfile.mkdtemp(prefix='onpc-test-extension-failure-', dir='/var/lib'))
    saved = fixture / 'metadata.json'
    original = metadata.stat()
    digest = guest.sha(metadata)
    accepted(call(parent, 'RevokeOneTimeGrant', '(u)', (child,)))
    before = account_state(child)
    metadata.rename(saved)
    try:
        # From the deliberate service stop through the settled failed activation.
        with allow_product_fault('broker', 'startup'):
            guest.run(['systemctl', 'stop', guest.BROKER])
            manager._set_boolean(account, 'disable-user-extensions', True)
            # The missing payload also produces a backend fault during activation.
            with allow_product_fault('broker', 'backend'):
                reply = call(child, 'RequestOwnAccess', '(uub)', (parent, 60, False))
            guest.require('error' in reply and 'result' not in reply,
                          'expiry:approval-without-enforcement')
            guest.require(account_state(child) == before,
                          'expiry:grant-written-without-enforcement')
            owner = guest.run(['busctl', '--system', 'call', 'org.freedesktop.DBus',
                              '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                              'NameHasOwner', 's', guest.BUS])
            guest.require(owner == 'b false', 'expiry:failed-startup-owned-bus')
            guest.require(manager._boolean(account, 'disable-user-extensions'),
                          'expiry:failed-startup-changed-global-switch')
            record('onpc.expiry.unavailable-enforcement',
                   'startup-refused; request-failed; grant-unchanged; bus-name-unowned')
    finally:
        current = saved.lstat()
        guest.require(not metadata.exists() and not metadata.is_symlink()
                      and (current.st_dev, current.st_ino) == (original.st_dev, original.st_ino)
                      and guest.sha(saved) == digest, 'expiry:activation-failure-restore-identity')
        saved.rename(metadata)
        guest.activate_broker()
        guest.require(not manager._boolean(account, 'disable-user-extensions'),
                      'expiry:activation-failure-recovery')


def verify_offline_recovery(record):
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    manager = installed_manager()
    account, _ = manager._account(child)
    guest.require(manager._shell_owner(account) is None, 'expiry:expected-offline-shell')
    accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, 0)))
    enabled = manager._list(account, 'enabled-extensions')
    disabled = manager._list(account, 'disabled-extensions')
    before_other = account_state(accounts['other'])
    try:
        # Individually selected canaries need not ship extension code. These
        # assert exact preservation of the settings lists during recovery.
        product = 'oh-no-parent-control@tech.puffyslippers.com'
        selected = ['onpc-preserve-enabled@example.invalid',
                    *(value for value in enabled if value != product), product]
        excluded = [*disabled, 'onpc-preserve-disabled@example.invalid']
        manager._set_list(account, 'enabled-extensions', selected)
        manager._set_list(account, 'disabled-extensions', excluded)
        manager._set_boolean(account, 'disable-user-extensions', True)
        guest.activate_broker()
        guest.require(not manager._boolean(account, 'disable-user-extensions')
                      and manager._list(account, 'enabled-extensions') == selected
                      and manager._list(account, 'disabled-extensions') == excluded,
                      'expiry:offline-recovery-readback')
        guest.require(account_state(accounts['other']) == before_other,
                      'expiry:offline-recovery-other-account')
        record('onpc.expiry.offline-recovery', 'broker-active; switch-restored; selections-preserved')
        verify_runtime_rollback(record)
        verify_unavailable_enforcement(record)
    finally:
        manager._set_boolean(account, 'disable-user-extensions', False)
        manager._set_list(account, 'enabled-extensions', enabled)
        manager._set_list(account, 'disabled-extensions', disabled)
        accepted(call(parent, 'SetParentControl', '(ubu)', (child, False, 60)))


if __name__ == '__main__':
    try:
        guest.guard()
        if len(sys.argv) == 3 and sys.argv[1] == '--pam-password':
            payload = json.loads(sys.stdin.buffer.read(1024))
            guest.require(isinstance(payload, dict) and set(payload) == {'uid', 'service', 'passwords'}
                          and type(payload['uid']) is int and isinstance(payload['passwords'], list)
                          and all(isinstance(item, str) for item in payload['passwords']),
                          'expiry:pam-password-input')
            print(json.dumps(pam_password_in_process(
                payload['uid'], [item.encode('ascii') for item in payload['passwords']],
                sys.argv[2], payload['service'])), flush=True)
        else:
            guest.require(len(sys.argv) == 4 and sys.argv[1] == '--pam', 'expiry:arguments')
            report = Path(sys.argv[3])
            guest.require(report.parent.parent == guest.PAYLOAD / 'private' and
                          report.parent.name.startswith('pam-scope-') and
                          report.name == 'observations.jsonl', 'expiry:pam-witness-path')
            with report.open('x', encoding='utf-8') as stream:
                pam_probe(sys.argv[2], stream)
    except Exception as error:
        category = str(error) if isinstance(error, guest.GuestError) else type(error).__name__
        print('onpc-system: stage=expiry-probe outcome=failed category=' + category,
              file=sys.stderr, flush=True)
        raise SystemExit(1) from None
