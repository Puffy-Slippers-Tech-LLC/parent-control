#!/usr/bin/python3
"""Guarded guest caller: drop credentials before opening a fresh system bus.

The controller sends one JSON batch over stdin. Replies stay in the controller's
private diagnostics until its normal redaction pass. No product module is loaded.
"""

import json
import fcntl
import os
from pathlib import Path
import pwd
import re
import select
import signal
import secrets
import subprocess
import sys
import time
import termios

import system_guest as guest


def pinned_process_subject(pid, pin):
    guest.require(not select.select([pin], [], [], 0)[0], 'agent:subject-exited')
    fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    start_time = fields[19]
    guest.require(start_time.isdecimal() and int(start_time) > 0
                  and not select.select([pin], [], [], 0)[0], 'agent:subject-identity')
    return f'{pid},{start_time}'


class FixturePassword:
    """An in-memory fixture secret with safe diagnostic representation."""

    def __init__(self):
        self._value = secrets.token_urlsafe(32).encode()

    def __repr__(self):
        return '<fixture password redacted>'

    def install(self, uid):
        guest.guard()
        # A separate command controller has no diagnostic directory. Neither
        # stdin nor password-setting output is exported to artifacts.
        from owned_commands import Commands
        Commands().run(['/usr/sbin/chpasswd'],
                       input=pwd.getpwuid(uid).pw_name.encode() + b':' + self._value + b'\n',
                       timeout=30, merge_stderr=False)


class TextAgent:
    """Real pkttyagent on a private PTY; never export terminal contents."""

    def __init__(self, caller, *, record_diagnostic=None):
        guest.guard()
        guest.require(isinstance(caller.name, str) and caller.name.startswith(':'), 'agent:subject')
        subject = caller.agent_subject()
        self.record_diagnostic = record_diagnostic
        self.child = None
        self.pidfd = None
        self.master = None
        self.pending = b''
        slave = notify_read = notify_write = None
        try:
            self.master, slave = os.openpty()
            notify_read, notify_write = os.pipe()
            self.child = subprocess.Popen(
                ['/usr/bin/python3', '-B', str(guest.PAYLOAD / 'system_caller.py'),
                 '--agent', subject, str(notify_write), str(caller.uid)],
                stdin=slave, stdout=slave, stderr=slave, pass_fds=(notify_write,))
            self.pidfd = os.pidfd_open(self.child.pid)
            os.close(slave)
            slave = None
            os.close(notify_write)
            notify_write = None
            ready, _, _ = select.select([notify_read], [], [], 20)
            notified = bool(ready) and os.read(notify_read, 1) == b''
            status = self.child.poll()
            if not notified or status is not None:
                category = self._startup_category()
                print('onpc-system: stage=authentication-agent outcome=failed '
                      f'exit={status} category={category}', flush=True)
                exit_status = 'running' if status is None else str(status)
                raise guest.GuestError(f'agent:registration:{category}:exit-{exit_status}')
            print('onpc-system: stage=authentication-agent outcome=registered', flush=True)
        except BaseException:
            self.close()
            raise
        finally:
            for fd in (slave, notify_read, notify_write):
                if fd is not None:
                    os.close(fd)

    def _startup_category(self):
        # Startup bytes can contain account names or bus identities. Reduce
        # them to fixed categories in memory; never export the terminal.
        terminal = b''
        while len(terminal) < 65536:
            ready, _, _ = select.select([self.master], [], [], 0)
            if not ready:
                break
            try:
                chunk = os.read(self.master, min(4096, 65536 - len(terminal)))
            except OSError:
                break
            if not chunk:
                break
            terminal += chunk
        for marker, category in (
            (b'agent-wrapper:guard', 'wrapper-guard'),
            (b'agent-wrapper:session', 'wrapper-session'),
            (b'agent-wrapper:terminal', 'wrapper-terminal'),
            (b'agent-wrapper:identity', 'wrapper-identity'),
            (b'agent-wrapper:executable-missing', 'executable-missing'),
            (b'agent-wrapper:exec', 'wrapper-exec'),
            (b'Authorization not available', 'authority-unavailable'),
            (b'Error creating textual authentication agent', 'terminal-agent'),
            (b'Only unix-process and unix-session subjects', 'unsupported-subject'),
            (b'Error registering authentication agent', 'polkit-registration'),
            (b'Error closing notify-fd', 'notification-fd'),
        ):
            if marker in terminal:
                return category
        return 'startup-unknown'

    def _until(self, marker, timeout=30, *, alternatives=()):
        deadline = time.monotonic() + timeout
        markers = (marker, *alternatives)
        while not any(value in self.pending for value in markers):
            remaining = deadline - time.monotonic()
            guest.require(remaining > 0, 'agent:terminal-timeout')
            ready, _, _ = select.select([self.master], [], [], remaining)
            guest.require(bool(ready), 'agent:terminal-timeout')
            try:
                chunk = os.read(self.master, 4096)
            except OSError:
                raise guest.GuestError('agent:terminal-disconnected') from None
            guest.require(bool(chunk), 'agent:terminal-disconnected')
            self.pending += chunk
            guest.require(len(self.pending) <= 65536, 'agent:terminal-size')
        found = min((value for value in markers if value in self.pending),
                    key=self.pending.index)
        end = self.pending.index(found) + len(found)
        result, self.pending = self.pending[:end], self.pending[end:]
        return result

    def prompt(self, selected_uid, other_uid):
        """Return the prompt text for in-memory checks; never export it."""
        terminal = self._until(b'Password:')
        selected = pwd.getpwuid(selected_uid).pw_name.encode()
        other = pwd.getpwuid(other_uid).pw_name.encode()
        guest.require(b'Authenticating as:' in terminal and selected in terminal and
                      other not in terminal, 'agent:selected-identity')
        self._password_ready()
        return terminal

    def prompt_for_action(self, action, uid):
        """Bind one request to the exact action and select the named fixture identity."""
        account = pwd.getpwuid(uid)
        identity = (f'{account.pw_gecos} ({account.pw_name})'
                    if account.pw_gecos not in ('', account.pw_name) else account.pw_name).encode()
        terminal = self._until(b'Password:', alternatives=(b'Choose identity to authenticate as (',))
        header = b'==== AUTHENTICATING FOR ' + action.encode('ascii') + b' ===='
        guest.require(terminal.count(b'==== AUTHENTICATING FOR ') == 1 and header in terminal,
                      'agent:unexpected-action')
        if terminal.endswith(b'Choose identity to authenticate as ('):
            limit = re.fullmatch(rb'1-([1-9][0-9]?)\):', self._until(b'):'))
            terminal = terminal.replace(b'\r\n', b'\n')
            choices = re.findall(rb'^ ([1-9][0-9]?)\.  (.+)$', terminal, re.MULTILINE)
            guest.require(limit is not None and [int(index) for index, _ in choices]
                          == list(range(1, int(limit[1]) + 1)), 'agent:identity-menu')
            matches = [index for index, label in choices if label == identity]
            guest.require(len(matches) == 1, 'agent:selected-identity')
            choice = matches[0] + b'\n'
            guest.require(os.write(self.master, choice) == len(choice), 'agent:identity-write')
            self._until(b'Password:')
        else:
            guest.require(b'Authenticating as: ' + identity + b'\r\n' in terminal,
                          'agent:selected-identity')
        self._password_ready()

    def _password_ready(self):
        # pkttyagent prints the prompt before disabling echo. Wait for its
        # terminal transition so input cannot race its TCSAFLUSH operation.
        deadline = time.monotonic() + 5
        while termios.tcgetattr(self.master)[3] & termios.ECHO:
            guest.require(time.monotonic() < deadline, 'agent:echo-enabled')
            time.sleep(0.01)
        print('onpc-system: stage=authentication-prompt outcome=selected-identity', flush=True)

    def authenticate(self, password, *, succeeds=True):
        guest.require(isinstance(password, FixturePassword), 'agent:password-type')
        guest.require(not termios.tcgetattr(self.master)[3] & termios.ECHO, 'agent:echo-enabled')
        payload = password._value + b'\n'
        guest.require(os.write(self.master, payload) == len(payload), 'agent:password-write')
        expected = b'AUTHENTICATION COMPLETE' if succeeds else b'AUTHENTICATION FAILED'
        opposite = b'AUTHENTICATION FAILED' if succeeds else b'AUTHENTICATION COMPLETE'
        terminal = self._until(expected, alternatives=(opposite, b'AUTHENTICATION CANCELED'))
        outcome = ('accepted' if terminal.endswith(b'AUTHENTICATION COMPLETE') else
                   'denied' if terminal.endswith(b'AUTHENTICATION FAILED') else 'cancelled')
        print('onpc-system: stage=authentication outcome=' +
              outcome, flush=True)
        category = None
        if outcome == 'denied':
            # Helper stderr shares the private PTY. PAM and authority failures
            # are not all journalled, so retain only an allowlisted stage;
            # arbitrary terminal text may contain identities or credentials.
            category = 'unclassified'
            for marker, value in (
                (b'polkit-agent-helper-1: pam_start failed:', 'pam-start'),
                (b'polkit-agent-helper-1: pam_set_item failed:', 'pam-set-item'),
                (b'polkit-agent-helper-1: pam_authenticate failed:', 'pam-authenticate'),
                (b'polkit-agent-helper-1: pam_acct_mgmt failed:', 'pam-account'),
                (b'polkit-agent-helper-1: pam_get_item failed:', 'pam-identity'),
                (b'polkit-agent-helper-1: Tried to auth user', 'pam-identity-mismatch'),
                (b'Error getting authority:', 'authority-unavailable'),
                (b'Error constructing identity:', 'authority-identity'),
                (b'polkit-agent-helper-1: error response to PolicyKit daemon:',
                 'authority-response'),
            ):
                if marker in terminal:
                    category = value
                    break
            if category == 'authority-response':
                category = self._authority_response_category(terminal)
            print('onpc-system: stage=authentication-helper outcome=denied '
                  f'category={category}', flush=True)
        if self.record_diagnostic is not None:
            # Persist only reduced values before the outcome assertion can fail.
            # The fixture associates these with its test and attempt in JUnit;
            # terminal bytes and the fixture password never cross this boundary.
            self.record_diagnostic(expected='accepted' if succeeds else 'denied',
                                   outcome=outcome, helper_category=category)
        guest.require(terminal.endswith(expected), 'agent:unexpected-' + outcome)

    @staticmethod
    def _authority_response_category(terminal):
        # Polkit 127's response errors distinguish session lookup and identity
        # rejection. Match only the helper's error line; never retain its cookie,
        # account, bus name, or arbitrary GError message in public evidence.
        prefix = b'polkit-agent-helper-1: error response to PolicyKit daemon:'
        for line in terminal.splitlines():
            _, marker, response = line.partition(prefix)
            if not marker:
                continue
            # The consumed Password: prompt can leave whitespace or terminal
            # control bytes before stderr on this same line.
            response = response.strip()
            for message, category in (
                (b'No session for cookie', 'authority-response-no-session'),
                (b'The authenticated identity is wrong', 'authority-response-wrong-identity'),
                (b'Only uid 0 may invoke this method. This incident has been logged.',
                 'authority-response-caller-not-root'),
            ):
                if response == (b'GDBus.Error:org.freedesktop.PolicyKit1.Error.Failed: ' +
                                message):
                    return category
            for name, category in (
                (b'AccessDenied', 'authority-response-bus-denied'),
                (b'NoReply', 'authority-response-no-reply'),
                (b'ServiceUnknown', 'authority-response-service-unknown'),
                (b'NameHasNoOwner', 'authority-response-no-owner'),
            ):
                if response.startswith(b'GDBus.Error:org.freedesktop.DBus.Error.' + name + b': '):
                    return category
        return 'authority-response'

    def close(self):
        try:
            if self.pidfd is not None:
                try:
                    signal.pidfd_send_signal(self.pidfd, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    self.child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        signal.pidfd_send_signal(self.pidfd, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    self.child.wait(timeout=5)
        finally:
            if self.pidfd is not None:
                os.close(self.pidfd)
                self.pidfd = None
            if self.master is not None:
                os.close(self.master)
                self.master = None
            self.pending = b''
        if self.child is not None and self.child.returncode is None:
            # Without a pin, closing the terminal is the only cleanup action.
            # Never signal a numeric PID or inferred authentication helper.
            self.child.wait(timeout=5)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class PersistentCaller:
    """Keep a guarded real caller alive; signal only its recorded pidfd."""

    def __init__(self, uid, *, allow_root=False):
        self._spawn(['/usr/bin/python3', '-B', str(guest.PAYLOAD / 'system_caller.py')])
        try:
            self.send({'uid': uid, 'stream': True, 'allow_root': allow_root})
            self._ready(uid, self.receive())
        except BaseException:
            self.close()
            raise

    def _spawn(self, command):
        guest.guard()
        self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL)
        try:
            self.pidfd = os.pidfd_open(self.child.pid)
        except BaseException:
            # No identity pin exists: close the input, never fall back to a PID.
            self.child.stdin.close()
            self.child.stdout.close()
            self.child.wait(timeout=5)
            raise
        self.pending = b''
        self.subject_pid = self.child.pid

    def _ready(self, uid, ready):
        guest.require(ready.get('uid') == uid and
                      isinstance(ready.get('name'), str) and ready['name'].startswith(':'),
                      'caller:stream-identity')
        self.name = ready['name']
        self.uid = ready['uid']

    def send(self, operation):
        self.child.stdin.write(json.dumps(operation).encode() + b'\n')
        self.child.stdin.flush()

    def agent_subject(self):
        # Read only the directly spawned, pinned caller. Polkit registers
        # agents for process/session subjects and resolves broker bus-name
        # challenges to that same process. Include start time against PID reuse.
        guest.require(self.pidfd is not None and self.child.poll() is None,
                      'caller:agent-subject-exited')
        return pinned_process_subject(self.subject_pid, self.pidfd)

    def receive(self, timeout=100):
        deadline = time.monotonic() + timeout
        while b'\n' not in self.pending:
            remaining = deadline - time.monotonic()
            guest.require(remaining > 0, 'caller:stream-timeout')
            readable, _, _ = select.select([self.child.stdout], [], [], remaining)
            guest.require(bool(readable), 'caller:stream-timeout')
            chunk = os.read(self.child.stdout.fileno(), 65536)
            guest.require(bool(chunk), 'caller:stream-disconnected')
            self.pending += chunk
            guest.require(len(self.pending) <= 1048576, 'caller:stream-reply-size')
        line, self.pending = self.pending.split(b'\n', 1)
        return json.loads(line)

    def call(self, method, signature='()', args=()):
        self.send({'kind': 'call', 'method': method, 'signature': signature, 'args': args})
        return self.receive()

    def close(self):
        if self.pidfd is None:
            return
        try:
            try:
                self.child.stdin.close()
            except BrokenPipeError:
                pass
            try:
                self.child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    signal.pidfd_send_signal(self.pidfd, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.child.wait(timeout=5)
        finally:
            self.child.stdout.close()
            os.close(self.pidfd)
            self.pidfd = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# Runs as the target account, which cannot read the root-only payload. It uses
# only the system bus and the same one-line JSON stream protocol.
SESSION_WORKER = '''
import json, os, sys
import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib
BUS = 'com.puffyslippers.OhNoParentControl1'
connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
print(json.dumps({'uid': os.getuid(), 'name': connection.get_unique_name(), 'pid': os.getpid()}),
      flush=True)
for line in sys.stdin:
    operation = json.loads(line)
    try:
        if operation.get('kind') != 'call':
            raise ValueError('operation')
        reply = connection.call_sync(
            BUS, '/com/puffyslippers/OhNoParentControl1', BUS, operation['method'],
            GLib.Variant(operation['signature'], tuple(operation['args'])),
            None, Gio.DBusCallFlags.NONE, 90000, None)
        print(json.dumps({'result': reply.unpack()}), flush=True)
    except GLib.Error as error:
        print(json.dumps({'error': Gio.DBusError.get_remote_error(error) or 'transport-error'}),
              flush=True)
'''


class SessionCaller(PersistentCaller):
    """Keep a broker caller inside its own local logind session.

    systemd opens a real PAM ``login`` session for the account, outside this
    command's root SSH session. Without a seat, logind reports that local
    session active and unlocked, as saved-time mutations require. Pausing daily
    allowance also requires a GDM desktop session. ``gdm`` opens one through
    GDM's own PAM service; no desktop runs in it.
    """

    def __init__(self, uid, *, gdm=False):
        self.unit = 'onpc-session-caller-' + secrets.token_hex(8)
        session = (['--property=PAMName=gdm-autologin', '--setenv=XDG_SESSION_TYPE=wayland',
                    '--setenv=XDG_SESSION_CLASS=user'] if gdm else ['--property=PAMName=login'])
        self._spawn(['/usr/bin/systemd-run', '--quiet', '--wait', '--collect', '--pipe',
                     '--unit=' + self.unit, '--uid=' + str(uid), *session,
                     '/usr/bin/python3', '-I', '-B', '-c', SESSION_WORKER])
        try:
            ready = self.receive(timeout=60)
            self._ready(uid, ready)
            guest.require(type(ready.get('pid')) is int and guest.run([
                'systemctl', 'show', '--property=MainPID', '--value', self.unit]) == str(ready['pid']),
                'caller:session-process')
            self.subject_pid = ready['pid']
            self._require_session()
        except BaseException:
            self.close()
            raise

    def _require_session(self):
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

        def call(path, interface, method, value, reply):
            return bus.call_sync('org.freedesktop.login1', path, interface, method, value,
                                 GLib.VariantType.new(reply), Gio.DBusCallFlags.NONE,
                                 10000, None).unpack()[0]

        path = call('/org/freedesktop/login1', 'org.freedesktop.login1.Manager',
                    'GetSessionByPID', GLib.Variant('(u)', (self.subject_pid,)), '(o)')
        session = call(path, 'org.freedesktop.DBus.Properties', 'GetAll',
                       GLib.Variant('(s)', ('org.freedesktop.login1.Session',)), '(a{sv})')
        guest.require(session['User'][0] == self.uid and session['Remote'] is False and
                      session['Active'] is True and session['LockedHint'] is False and
                      session['State'] in ('online', 'active'), 'caller:session-binding')

    def close(self):
        try:
            super().close()
        finally:
            # The pinned systemd-run normally waits for this exact transient
            # unit. Stop that owned name too if the client had to be killed.
            guest.commands.run(['systemctl', 'stop', self.unit], check=False, timeout=60)


def drop_identity(uid, *, allow_root=False):
    # Only an explicitly opted-in broker caller may retain UID 0. Authentication
    # agents and ordinary callers continue to require a non-root identity.
    guest.require(type(uid) is int and (uid > 0 or (uid == 0 and allow_root is True)),
                  'caller:uid')
    account = pwd.getpwuid(uid)
    os.initgroups(account.pw_name, account.pw_gid)
    os.setresgid(account.pw_gid, account.pw_gid, account.pw_gid)
    os.setresuid(uid, uid, uid)
    guest.require(os.getresuid() == (uid, uid, uid) and
                  os.getresgid() == (account.pw_gid,) * 3, 'caller:credentials')
    os.environ.clear()
    os.environ.update(PATH='/usr/bin:/bin', LANG='C.UTF-8', HOME=account.pw_dir)
    os.chdir('/')


def execute(connection, operation, Gio, GLib):
    if operation['kind'] == 'timer-self-usage':
        guest.require(os.getuid() >= 1000, 'caller:timer-self-usage-identity')
        timer = 'org.freedesktop.MalcontentTimer1'
        deadline = time.monotonic() + 12
        # Malcontent refuses a read with Busy while a usage write holds the
        # store, such as GNOME's own when the session changes state. Retry
        # within the same deadline, as the product's readers do.
        for delay in (0.1, 0.25, 0.5, 1.0, 2.0, None):
            try:
                result = connection.call_sync(
                    timer, '/org/freedesktop/MalcontentTimer1', timer + '.Parent', 'QueryUsage',
                    GLib.Variant('(uss)', (os.getuid(), 'login-session', '')),
                    GLib.VariantType.new('(a(tt))'), Gio.DBusCallFlags.NONE,
                    max(1, int((deadline - time.monotonic()) * 1000)), None)
                return {'result': result.unpack()[0]}
            except GLib.Error as error:
                name = Gio.DBusError.get_remote_error(error)
                if (name != timer + '.Parent.Error.Busy' or delay is None
                        or time.monotonic() + delay >= deadline):
                    return {'error': name or 'transport-error'}
            time.sleep(delay)
    if operation['kind'] in ('private-read', 'private-write'):
        # Exact product paths only; never return private record contents.
        target = operation['target']
        guest.require(type(target) is int and target >= 1000, 'caller:target')
        writable = operation['kind'] == 'private-write'
        result_key = 'writable' if writable else 'readable'
        try:
            # Request write access without truncating, creating, or changing a
            # record even if the installed permissions unexpectedly allow it.
            path = Path('/var/lib/oh-no-parent-control/preferences') / f'{target}.json'
            descriptor = os.open(path, os.O_WRONLY if writable else os.O_RDONLY)
            os.close(descriptor)
            return {result_key: True}
        except PermissionError:
            return {result_key: False}
    guest.require(operation['kind'] in ('call', 'account-type-write'), 'caller:operation')
    destination = interface = guest.BUS
    path = '/com/puffyslippers/OhNoParentControl1'
    if operation['kind'] == 'account-type-write':
        target = operation['target']
        guest.require(type(target) is int and target >= 1000, 'caller:target')
        destination = 'org.freedesktop.Accounts'
        path = f'/org/freedesktop/Accounts/User{target}'
        interface = 'org.freedesktop.Accounts.User'
        method, parameters = 'SetAccountType', GLib.Variant('(i)', (1,))
    else:
        method = operation['method']
        parameters = GLib.Variant(operation['signature'], operation['args'])
    try:
        timeout = operation.get('timeout_ms', 90000)
        guest.require(type(timeout) is int and 1 <= timeout <= 1800000,
                      'caller:operation-timeout')
        result = connection.call_sync(
            destination, path, interface, method, parameters,
            None, Gio.DBusCallFlags.NONE, timeout, None)
        return {'result': result.unpack()}
    except GLib.Error as error:
        # Preserve the public error name, never arbitrary exception text.
        return {'error': Gio.DBusError.get_remote_error(error) or 'transport-error'}


def run_agent(subject, notify_fd, uid):
    stage = 'guard'
    try:
        guest.guard()
        stage = 'session'
        os.setsid()
        stage = 'terminal'
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        # Polkit binds the authentication cookie to the subject's user. A root
        # agent registered for an unprivileged caller can prompt successfully,
        # but its helper response carries the wrong UID and is rejected.
        # Match a normal user agent, dropping real/effective/saved credentials
        # before pkttyagent opens its bus or invokes the maintained PAM helper.
        stage = 'identity'
        drop_identity(int(uid))
        os.environ.update(LANG='C', LC_ALL='C')
        stage = 'exec'
        os.execv('/usr/bin/pkttyagent', ['pkttyagent', '--process', subject,
                                      '--notify-fd', notify_fd])
    except Exception as error:
        if stage == 'exec' and isinstance(error, FileNotFoundError):
            stage = 'executable-missing'
        print('agent-wrapper:' + stage, file=sys.stderr, flush=True)
        raise SystemExit(1) from None


def main():
    if len(sys.argv) == 5 and sys.argv[1] == '--agent':
        run_agent(sys.argv[2], sys.argv[3], sys.argv[4])
        return
    guest.guard()
    import gi
    gi.require_version('Gio', '2.0')
    from gi.repository import Gio, GLib

    request = json.loads(sys.stdin.readline())
    drop_identity(request['uid'], allow_root=request.get('allow_root') is True)
    connection = Gio.DBusConnection.new_for_address_sync(
        'unix:path=/run/dbus/system_bus_socket',
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
        Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    try:
        name = connection.get_unique_name()
        actual = connection.call_sync(
            'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
            'GetConnectionUnixUser', GLib.Variant('(s)', (name,)),
            GLib.VariantType.new('(u)'), Gio.DBusCallFlags.NONE, 10000, None).unpack()[0]
        guest.require(actual == request['uid'], 'caller:bus-credentials')
        if request.get('stream') is True:
            print(json.dumps({'uid': actual, 'name': name}), flush=True)
            for line in sys.stdin:
                print(json.dumps(execute(connection, json.loads(line), Gio, GLib)), flush=True)
        else:
            replies = [execute(connection, operation, Gio, GLib) for operation in request['operations']]
            print(json.dumps({'uid': actual, 'replies': replies}))
    finally:
        connection.close_sync(None)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('onpc-system: stage=caller outcome=failed category=caller-failed', file=sys.stderr)
        raise SystemExit(1) from None
