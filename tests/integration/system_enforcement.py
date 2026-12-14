"""Application enforcement witnesses used only inside the guarded installed guest."""

import errno
from contextlib import contextmanager, nullcontext
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time

import system_guest as guest
from system_caller import PersistentCaller, drop_identity
from system_assertions import call as broker_call, accepted

TARGET = Path('/opt/onpc-test-fixtures-command/native-fixture')
DESKTOP_ID = 'com.puffyslippers.ONPCTest.Command.desktop'
DESKTOP = Path('/usr/share/applications') / DESKTOP_ID
SPACE_TARGET = Path('/opt/onpc-test-fixtures-whitespace/native fixture')
SPACE_DESKTOP_ID = 'com.puffyslippers.ONPCTest.Whitespace.desktop'
SPACE_DESKTOP = Path('/usr/share/applications') / SPACE_DESKTOP_ID
PATTERN_TARGET = Path('/opt/onpc-test-fixtures-pattern/Versioned-1.AppImage')
PATTERN_DESKTOP_ID = 'com.puffyslippers.ONPCTest.Pattern.desktop'
PATTERN_DESKTOP = Path('/usr/share/applications') / PATTERN_DESKTOP_ID
RETENTION_TARGET = Path('/opt/onpc-test-fixtures-retention/native-fixture')
RETENTION_DESKTOP_ID = 'com.puffyslippers.ONPCTest.Retention.desktop'
RETENTION_DESKTOP = Path('/usr/share/applications') / RETENTION_DESKTOP_ID
TRUSTED_VARIANTS = ('trusted-hard', 'trusted-soft')
RULES = Path('/etc/fapolicyd/rules.d/89-oh-no-parent-control.rules')
COMPILED_RULES = Path('/etc/fapolicyd/compiled.rules')
FAPOLICYD = Path('/usr/sbin/fapolicyd')
IDENTITY = b'ONPC_TEST_LAUNCH_IDENTITY_VERIFIED\n'
READY = b'ONPC_TEST_APPLICATION_READY\n'
DENIED = b'ONPC_TEST_EXEC_DENIED\n'
FUTURE_TRUST = Path('/etc/fapolicyd/trust.d/onpc-system-future.trust')
CATALOG_PREFIX = 'com.puffyslippers.ONPCTest.Catalog.'
CATALOG_COMMAND = 'onpc-test-catalog-relative'
CATALOG_PARENT_COMMAND = 'onpc-test-catalog-parent-only'
CATALOG_SYSTEM_COMMAND = 'onpc-test-catalog-system'
CATALOG_FALLBACK_COMMAND = 'onpc-test-catalog-fallback'
CATALOG_LOCAL_BIN = Path('/usr/local/bin')
CATALOG_SYSTEM_BIN = Path('/usr/bin')


def catalog_entries():
    # A shared ID has distinct targets at every scope. The hidden child entry
    # must mask the system entry, while changing child must restore visibility.
    try:
        from baseline_assets import CATALOG_ENTRIES
    except ImportError:
        from tests.fixtures.baseline_assets import CATALOG_ENTRIES
    return CATALOG_ENTRIES


def fixture_metadata(path):
    return path.lstat()


def verify_fixture_files(declaration, identities, *, root=Path('/')):
    """Read-only prepared-input check; tests never repair reusable assets."""
    source = guest.PAYLOAD / 'fixtures/mechanical/onpc-test-application'
    guest.require(source.is_file() and not source.is_symlink(), 'enforcement:fixture-missing')
    for filename, (content, mode, role) in declaration.items():
        path = Path(filename)
        guest.require(path.is_relative_to(root), 'enforcement:baseline-fixture-root')
        account = identities[role] if role != 'system' else None
        uid, gid = (account.pw_uid, account.pw_gid) if account else (0, 0)
        info = fixture_metadata(path)
        guest.require(path.resolve() == path and stat.S_ISREG(info.st_mode)
                      and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == mode
                      and (info.st_uid, info.st_gid) == (uid, gid),
                      'enforcement:baseline-fixture-metadata; run tools/prepare-vm')
        for parent in path.parents:
            if not parent.is_relative_to(root):
                break
            data = fixture_metadata(parent)
            guest.require(data.st_uid in (0, uid) and not data.st_mode & 0o022,
                          'enforcement:baseline-fixture-parent')
        if isinstance(content, bytes):
            guest.require(path.read_bytes() == content, 'enforcement:baseline-launcher')
        else:
            guest.require(content in ('mechanical', *TRUSTED_VARIANTS),
                          'enforcement:fixture-source')
            source = guest.PAYLOAD / 'fixtures/mechanical' / (
                'onpc-test-application' if content == 'mechanical' else 'identity-' + content)
            guest.require(source.is_file() and not source.is_symlink(), 'enforcement:fixture-missing')
            guest.require(guest.sha(path) == guest.sha(source),
                          'enforcement:baseline-fixture-digest; run tools/prepare-vm')


def provision_catalog(accounts):
    """Verify the catalogue fixture captured by prepare-vm."""
    try:
        from baseline_assets import catalogue_files
    except ImportError:
        from tests.fixtures.baseline_assets import catalogue_files
    guest.guard()
    guest.enable_diagnostics()
    identities = {role: pwd.getpwuid(uid) for role, uid in accounts.items()}
    guest.require(set(identities) == {'child', 'other', 'parent'} and
                  len(set(accounts.values())) == 3 and
                  all(entry.pw_uid == accounts[role] and entry.pw_uid > 0
                      for role, entry in identities.items()), 'catalog:fixture-identities')
    verify_fixture_files(catalogue_files(identities, root=TARGET.parent / 'catalog',
                        system_dir=DESKTOP.parent, local_bin=CATALOG_LOCAL_BIN,
                        system_bin=CATALOG_SYSTEM_BIN), identities)
    guest.require(not (CATALOG_LOCAL_BIN / CATALOG_FALLBACK_COMMAND).exists(),
                  'catalog:fixture-collision')
    print('onpc-system: stage=native-catalog-fixture outcome=ready', flush=True)


def observe_catalog(accounts, record, *, caller):
    """Read through the installed broker as parent, switching selected child."""
    guest.guard()
    guest.require(caller.uid == accounts['parent'], 'catalog:caller-identity')
    root = TARGET.parent / 'catalog'
    for stage, role in (('child', 'child'), ('other', 'other'), ('child-again', 'child')):
        rows = accepted(caller.call('ListApplications', '(u)', (accounts[role],)),
                        category='enforcement:broker-call-failed')[0]
        expected = {'Shared': role if role == 'child' else 'system',
                    'ChildOnly' if role == 'child' else 'OtherOnly': role,
                    'Relative': 'system', 'DesktopPath': 'system',
                    'SystemPreferred': 'system', 'SystemFallback': 'system'}
        if role == 'other':
            expected['Masked'] = 'system'
        selected = [row for row in rows if row[0].startswith(CATALOG_PREFIX)]
        guest.require(len(selected) == len(expected) and
                      {row[0] for row in selected} == {
                          f'{CATALOG_PREFIX}{name}.desktop' for name in expected},
                      'catalog:scope-membership')
        for name, source in expected.items():
            row = next(row for row in selected if row[0] == f'{CATALOG_PREFIX}{name}.desktop')
            target = root / f'{source}-{name}'
            if name == 'Relative':
                home = Path(pwd.getpwuid(accounts[role]).pw_dir)
                target = home / ('.local/bin' if role == 'child' else 'bin') / CATALOG_COMMAND
            elif name == 'DesktopPath':
                target = root / 'desktop path' / CATALOG_COMMAND
            elif name == 'SystemPreferred':
                target = CATALOG_LOCAL_BIN / CATALOG_SYSTEM_COMMAND
            elif name == 'SystemFallback':
                target = CATALOG_SYSTEM_BIN / CATALOG_FALLBACK_COMMAND
            guest.require(row[1] == f'ONPC {source} {name}' and
                          row[4] == [str(target)], 'catalog:selected-target')
        system = [row for row in rows if row[0] == DESKTOP_ID]
        guest.require(len(system) == 1 and system[0][4] == [str(TARGET)], 'catalog:system-target')
        record(f'onpc.catalog.{stage}', 'passed')
        print(f'onpc-system: stage=catalog-{stage} outcome=passed', flush=True)


def call(uid, method, signature='()', args=()):
    reply = broker_call(uid, method, signature, args, category='enforcement:caller-reply')
    return accepted(reply, category='enforcement:broker-call-failed')


FIREFOX = '/snap/bin/firefox'
GECKODRIVER = '/snap/bin/firefox.geckodriver'
# Ubuntu's env can collapse EPERM and unrelated exec errors into one message.
# Report the kernel result directly from the child user's transient service.
EXEC_BROWSER = f"""
import errno, os, sys
try:
    os.execv(sys.argv[1], sys.argv[1:])
except OSError as error:
    if error.errno != errno.EPERM:
        raise
    sys.stdout.buffer.write({DENIED!r})
    sys.exit(77)
"""


@contextmanager
def signed_out_services(account):
    """Keep a signed-out account's services running for the whole block.

    logind otherwise stops them ten seconds after the last command's login ends,
    closing any app still open there.
    """
    from system_graphical_expiry import wait_for
    from system_wellbeing_qualification import manager
    unit = f'user@{account.pw_uid}.service'

    def settled(state):
        wait_for(lambda: manager(unit)['ActiveState'] == state, 'firefox:services-not-' + state, timeout=120)

    guest.require(manager(unit)['ActiveState'] == 'inactive', 'firefox:services-already-active')
    guest.run(['loginctl', 'enable-linger', account.pw_name])
    try:
        settled('active')
        yield
    finally:
        guest.run(['loginctl', 'disable-linger', account.pw_name])
        settled('inactive')


def user_service(account, *options):
    """Run a command as the account, with its open desktop's environment if it has one."""
    return ['systemd-run', '--user', '--machine=' + account.pw_name + '@.host',
            '--quiet', '--collect', '--setenv=LC_ALL=C', *options]


def firefox_launch(account, route, *, allowed):
    """Run a fresh command in the account's user manager without opening a window."""
    commands = {
        'firefox': [FIREFOX],
        'snap-run': ['/usr/bin/snap', 'run', 'firefox'],
        'browser': ['/usr/bin/python3', '-IB', '-c', EXEC_BROWSER,
                    '/snap/firefox/current/usr/lib/firefox/firefox'],
        'driver': [GECKODRIVER],
    }
    output = guest.commands.run([*user_service(account, '--wait', '--pipe'),
                                 *commands[route], '--version'], timeout=90, check=False)
    status = guest.commands.last_returncode
    version = b'geckodriver ' if route == 'driver' else b'Mozilla Firefox '
    if allowed:
        guest.require(status == 0 and version in output, f'firefox:{route}:expected-version:{status}')
    elif route == 'browser':
        guest.require(status == 77 and output == DENIED, f'firefox:browser:expected-eperm:{status}')
    else:
        # A missing command, failed transport or broken app is never a denial.
        guest.require(status in (1, 126) and b'operation not permitted' in output.lower()
                      and version not in output, f'firefox:{route}:expected-denial:{status}')


def open_firefox(account, route, *, allowed):
    """Open the browser from its app menu entry or a web link, as a desktop does."""
    target = {'menu': ('launch', '/var/lib/snapd/desktop/applications/firefox_firefox.desktop'),
              'link': ('open', 'https://localhost/')}[route]
    # gio returns before the browser does. The reader holds the service open
    # until the launched command exits, so a refusal reports its own error.
    command = ['/usr/bin/sh', '-c', '"$@" 2>&1 | cat', 'open-firefox', '/usr/bin/gio', *target]
    if allowed:
        guest.run([*user_service(account), *command], timeout=90)
        return wait_for_firefox(account)
    output = guest.commands.run([
        *user_service(account, '--wait', '--pipe', '--property=RuntimeMaxSec=60'), *command],
        timeout=90, check=False)
    guest.require(b'operation not permitted' in output.lower(), f'firefox:{route}:expected-denial')
    guest.require(not firefox_processes(account), f'firefox:{route}:browser-running')


def firefox_processes(account):
    """Map this account's kernel-labelled Firefox processes to their kind."""
    found = {}
    for entry in Path('/proc').glob('[0-9]*'):
        try:
            if (entry / 'attr/apparmor/current').read_text().strip() != 'snap.firefox.firefox (enforce)':
                continue
            uid = re.search(r'^Uid:\s+(\d+)', (entry / 'status').read_text(), re.M)[1]
            if uid != str(account.pw_uid):
                continue
            started = (entry / 'stat').read_text().rpartition(')')[2].split()[19]
            browser = os.readlink(entry / 'exe').endswith('/usr/lib/firefox/firefox')
            content = b'-contentproc' in (entry / 'cmdline').read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError):
            continue
        found[entry.name, started] = 'content' if content else 'main' if browser else 'helper'
    return found


def wait_for_firefox(account):
    """Return the main process once it runs page processes, after its display opened."""
    from system_graphical_expiry import wait_for

    def opened():
        current = firefox_processes(account)
        return 'content' in current.values() and {
            identity for identity, kind in current.items() if kind == 'main'}

    return wait_for(opened, 'firefox:not-opened', timeout=120)


def sign_out(account, *, plasma):
    """Sign out through the desktop's own command and wait for its services to end."""
    from system_graphical_expiry import password_session, wait_for
    from system_wellbeing_qualification import manager
    action = (['child-plasma-logout'] if plasma else
              ['maintenance-logout', str(account.pw_uid), password_session(account.pw_uid)[0]])
    guest.run(['/usr/bin/python3', '-I', str(guest.PAYLOAD / 'session-control'), *action], timeout=240)
    wait_for(lambda: manager(f'user@{account.pw_uid}.service')['ActiveState'] == 'inactive',
             'firefox:child-services-remain', timeout=120)


def recover_firefox_at_entry(child, service):
    """Remove only this child's rules with the periodic reconciler stopped."""
    from gi.repository import Gio
    with guest.isolated_broker_for_faults():
        previous_path = sys.path[:]
        sys.path[:0] = ['/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker']
        try:
            from oh_no_parent_control.service import production_dependencies
        finally:
            sys.path[:] = previous_path
        dependencies = production_dependencies(Gio.bus_get_sync(Gio.BusType.SYSTEM, None))
        broker = dependencies.broker_factory(
            dependencies.config_loader, dependencies.authorizer, dependencies.accounts,
            dependencies.preferences, dependencies.extensions, dependencies.timer_usage,
            dependencies.application_catalog, dependencies.running_apps,
            grant_store=dependencies.grant_store, sessions=dependencies.sessions,
            plasma_policy=dependencies.plasma_policy)
        with dependencies.accounts.bind_grant_mutations(child.pw_uid, child.pw_name):
            dependencies.accounts.sync_snap_policy(child.pw_uid, (), (), 0, required=True)
        firefox_launch(child, 'firefox', allowed=True)
        guest.require(broker.enter_desktop(0, child.pw_uid, service), 'firefox:entry-after-loss')
        firefox_launch(child, 'firefox', allowed=False)
        firefox_launch(child, 'driver', allowed=True)


def native_paths(variant):
    # Requests select maintained fixtures, never caller-supplied executable paths.
    paths = {
        'command': (TARGET, DESKTOP, DESKTOP_ID),
        'whitespace': (SPACE_TARGET, SPACE_DESKTOP, SPACE_DESKTOP_ID),
        'pattern': (PATTERN_TARGET, PATTERN_DESKTOP, PATTERN_DESKTOP_ID),
        'retention': (RETENTION_TARGET, RETENTION_DESKTOP, RETENTION_DESKTOP_ID),
        'pattern-future': (PATTERN_TARGET.with_name('Versioned-2.AppImage'),
                           PATTERN_DESKTOP, PATTERN_DESKTOP_ID),
        'pattern-unrelated': (PATTERN_TARGET.with_name('Unrelated.AppImage'),
                              PATTERN_DESKTOP, PATTERN_DESKTOP_ID),
    }
    try:
        from baseline_assets import TRUSTED_NATIVE
    except ImportError:
        from tests.fixtures.baseline_assets import TRUSTED_NATIVE
    paths.update({name: (Path(target), Path('/usr/share/applications') /
                        ('com.puffyslippers.ONPCTest.' + suffix + '.desktop'),
                        'com.puffyslippers.ONPCTest.' + suffix + '.desktop')
                  for name, (target, suffix) in TRUSTED_NATIVE.items()})
    guest.require(isinstance(variant, str) and variant in paths,
                  'enforcement:fixture-variant')
    return paths[variant]


def provision_native(variant='command', *, trusted_variants=None):
    """Verify fixed native witnesses installed by the fixture preparation owner."""
    guest.guard()
    target, desktop, _ = native_paths(variant)
    guest.require(variant in ('command', 'whitespace', 'pattern', 'retention', *TRUSTED_VARIANTS),
                  'enforcement:fixture-variant')
    guest.enable_diagnostics()
    name = 'ONPC Trusted Native Fixture' if variant in TRUSTED_VARIANTS else 'ONPC Native Fixture'
    declaration = {
        str(target): (variant if variant in TRUSTED_VARIANTS else 'mechanical', 0o755, 'system'),
        str(desktop): ((f'[Desktop Entry]\nType=Application\nName={name}\n'
                       f'Exec="{target}"\nTerminal=false\n').encode(), 0o644, 'system'),
    }
    if variant == 'pattern':
        unrelated, _, _ = native_paths('pattern-unrelated')
        declaration[str(unrelated)] = ('mechanical', 0o755, 'system')
    verify_fixture_files(declaration, {})
    if variant in TRUSTED_VARIANTS:
        from system_trusted_fixtures import verify_trust
        verify_trust(variant=variant,
                     **({'variants': trusted_variants} if trusted_variants is not None else {}))
    accounts = {role: pwd.getpwnam(name).pw_uid for role, name in (
        ('child', 'onpc-child-riley'), ('other', 'onpc-child-jordan'),
        ('parent', 'onpc-parent-jamie'))}
    guest.require(len(set(accounts.values())) == 3, 'enforcement:fixture-identities')
    print('onpc-system: stage=native-enforcement-fixture outcome=ready', flush=True)
    return accounts


def provision_future():
    """Create the next version only after the scenario witnesses active rules."""
    guest.guard()
    target, _, _ = native_paths('pattern-future')
    guest.require(PATTERN_TARGET.parent.is_dir() and not PATTERN_TARGET.parent.is_symlink() and
                  PATTERN_TARGET.is_file() and not PATTERN_TARGET.is_symlink() and
                  not target.exists() and not target.is_symlink(),
                  'enforcement:future-fixture-collision')
    # Exclusive creation preserves unexpected files, including dangling symlinks.
    with target.open('xb') as output, PATTERN_TARGET.open('rb') as source:
        shutil.copyfileobj(source, output)
    target.chmod(0o755)
    guest.require(guest.sha(target) == guest.sha(PATTERN_TARGET),
                  'enforcement:fixture-copy-digest')


class TrustRefreshDiagnostic:
    """Private, bounded resource counters; never retain names or signal a PID."""

    def __init__(self):
        self.started_ns = time.perf_counter_ns()
        self.process = None
        self.start_ticks = None
        try:
            fields = dict(line.split('=', 1) for line in guest.run(
                ['systemctl', 'show', 'fapolicyd.service', '--property=MainPID'],
                timeout=10).splitlines() if '=' in line)
            pid = fields.get('MainPID', '')
            if re.fullmatch(r'[1-9][0-9]{0,9}', pid):
                self.process = Path('/proc') / pid
                self.start_ticks = self.process_stat(self.process)['start_ticks']
        except Exception:
            # Instrumentation must not mask the original fixture outcome.
            self.process = None
        self.initial = self.snapshot()

    @staticmethod
    def read(path):
        with path.open('r', encoding='ascii') as stream:
            return stream.read(4096)

    @classmethod
    def process_stat(cls, path):
        # Discard comm, which can contain spaces or personal text. Linux stat
        # fields 14/15, 22 and 42 are CPU ticks, birth identity and I/O delay.
        fields = cls.read(path / 'stat').rsplit(')', 1)[1].split()
        return {name: int(fields[index]) for name, index in (
            ('user_ticks', 11), ('system_ticks', 12), ('start_ticks', 19),
            ('io_delay_ticks', 39))}

    @classmethod
    def counters(cls, path, allowed):
        result = {}
        for line in cls.read(path).splitlines():
            key, separator, value = line.partition(':')
            if separator and key in allowed:
                result[key] = int(value.split()[0])
        return result

    @classmethod
    def database_snapshot(cls, process):
        # Observe only the two fixed LMDB mappings. Never retain addresses,
        # unrelated mapped filenames, or database contents. A replaced inode
        # or a file larger than the daemon's mapping supports the stale
        # snapshot/map-growth hypothesis; matching mappings do not prove
        # the transaction lock is healthy.
        with (process / 'maps').open('r', encoding='ascii', errors='replace') as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            return {'maps_truncated': True}
        result = {}
        for name in ('data.mdb', 'lock.mdb'):
            path = Path('/var/lib/fapolicyd') / name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                result[name] = {'regular': False}
                continue
            mappings = []
            for line in raw.splitlines():
                fields = line.split(None, 5)
                if len(fields) != 6 or fields[5] not in (str(path), str(path) + ' (deleted)'):
                    continue
                start, end = (int(value, 16) for value in fields[0].split('-'))
                major, minor = (int(value, 16) for value in fields[3].split(':'))
                mappings.append({
                    'bytes': end - start, 'offset': int(fields[2], 16),
                    'writable': 'w' in fields[1], 'shared': fields[1].endswith('s'),
                    'deleted': fields[5].endswith(' (deleted)'),
                    'same_file': (major, minor, int(fields[4])) == (
                        os.major(info.st_dev), os.minor(info.st_dev), info.st_ino)})
                if len(mappings) == 4:
                    break
            result[name] = {'file_bytes': info.st_size, 'mappings': mappings}
        return result

    def snapshot(self):
        result = {'elapsed_ns': time.perf_counter_ns() - self.started_ns,
                  'daemon_identity_unavailable': self.process is None}
        try:
            result['clock_ticks_per_second'] = os.sysconf('SC_CLK_TCK')
            result['cpu'] = [int(value) for value in
                             self.read(Path('/proc/stat')).splitlines()[0].split()[1:]]
            result['memory_kib'] = self.counters(Path('/proc/meminfo'),
                                                {'MemAvailable', 'SwapFree', 'Dirty', 'Writeback'})
            result['test'] = self.process_stat(Path('/proc/self'))
            if self.process is not None:
                current = self.process_stat(self.process)
                if current['start_ticks'] != self.start_ticks:
                    result['daemon_identity_changed'] = True
                    return result
                result['daemon'] = current
                result['daemon_io'] = self.counters(self.process / 'io',
                    {'rchar', 'wchar', 'syscr', 'syscw', 'read_bytes', 'write_bytes'})
                result['daemon_memory_kib'] = self.counters(self.process / 'status',
                    {'VmPeak', 'VmSize', 'VmRSS', 'VmData', 'VmSwap'})
                try:
                    result['database'] = self.database_snapshot(self.process)
                except Exception:
                    result['database_unavailable'] = True
                threads = []
                # Inspect only this daemon, at most 16 threads. Numeric kernel
                # counters and wait channels contain no command/file names.
                for thread in (self.process / 'task').iterdir():
                    if not thread.name.isdecimal():
                        continue
                    if len(threads) == 16:
                        result['threads_truncated'] = True
                        break
                    counters = self.process_stat(thread)
                    wait = self.read(thread / 'wchan').strip()
                    counters['wait'] = wait if re.fullmatch(r'[A-Za-z0-9_]{1,128}', wait) else 'unknown'
                    counters['tid'] = int(thread.name)
                    threads.append(counters)
                result['threads'] = threads
                result['daemon_identity_changed'] = (
                    self.process_stat(self.process)['start_ticks'] != self.start_ticks)
        except Exception:
            result['counters_unavailable'] = True
        return result


class TrustRefreshCompletion:
    """Keep the unlocked CLI reader out of the daemon's database rebuild."""

    def __init__(self):
        self.identity = self.service_identity()
        raw = guest.run(['journalctl', '--no-pager', '--unit=fapolicyd.service',
                         '--lines=1', '--output=json', '--output-fields=__CURSOR'], timeout=10)
        rows = [json.loads(line) for line in raw.splitlines()]
        guest.require(len(rows) == 1 and isinstance(rows[0], dict),
                      'enforcement:trust-journal-cursor')
        self.cursor = rows[0].get('__CURSOR', '')
        guest.require(isinstance(self.cursor, str) and
                      re.fullmatch(r'[A-Za-z0-9;=:_-]{1,1024}', self.cursor) is not None,
                      'enforcement:trust-journal-cursor')

    @staticmethod
    def service_identity(timeout=10, diagnostic=None):
        def retain(raw):
            # Keep the last observation even when this very identity check
            # discovers the daemon exited, before the next journal poll.
            try:
                metrics = {'initial': diagnostic.initial, 'observed': diagnostic.snapshot()}
                return raw + ('\ntrust_refresh=' + json.dumps(metrics, sort_keys=True) + '\n').encode()
            except Exception:
                return raw + b'\ntrust_refresh={"counters_unavailable":true}\n'

        raw = guest.run(['systemctl', 'show', 'fapolicyd.service',
                         '--property=MainPID,InvocationID,ActiveState'], timeout=timeout,
                        **({'diagnostic_stdout': retain} if diagnostic is not None else {}))
        fields = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
        guest.require(fields.get('ActiveState') == 'active' and
                      re.fullmatch(r'[1-9][0-9]{0,9}', fields.get('MainPID', '')) is not None and
                      re.fullmatch(r'[0-9a-f]{32}', fields.get('InvocationID', '')) is not None and
                      fields['InvocationID'] != '0' * 32, 'enforcement:trust-daemon-identity')
        return fields['MainPID'], fields['InvocationID']

    def wait(self, deadline, diagnostic):
        # fapolicyd 1.3.6's --dump-db uses MDB_NOLOCK. A reader racing the
        # asynchronous --update can abort inside LMDB. "Updated" follows the
        # rebuild/sync in both supported fapolicyd versions; it is only a
        # sequencing barrier, never a substitute for the exact database row.
        def budget():
            remaining = deadline - time.monotonic()
            guest.require(remaining > 0, 'enforcement:future-not-trusted')
            return min(10, remaining)

        def retain(raw):
            # Polling needs no application/account text or additional storage.
            metrics = json.dumps({'initial': diagnostic.initial,
                                  'observed': diagnostic.snapshot()}, sort_keys=True)
            return (f'completion_bytes={len(raw)}\ntrust_refresh={metrics}\n').encode()

        while True:
            guest.require(self.service_identity(budget(), diagnostic) == self.identity,
                          'enforcement:trust-daemon-replaced')
            raw = guest.run(['journalctl', '--no-pager', '--unit=fapolicyd.service',
                             '--after-cursor=' + self.cursor, '--lines=1', '--output=json',
                             '--output-fields=MESSAGE,_PID,_SYSTEMD_INVOCATION_ID',
                             '_PID=' + self.identity[0],
                             '_SYSTEMD_INVOCATION_ID=' + self.identity[1], 'MESSAGE=Updated'],
                            timeout=budget(), diagnostic_stdout=retain)
            rows = [json.loads(line) for line in raw.splitlines()]
            complete = any(isinstance(row, dict) and row.get('MESSAGE') == 'Updated' and
                           row.get('_PID') == self.identity[0] and
                           row.get('_SYSTEMD_INVOCATION_ID') == self.identity[1] and
                           row.get('__CURSOR') != self.cursor and
                           isinstance(row.get('__CURSOR'), str) for row in rows)
            guest.require(self.service_identity(budget(), diagnostic) == self.identity,
                          'enforcement:trust-daemon-replaced')
            if complete:
                return
            time.sleep(min(0.25, budget()))


def collect_trust_refresh_failure(identity):
    """Failure-only kernel evidence; no service changes or raw audit text."""
    previous_returncode = guest.commands.last_returncode

    def retain(raw):
        # These observations are valid only with the terminal read outcome
        # below. Empty output from a failed journal command proves no absence.
        result = {'daemon_access_denials': [], 'daemon_oom': False}
        try:
            for line in raw.decode('utf-8', errors='replace').splitlines()[:100]:
                message = json.loads(line).get('MESSAGE', '')
                if not isinstance(message, str):
                    continue
                if re.search(r'\bKilled process ' + re.escape(identity[0]) + r' \(fapolicyd\)', message):
                    result['daemon_oom'] = True
                if ('comm="fapolicyd"' not in message or
                        re.search(r'\bpid=' + re.escape(identity[0]) + r'\b', message) is None or
                        not ('apparmor="DENIED"' in message or
                             re.search(r'\bavc:\s+denied\b', message))):
                    continue
                row = {}
                operation = re.search(r'\boperation="([a-z_]+)"', message)
                if operation and operation[1] in ('file_lock', 'open', 'mmap', 'signal', 'capable'):
                    row['operation'] = operation[1]
                row['database_data'] = '/var/lib/fapolicyd/data.mdb' in message
                row['database_lock'] = '/var/lib/fapolicyd/lock.mdb' in message
                result['daemon_access_denials'].append(row)
        except Exception:
            result['parse_unavailable'] = True
        return (json.dumps(result, sort_keys=True) + '\n').encode()

    try:
        guest.commands.run(['journalctl', '--no-pager', '--quiet', '--dmesg', '--boot',
                            '--since=-3 minutes', '--lines=100', '--output=json',
                            '--output-fields=MESSAGE'],
                           timeout=3, check=False, merge_stderr=False,
                           diagnostic_stdout=retain)
        # Do not use --grep here: its no-match exit status is also 1, making
        # an unavailable journal indistinguishable from no matching events.
        outcome = 'read' if guest.commands.last_returncode == 0 else 'failed'
        print('onpc-system: stage=trust-refresh-kernel outcome=' + outcome, flush=True)
    except Exception:
        # Evidence collection must preserve the original failure and reply.
        print('onpc-system: stage=trust-refresh-kernel outcome=unavailable', flush=True)
    finally:
        guest.commands.last_returncode = previous_returncode


def trust_database_metadata():
    """Read numeric LMDB metadata without writing data or the lock file.

    Called in a bounded child only after confirming the original daemon exited.
    MDB_NOLOCK is unsafe during a rebuild; this is not a readiness reader or a
    replacement for the existing completion barrier and exact trust-row check.
    The structures/functions are the public LMDB C API (lmdb.h).
    """
    import ctypes as c

    class Info(c.Structure):
        _fields_ = [('address', c.c_void_p), ('map_bytes', c.c_size_t),
                    ('last_page', c.c_size_t), ('last_txnid', c.c_size_t),
                    ('max_readers', c.c_uint), ('readers', c.c_uint)]

    class Statistics(c.Structure):
        _fields_ = [('page_bytes', c.c_uint), ('depth', c.c_uint),
                    ('branch_pages', c.c_size_t), ('leaf_pages', c.c_size_t),
                    ('overflow_pages', c.c_size_t), ('entries', c.c_size_t)]

    try:
        lib = c.CDLL('liblmdb.so.0')
    except OSError:
        lib = c.CDLL('liblmdb.so.0.0.0')
    pointer, uint = c.c_void_p, c.c_uint
    signatures = {
        'mdb_version': ([c.POINTER(c.c_int)] * 3, c.c_void_p),
        'mdb_env_create': ([c.POINTER(pointer)], c.c_int),
        'mdb_env_set_maxdbs': ([pointer, uint], c.c_int),
        'mdb_env_open': ([pointer, c.c_char_p, uint, uint], c.c_int),
        'mdb_env_info': ([pointer, c.POINTER(Info)], c.c_int),
        'mdb_env_stat': ([pointer, c.POINTER(Statistics)], c.c_int),
        'mdb_txn_begin': ([pointer, pointer, uint, c.POINTER(pointer)], c.c_int),
        'mdb_dbi_open': ([pointer, c.c_char_p, uint, c.POINTER(uint)], c.c_int),
        'mdb_stat': ([pointer, uint, c.POINTER(Statistics)], c.c_int),
        'mdb_txn_abort': ([pointer], None),
        'mdb_env_close': ([pointer], None),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(lib, name)
        function.argtypes, function.restype = arguments, result

    env, txn, dbi = pointer(), pointer(), uint()
    result = {'outcome': 'unavailable'}
    version = [c.c_int() for _ in range(3)]
    lib.mdb_version(*(c.byref(part) for part in version))
    result['library_version'] = [part.value for part in version]
    readonly, nolock = 0x20000, 0x400000

    def check(stage, code):
        if code:
            # Numeric public error codes only; never library/error text.
            result.update(outcome='failed', stage=stage, code=int(code))
            raise ValueError('trust metadata unavailable')

    try:
        check('create', lib.mdb_env_create(c.byref(env)))
        check('maxdbs', lib.mdb_env_set_maxdbs(env, 2))
        check('open', lib.mdb_env_open(env, b'/var/lib/fapolicyd', readonly | nolock, 0))
        info, stats = Info(), Statistics()
        check('info', lib.mdb_env_info(env, c.byref(info)))
        check('stat', lib.mdb_env_stat(env, c.byref(stats)))
        result.update(map_bytes=info.map_bytes, last_page=info.last_page,
                      last_txnid=info.last_txnid, page_bytes=stats.page_bytes,
                      used_bytes=(info.last_page + 1) * stats.page_bytes)
        check('read-transaction', lib.mdb_txn_begin(env, None, readonly, c.byref(txn)))
        check('trust-db', lib.mdb_dbi_open(txn, b'trust.db', 0, c.byref(dbi)))
        check('trust-stat', lib.mdb_stat(txn, dbi, c.byref(stats)))
        result.update(outcome='read', trust_entries=stats.entries, trust_depth=stats.depth)
    except ValueError:
        pass
    finally:
        if txn:
            lib.mdb_txn_abort(txn)
        if env:
            lib.mdb_env_close(env)
    return result


def collect_trust_database_failure(identity):
    """Do not open the database while a live/replacement daemon can write it."""
    previous_returncode = guest.commands.last_returncode
    try:
        raw = guest.run(['systemctl', 'show', 'fapolicyd.service',
                         '--property=MainPID,InvocationID,ActiveState'], timeout=3)
        fields = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
        if (fields.get('MainPID') != '0' or fields.get('ActiveState') != 'failed' or
                fields.get('InvocationID') != identity[1]):
            print('onpc-system: stage=trust-database-metadata outcome=not-exited', flush=True)
            return
        # The child rechecks the exited invocation before using MDB_NOLOCK.
        # No data rows, memory addresses, exceptions or arbitrary paths escape.
        guest.commands.run(['/usr/bin/python3', '-B', str(guest.PAYLOAD / 'system_enforcement.py'),
                            'trust-database-metadata', identity[1]],
                           timeout=3, check=False, merge_stderr=False)
        outcome = 'collected' if guest.commands.last_returncode == 0 else 'failed'
        print('onpc-system: stage=trust-database-metadata outcome=' + outcome, flush=True)
    except Exception:
        print('onpc-system: stage=trust-database-metadata outcome=unavailable', flush=True)
    finally:
        guest.commands.last_returncode = previous_returncode


def trust_future():
    """Model a newly trusted app version without reconciling product rules.

    This is an explicit engineering mutation after the existing wildcard deny
    has been witnessed, not a prerequisite workaround for an unusable fixture.
    The fixed future file and trust entry belong to the outer VM attempt.
    """
    guest.guard()
    target, _, _ = native_paths('pattern-future')
    guest.require(target.is_file() and not target.is_symlink() and
                  guest.sha(target) == guest.sha(PATTERN_TARGET),
                  'enforcement:future-fixture-digest')
    for parent in FUTURE_TRUST.parents:
        info = parent.lstat()
        guest.require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and
                      not info.st_mode & 0o022, 'enforcement:unsafe-trust-parent')
    guest.require(not FUTURE_TRUST.exists() and not FUTURE_TRUST.is_symlink(),
                  'enforcement:future-trust-collision')
    guest.run(['fapolicyd-cli', '--file', 'add', str(target), '--trust-file', FUTURE_TRUST.name])
    if guest.package_path().suffix == '.rpm':
        guest.run(['restorecon', str(FUTURE_TRUST)])
    diagnostic = TrustRefreshDiagnostic()
    completion = TrustRefreshCompletion()
    guest.run(['fapolicyd-cli', '--update'])
    expected = [str(target), str(target.stat().st_size), guest.sha(target)]
    # Ubuntu's debdb backend rehashes installed packages on --update. The
    # retained VM evidence shows a successful refresh taking about 40 seconds;
    # allow the guest command budget while still requiring the exact DB entry.
    deadline = time.monotonic() + 120
    try:
        completion.wait(deadline, diagnostic)
    except Exception:
        try:
            collect_trust_refresh_failure(completion.identity)
        except Exception:
            pass
        try:
            collect_trust_database_failure(completion.identity)
        except Exception:
            pass
        raise

    def trust_diagnostic(raw):
        # Each Ubuntu database dump is about 26 MB and collection retains
        # several copies. Keep every row for this exact path (including wrong
        # sizes/digests) and a fingerprint of the full observed database.
        # Interrupted output can end inside a UTF-8 path. Diagnostic decoding
        # must not replace the original interruption with a decoding error.
        rows = [line for line in raw.decode('utf-8', errors='replace').splitlines()
                if len(line.split()) >= 2 and line.split()[1] == str(target)]
        header = f'database_bytes={len(raw)} sha256={hashlib.sha256(raw).hexdigest()}\n'
        counters = diagnostic.snapshot()
        counters['dump_duration_ns'] = time.perf_counter_ns() - dump_started_ns
        # Reuse the owned command artifact: no background sampling or new
        # storage lifetime. Keep the initial counters with every database view.
        metrics = json.dumps({'initial': diagnostic.initial, 'observed': counters}, sort_keys=True)
        return (header + 'trust_refresh=' + metrics + '\n' + '\n'.join(rows) + '\n').encode('utf-8')

    while True:
        dump_started_ns = time.perf_counter_ns()
        rows = [row.split() for row in guest.run(
            ['fapolicyd-cli', '--dump-db'], diagnostic_stdout=trust_diagnostic).splitlines()]
        if any(len(row) == 4 and row[1:] == expected for row in rows):
            return
        guest.require(time.monotonic() < deadline, 'enforcement:future-not-trusted')
        time.sleep(0.25)


def remove_retention_launcher(identity):
    """Remove only the fixed guest fixture witnessed before policy activation."""
    guest.guard()
    desktop = RETENTION_DESKTOP
    current = desktop.lstat()
    guest.require(not desktop.parent.is_symlink() and stat.S_ISREG(current.st_mode) and
                  current.st_nlink == 1 and all(
                      getattr(current, field) == getattr(identity, field) for field in (
                          'st_dev', 'st_ino', 'st_mode', 'st_nlink', 'st_uid', 'st_gid',
                          'st_size', 'st_mtime_ns', 'st_ctime_ns')),
                  'enforcement:launcher-identity-changed')
    desktop.unlink()
    guest.require(not desktop.exists() and not desktop.is_symlink(),
                  'enforcement:launcher-removal-failed')


def launch_as(uid, variant='command'):
    """One directly owned PID becomes the one-shot fixture; no child to discover."""
    guest.guard()
    target, _, _ = native_paths(variant)
    drop_identity(uid)
    sys.stdout.buffer.write(IDENTITY)
    sys.stdout.buffer.flush()
    try:
        os.execv(str(target), [str(target)])
    except OSError as error:
        if error.errno not in (errno.EACCES, errno.EPERM):
            raise guest.GuestError('enforcement:exec-failed') from None
        sys.stdout.buffer.write(DENIED)
        sys.stdout.buffer.flush()
        return 77


def observe_launch(uid, allowed, variant='command'):
    native_paths(variant)
    raw = guest.commands.run(
        ['/usr/bin/python3', '-B', str(guest.PAYLOAD / 'system_enforcement.py')],
        input=json.dumps({'uid': uid, 'variant': variant}).encode(),
        timeout=30, check=False, merge_stderr=False)
    expected = IDENTITY + (READY if allowed else DENIED)
    guest.require(raw == expected and guest.commands.last_returncode == (0 if allowed else 77),
                  'enforcement:expected-allow' if allowed else 'enforcement:expected-denial')


def record_rules(stage, uid, blocked, record, variant='command'):
    # Keep the actual source and compiled rules in the existing private text
    # diagnostics, including on assertion failure; public properties use roles.
    target, _, _ = native_paths(variant)
    clause = (f'sha256hash={guest.sha(target)}' if variant == 'whitespace' else
              f'path={target}')
    expected = f'deny_syslog perm=execute uid={uid} : {clause}'
    texts = []
    for label, path in (('source', RULES), ('compiled', COMPILED_RULES)):
        guest.require(path.is_file() and not path.is_symlink(), 'enforcement:rules-missing')
        raw = path.read_bytes()
        (guest.commands.directory / f'native-{variant}-{stage}-{label}.txt').write_bytes(raw)
        texts.append(raw.decode().splitlines())
        record(f'onpc.native.{variant}.{stage}.{label}.sha256', guest.sha(path))
    guest.require(all((expected in lines) == blocked for lines in texts),
                  'enforcement:rule-state')
    if variant == 'pattern':
        unrelated, _, _ = native_paths('pattern-unrelated')
        future, _, _ = native_paths('pattern-future')
        allow = f'allow perm=execute uid={uid} : path={unrelated}'
        deny = f'deny_syslog perm=execute uid={uid} : dir={target.parent}/'
        future_deny = f'deny_syslog perm=execute uid={uid} : path={future}'
        guest.require(all((deny in lines) == blocked and (allow in lines) == blocked
                          and future_deny not in lines
                          and (not blocked or lines.index(allow) < lines.index(deny))
                          for lines in texts), 'enforcement:pattern-rule-state')
    return tuple(tuple(lines) for lines in texts)


def record_execution_backend(record):
    """Identify the installed dependency; this does not witness live policy."""
    version = package_version('fapolicyd')
    guest.require(re.fullmatch(r'[0-9][A-Za-z0-9.+:~\-]{0,127}', version) is not None,
                  'enforcement:backend-version')
    # Validate before publishing command-derived text. Never put arbitrary
    # command output, paths supplied by an account, or rule data in properties.
    digest = guest.sha(FAPOLICYD)
    record('onpc.enforcement.fapolicyd.package-version', version)
    record('onpc.enforcement.fapolicyd.executable.sha256', digest)


def package_version(name):
    """Query the installed platform database; never infer a dependency version."""
    guest.require(name in {'fapolicyd', 'systemd'}, 'enforcement:dependency-name')
    command = (['rpm', '-q', '--queryformat', '%{EPOCHNUM}:%{VERSION}-%{RELEASE}', name]
               if guest.package_path().suffix == '.rpm' else
               ['dpkg-query', '-W', '-f=${Version}', name])
    return guest.run(command, timeout=10)


def _lose_probe_sender(client):
    """Test-only transport fault, reusing the retained client's bounded close.

    Do not mark the client logically closing: model external transport loss
    while retaining its original connection and callbacks for the adapter.
    An interrupted/late close is collected on the next call to this helper.
    """
    client._context.push_thread_default()
    try:
        if client._pending is None and not client._connection.is_closed():
            client._start_close()
        client._wait(time.monotonic() + 2)
        return client._pending is None and client._connection.is_closed()
    finally:
        client._context.pop_thread_default()


def native_probe_lifecycle(record, *, refuse_admission=False, lose_sender=False):
    """Qualify the installed adapter against systemd; never claim policy receipt.

    The failure case validates the real waiting peer, then withholds admission.
    Recovery owns that same attempt; no stop/kill, replacement adapter or replay.
    The outer guarded controller retains diagnostics and restores the testbed if
    bounded recovery cannot settle it.
    """
    guest.guard()
    guest.enable_diagnostics()
    record_execution_backend(record)
    version = package_version('systemd')
    guest.require(re.fullmatch(r'[0-9][A-Za-z0-9.+:~\-]{0,127}', version) is not None,
                  'probe:manager-version')
    record('onpc.probe.systemd.package-version', version)
    record('onpc.probe.systemd.executable.sha256', guest.sha(Path('/usr/lib/systemd/systemd')))
    previous_path = sys.path[:]
    sys.path[:0] = ['/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker']
    try:
        from oh_no_parent_control import execution_probe as probe
        from gi.repository import Gio
    finally:
        sys.path[:] = previous_path

    root = Path('/run/oh-no-parent-control/probes')
    metadata = root.lstat()
    guest.require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0 and
                  stat.S_IMODE(metadata.st_mode) == 0o700, 'probe:runtime-provisioning')

    class RefusingProbe(probe.ExecutionProbe):
        binding_observed = False

        def _admission_binding(self, *args):
            super()._admission_binding(*args)
            self.binding_observed = True
            raise probe.ChannelRefused('installed qualification withholds admission')

    class LostSenderProbe(probe.ExecutionProbe):
        sender_lost = False

        def _release(self, result):
            if not self.sender_lost:
                # Never discard the pin until the complete native observation
                # is copied. Earlier-loss refusal is qualified locally only.
                if not (result.create_outcome == 'replied' and result.terminal_observed and
                        result.native_verified and result.admission is not None):
                    return super()._release(result)
                self.sender_lost = _lose_probe_sender(self._client)
                if not self.sender_lost:
                    return result
            return super()._release(result)

    connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    adapter_type = (RefusingProbe if refuse_admission else
                    LostSenderProbe if lose_sender else probe.ExecutionProbe)
    adapter = adapter_type(connection)
    result = None
    try:
        result = adapter.run_native()
        # Publish bounded enums/booleans and adapter-owned coordinates only.
        record('onpc.probe.initial.outcome', result.outcome)
        record('onpc.probe.initial.create-error-name', result.create_error_name)
        record('onpc.probe.initial.cleanup-complete', result.cleanup_complete)
        record('onpc.probe.initial.native-verified', result.native_verified)
        record('onpc.probe.initial.terminal-observed', result.terminal_observed)
        record('onpc.probe.initial.channel-result', result.channel_result)
        record('onpc.probe.unit', result.unit)
        record('onpc.probe.manager', result.manager)
        record('onpc.probe.job', result.job)
        guest.require(result.generation is not None, 'probe:generation-missing')
        record('onpc.probe.witness.sha256', result.generation.sha256)
        guest.require(not result.executed, 'probe:receipt-promoted')
        if refuse_admission:
            guest.require(adapter.binding_observed and not result.native_verified and
                          result.admission is None and result.channel_result == '',
                          'probe:expected-admission-refusal')
            guest.require(adapter.pending is not None and not result.cleanup_complete,
                          'probe:expected-retained-attempt')
            guest.require(adapter._generation.verify() == result.generation,
                          'probe:retained-witness')
        else:
            guest.require(result.native_verified and result.outcome == 'identity-unproven' and
                          result.channel_result == 'executed' and result.terminal_observed and
                          result.admission is not None and
                          result.admission.peer.invocation == result.invocation,
                          'probe:expected-native-witness')
    finally:
        deadline = time.monotonic() + 20
        while adapter.pending is not None and time.monotonic() < deadline:
            recovered = adapter.recover()
            if recovered is not None:
                result = recovered
            if adapter.pending is not None:
                time.sleep(0.05)
        record('onpc.probe.cleanup-complete', adapter.pending is None)
        if adapter.pending is not None:
            # Keep exact owned coordinates in private JUnit evidence. The outer
            # controller, not a guessed unit-name operation, owns VM recovery.
            record('onpc.probe.pending.unit', adapter.pending.unit)
            record('onpc.probe.pending.job', adapter.pending.job)
            record('onpc.probe.pending.create-error-name', adapter.pending.create_error_name)
        guest.require(adapter.pending is None, 'probe:cleanup-incomplete')
    if lose_sender:
        record('onpc.probe.sender-lost', adapter.sender_lost)
        guest.require(adapter.sender_lost and not connection.is_closed(), 'probe:sender-loss-missing')
    guest.require(result is not None and result.cleanup_complete and result.client_closed and
                  result.reference_released and not result.executed, 'probe:cleanup-evidence')
    record('onpc.probe.effective-job-timeout-usec', result.job_timeout_usec)
    guest.require(result.job_timeout_usec == 4_000_000, 'probe:effective-job-timeout')
    guest.require(not Path(result.generation.directory).exists(), 'probe:generation-not-collected')
    current = root.lstat()
    guest.require((current.st_dev, current.st_ino, current.st_mode, current.st_uid, current.st_gid) ==
                  (metadata.st_dev, metadata.st_ino, metadata.st_mode, metadata.st_uid, metadata.st_gid),
                  'probe:runtime-root-changed')


def _broker_storage_identity():
    raw = guest.run(['systemctl', 'show', guest.BROKER,
                     '--property=MainPID,InvocationID,ActiveState,ProtectSystem,RuntimeDirectoryPreserve'],
                    timeout=10)
    fields = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
    guest.require(fields.get('ActiveState') == 'active' and
                  fields.get('ProtectSystem') == 'strict' and
                  fields.get('RuntimeDirectoryPreserve') == 'yes' and
                  re.fullmatch(r'[1-9][0-9]{0,9}', fields.get('MainPID', '')) is not None and
                  re.fullmatch(r'[0-9a-f]{32}', fields.get('InvocationID', '')) is not None,
                  'probe:broker-storage-identity')
    return fields['MainPID'], fields['InvocationID']


def _in_broker_mount(operation):
    """Read-pin the guarded broker namespace; never signal its discovered PID.

    Unshare filesystem state in a dedicated joined thread before setns/chroot.
    No caller thread changes namespace/root, even if the operation fails. The
    retained root FD prevents absolute paths from using the old root mount.
    This qualifies mount restrictions, not the broker's capabilities/seccomp.
    """
    guest.guard()
    identity = _broker_storage_identity()
    descriptors = []
    try:
        namespace = os.open(f'/proc/{identity[0]}/ns/mnt', os.O_RDONLY | os.O_CLOEXEC)
        descriptors.append(namespace)
        root = os.open(f'/proc/{identity[0]}/root', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        descriptors.append(root)
        guest.require(_broker_storage_identity() == identity, 'probe:broker-replaced')
        expected = os.fstat(namespace).st_ino
        guest.require(expected != os.stat('/proc/thread-self/ns/mnt').st_ino,
                      'probe:broker-mount-not-isolated')
        results, errors = [], []

        def worker():
            try:
                os.unshare(os.CLONE_FS)
                os.setns(namespace, os.CLONE_NEWNS)
                os.fchdir(root)
                os.chroot('.')
                os.chdir('/')
                guest.require(os.stat('/proc/thread-self/ns/mnt').st_ino == expected,
                              'probe:broker-mount-mismatch')
                guest.require(os.statvfs('/usr').f_flag & os.ST_RDONLY,
                              'probe:strict-mount-not-readonly')
                results.append(operation())
            except BaseException as error:
                errors.append(error)

        thread = threading.Thread(target=worker, name='onpc-probe-storage')
        thread.start()
        try:
            thread.join()
        finally:
            # Do not close descriptors or hand off while the owned worker lives.
            while thread.is_alive():
                thread.join()
        if errors:
            raise errors[0]
        guest.require(len(results) == 1, 'probe:storage-worker-result')
        guest.require(_broker_storage_identity() == identity, 'probe:broker-replaced')
        return results[0], identity
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def native_probe_storage_lifecycle(record):
    """Preserve one exact owner across stop/start and restart; never adopt residue."""
    guest.guard()
    guest.enable_diagnostics()
    previous_path = sys.path[:]
    sys.path[:0] = ['/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker']
    try:
        from oh_no_parent_control.probe_generation import ProbeGeneration
    finally:
        sys.path[:] = previous_path
    # Retain before prepare, including partial creation and worker failure.
    owner, fresh = ProbeGeneration(), ProbeGeneration()
    try:
        identity, broker = _in_broker_mount(owner.prepare)
        record('onpc.probe.storage.witness.sha256', identity.sha256)
        record('onpc.probe.storage.generation', identity.token)
        guest.require(not owner.close(settled=False) and owner.verify() == identity,
                      'probe:unsettled-storage-not-retained')
        guest.require(_broker_storage_identity() == broker, 'probe:broker-replaced')
        guest.run(['systemctl', 'stop', guest.BROKER], timeout=20)
        guest.require(guest.run(['systemctl', 'show', guest.BROKER,
                                 '--property=ActiveState', '--value'], timeout=10) == 'inactive',
                      'probe:broker-not-stopped')
        guest.require(owner.verify() == identity, 'probe:storage-lost-on-stop')
        record('onpc.probe.storage.stop-preserved', True)
        guest.run(['systemctl', 'start', guest.BROKER], timeout=30)
        preserved, started = _in_broker_mount(owner.verify)
        guest.require(preserved == identity and started[1] != broker[1],
                      'probe:storage-start-identity')
        guest.run(['systemctl', 'restart', guest.BROKER], timeout=30)
        preserved, restarted = _in_broker_mount(owner.verify)
        guest.require(preserved == identity and restarted[1] != started[1],
                      'probe:storage-restart-identity')
        other, current = _in_broker_mount(fresh.prepare)
        guest.require(current == restarted and other.token != identity.token and
                      owner.verify() == identity, 'probe:storage-residue-adopted')
        record('onpc.probe.storage.restart-preserved', True)
        record('onpc.probe.storage.fresh-independent', True)
    finally:
        # These owners never dispatch a unit or open a channel: settlement is
        # certain after the worker joins. No recursive cleanup or broker-PID kill.
        fresh_closed = owner_closed = False
        try:
            try:
                fresh_closed = fresh.close(settled=True)
            finally:
                owner_closed = owner.close(settled=True)
        finally:
            record('onpc.probe.storage.cleanup-complete', fresh_closed and owner_closed)
        guest.require(fresh_closed and owner_closed, 'probe:storage-cleanup-incomplete')
    guest.require(_broker_storage_identity() == restarted, 'probe:broker-replaced')


def broker_save_failure_recovery(record):
    """Obligation 145: real broker time/policy writes cross a failed disk save.

    Pin the selected child's original record with the existing owned mount
    fixture. Atomic replacement fails in the actual broker, after its native
    time/filter writes. The persistent fault also refuses preference rollback;
    independently read the unchanged bytes and restored native state rather
    than treating that rollback error as proof of either loss or recovery.
    """
    from product_logs import read_events
    from system_assertions import account_states
    from system_graphical_expiry import wait_for
    from system_product_failures import allow_product_fault
    from system_removal_faults import Fault, identity, mounted_fault

    accounts = provision_native()
    child, parent = accounts['child'], accounts['parent']
    untouched = (accounts['other'], parent)

    def require(condition, reason):
        guest.require(condition, 'broker-save:' + reason)

    with PersistentCaller(parent) as caller:
        def admitted_reply(method, signature, args):
            def attempt():
                reply = caller.call(method, signature, args)
                # Startup reconciliation can still hold the transaction lock
                # after activation. Busy confirms that no save was attempted.
                return None if reply.get('error') == guest.BUS + '.Error.Busy' else reply

            return wait_for(attempt, 'broker-save:transaction-still-busy:' + method)

        def request(method, signature='()', args=()):
            return accepted(admitted_reply(method, signature, args), category='broker-save:call-failed')

        original = request('GetPreferences', '(u)', (child,))[0]
        preferences = json.loads(original)
        require(not preferences['parent_control_enabled'] and not preferences['apps'],
                'requires-clean-policy')
        peers = account_states(untouched)
        request('SetParentControl', '(ubu)', (child, True, 30))
        preferences.update(parent_control_enabled=True, daily_time_limit_minutes=30,
                           apps={DESKTOP_ID: {'state': 'permanent', 'targets': [str(TARGET)],
                                              'patterns': [], 'user_saved_match_rule': False}})
        request('SetPreferences', '(us)', (child, json.dumps(preferences)))
        prior = account_states((child,))[child]
        require(prior[1:4] == (2, 1800, [0, 0]) and
                json.loads(request('GetPreferences', '(u)', (child,))[0]) == preferences,
                'setup-readback')
        record_rules('save-before', child, True, record)
        observe_launch(child, False)
        observe_launch(accounts['other'], True)
        require(account_states(untouched) == peers, 'setup-changed-other-accounts')
        record('onpc.broker-save.prior', '30-minutes; blocked-native-app; peer-allowed')
        print('onpc-system: stage=broker-save-prior-policy outcome=passed', flush=True)

        path = Path('/var/lib/oh-no-parent-control/preferences') / f'{child}.json'
        saved_identity = identity(path)
        fault = Fault('broker-save', path, saved_identity)
        previous_segments = {row['segment'] for row in read_events('broker')}
        # Start under the fault so the service's private mount namespace sees
        # the pinned record. No product bytes or adapter behavior is replaced.
        guest.run(['systemctl', 'stop', guest.BROKER])
        with mounted_fault(fault, path, record, readonly=True):
            try:
                guest.activate_broker(restart=False)
                with allow_product_fault('broker', 'backend'):
                    reply = admitted_reply('SetParentControl', '(ubu)', (child, True, 45))
                require(reply.get('error') == guest.BUS + '.Error.RollbackFailure'
                        and 'result' not in reply, 'save-failure-not-exposed')
                fresh = [row for row in read_events('broker')
                         if row['segment'] not in previous_segments]
                require(len({row['segment'] for row in fresh}) == 1 and
                        any(row['event'] == 'preferences.005' for row in fresh) and
                        all(any(row['event'] == 'core.parent-control-stage' and
                                row['fields'] == {'stage': stage, 'outcome': outcome}
                                for row in fresh) for stage, outcome in (
                                    ('preferences', 'failed'), ('rollback-account', 'accepted'))),
                        'storage-failure-and-account-rollback-not-observed')
                require(account_states((child,))[child] == prior and
                        account_states(untouched) == peers, 'failed-save-changed-account-state')
                record_rules('save-failed', child, True, record)
                observe_launch(child, False)
                observe_launch(accounts['other'], True)
                record('onpc.broker-save.failure',
                       'storage-replacement-refused; error-exposed; prior-time-policy-and-peers-preserved')
                print('onpc-system: stage=broker-save-fault-rollback outcome=passed', flush=True)
            finally:
                # Drain the faulted service before removing only our mount.
                guest.run(['systemctl', 'stop', guest.BROKER])
        require(identity(path) == saved_identity, 'original-record-not-restored')
        guest.activate_broker(restart=False)
        request('SetParentControl', '(ubu)', (child, True, 45))
        expected = {**preferences, 'daily_time_limit_minutes': 45}
        after = account_states((child,))[child]
        require(json.loads(request('GetPreferences', '(u)', (child,))[0]) == expected and
                json.loads(after[0]) == expected and after[1:] == (prior[1], 2700, *prior[3:]),
                'retry-not-committed')
        require(account_states(untouched) == peers, 'retry-changed-other-accounts')
        record_rules('save-retried', child, True, record)
        observe_launch(child, False)
        observe_launch(accounts['other'], True)
        record('onpc.broker-save.retry', 'same-45-minute-save-committed; app-policy-and-peers-preserved')
        print('onpc-system: stage=broker-save-retry outcome=passed', flush=True)

        # Existing outer baseline restoration owns failure recovery. On success
        # also restore the logical policy through the same real parent caller.
        request('SetParentControl', '(ubu)',
                (child, False, json.loads(original)['daily_time_limit_minutes']))
        request('SetPreferences', '(us)', (child, original))
        require(request('GetPreferences', '(u)', (child,))[0] == original and
                account_states(untouched) == peers, 'policy-restoration-mismatch')
        record('onpc.broker-save.cleanup', 'owned-mount-removed; original-policy-restored; peers-unchanged')


def partial_termination_retry(record):
    """Obligation 150: retain a real irreversible partial result across retry.

    Use the installed production dependency graph under the existing exclusive
    broker fault fixture. Only this terminator's second signal is refused; its
    discovery, first kill, broker rollback, native policy and retry are real.
    This is engineering fault injection, not a public approval journey.
    """
    from system_assertions import account_states

    # The mechanical command is admitted only for the two child accounts on
    # Fedora. Use the existing trusted witness so the parent can run the same
    # executable as both children without changing native admission policy.
    variant = 'trusted-hard'
    target, _, desktop_id = native_paths(variant)
    accounts = provision_native(variant)
    child, other, parent = (accounts[role] for role in ('child', 'other', 'parent'))

    def require(condition, reason):
        guest.require(condition, 'partial-termination:' + reason)

    def stage(name, value):
        record('onpc.partial-termination.' + name, value)
        print(f'onpc-system: stage=partial-termination-{name} outcome=passed', flush=True)

    peers = account_states((other, parent))
    with PersistentCaller(parent) as caller:
        def request(method, signature='()', args=()):
            return accepted(caller.call(method, signature, args),
                            category='partial-termination:broker-call-failed')

        original = request('GetPreferences', '(u)', (child,))[0]
        preferences = json.loads(original)
        require(not preferences['apps'] and not preferences['parent_control_enabled'],
                'requires-clean-policy')
        request('SetParentControl', '(ubu)', (child, True, 30))
        preferences.update(parent_control_enabled=True, daily_time_limit_minutes=30,
                           apps={desktop_id: {'state': 'conditional', 'targets': [str(target)],
                                              'patterns': [], 'user_saved_match_rule': False}})
        request('SetPreferences', '(us)', (child, json.dumps(preferences)))

        # Reuse the installed composition, without changing shipped code or
        # adding a service/fault protocol. The normal broker is stopped and
        # runtime-masked so no second writer can reconcile our temporary grant.
        with guest.isolated_broker_for_faults():
            previous_path = sys.path[:]
            sys.path[:0] = ['/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker']
            try:
                from gi.repository import Gio
                from oh_no_parent_control.core import BackendFailure
                from oh_no_parent_control.app_termination import AppTerminationError
                from oh_no_parent_control.service import production_dependencies
            finally:
                sys.path[:] = previous_path
            connection = Gio.DBusConnection.new_for_address_sync(
                'unix:path=/run/dbus/system_bus_socket',
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            processes = []
            descriptors = []
            deadline = time.monotonic() + 600

            def remaining():
                budget = deadline - time.monotonic()
                require(budget > 0, 'history-budget-exhausted')
                return min(180, budget)

            try:
                dependencies = production_dependencies(connection)
                native = dependencies.accounts
                terminator = dependencies.running_apps
                broker = dependencies.broker_factory(
                    dependencies.config_loader, dependencies.authorizer, native,
                    dependencies.preferences, dependencies.extensions,
                    dependencies.timer_usage, dependencies.application_catalog, terminator)
                # Engineering setup represents a previously approved soft-app
                # exception with ample headroom; no approval is claimed here.
                native.set_extension(child, (int(time.time()), 1200))
                native.set_filter(child, (False, ()))
                prior = account_states((child,))[child]
                require(prior[1:3] == (2, 1800) and prior[3][1] == 1200 and
                        prior[4] == [False, []], 'initial-time-and-policy')
                require(account_states((other, parent)) == peers, 'setup-changed-peers')

                # Every handle is created here and stays unreaped until its
                # explicit observation/cleanup. Use the existing finite native
                # fixture and its readiness protocol, never a process-name scan.
                for uid in (child, child, other, parent):
                    account = pwd.getpwuid(uid)
                    process = subprocess.Popen(
                        [str(target), '--stay-alive'], user=uid, group=account.pw_gid,
                        extra_groups=[], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
                    processes.append(process)
                    descriptor = os.pidfd_open(process.pid)
                    descriptors.append(descriptor)
                    ready, _, _ = select.select([process.stdout], (), (), remaining())
                    require(bool(ready) and process.stdout.readline() == READY and
                            process.poll() is None, 'app-not-ready')
                    entry = Path('/proc') / str(process.pid)
                    require(terminator._process_uids(entry / 'status') == (uid,) * 4 and
                            (entry / 'exe').resolve() == target, 'app-identity')
                child_pids = {process.pid for process in processes[:2]}
                real_signal = terminator._pidfd_send_signal
                signaled = []
                refused = []

                def partial_signal(descriptor, sig, info, flags):
                    fields = dict(line.split(':', 1) for line in
                                  (Path('/proc/self/fdinfo') / str(descriptor)).read_text().splitlines())
                    pid = int(fields['Pid'].strip())
                    require(pid in child_pids and pid not in signaled and not refused and
                            sig == signal.SIGKILL, 'unexpected-signal-target')
                    if signaled:
                        refused.append(pid)
                        raise PermissionError(errno.EPERM, 'owned partial-termination fault')
                    real_signal(descriptor, sig, info, flags)
                    signaled.append(pid)
                    exited, _, _ = select.select([descriptor], (), (), remaining())
                    require(bool(exited), 'first-app-did-not-exit')

                stage('ready', 'two-child-apps; same-native-app-owned-by-other-child-and-parent')
                terminator._pidfd_send_signal = partial_signal
                failure = None
                try:
                    broker.revoke_one_time_grant(parent, child)
                except BackendFailure as error:
                    failure = error
                finally:
                    terminator._pidfd_send_signal = real_signal
                require(isinstance(failure, BackendFailure) and
                        isinstance(failure.__cause__, AppTerminationError) and
                        isinstance(failure.__cause__.__cause__, PermissionError) and
                        len(signaled) == len(refused) == 1, 'partial-fault-not-exposed')
                closed = tuple(index + 1 for index, process in enumerate(processes[:2])
                               if process.poll() == -signal.SIGKILL)
                survivors = tuple(index + 1 for index, process in enumerate(processes[:2])
                                  if process.poll() is None)
                require(len(closed) == len(survivors) == 1 and
                        processes[closed[0] - 1].pid == signaled[0] and
                        processes[survivors[0] - 1].pid == refused[0], 'wrong-partial-app-set')
                after_failure = account_states((child,))[child]
                require(after_failure == (*prior[:4], [False, [str(target)]]),
                        'failed-revoke-time-or-strict-policy')
                require(account_states((other, parent)) == peers and
                        all(process.poll() is None for process in processes[2:]),
                        'failure-disturbed-peers')
                record_rules('partial-failed', child, True, record, variant=variant)
                stage('failed-result', json.dumps({'closed_original_apps': closed,
                                                  'surviving_original_apps': survivors,
                                                  'old_time_preserved': True,
                                                  'strict_policy': True, 'peers_unchanged': True}))

                # The same broker retries the same revocation with the signal
                # fault removed. No application is relaunched or substituted.
                broker.revoke_one_time_grant(parent, child)
                require(all(process.wait(timeout=30) == -signal.SIGKILL
                            for process in processes[:2]), 'retry-did-not-close-original-apps')
                after_retry = account_states((child,))[child]
                require(after_retry == (*prior[:3], [0, 0], [False, [str(target)]]),
                        'retry-time-or-strict-policy')
                require(not terminator.has_running(child, (str(target),), ()) and
                        account_states((other, parent)) == peers and
                        all(process.poll() is None for process in processes[2:]),
                        'retry-disturbed-peers-or-restored-apps')
                record_rules('partial-retried', child, True, record, variant=variant)
                stage('retry', 'remaining-original-app-closed; first-still-closed; grant-cleared; peers-unchanged')
            finally:
                # Attempt every directly owned child even if another cleanup
                # fails. Never discover or signal an unrelated process.
                cleanup_errors = []
                for process in processes:
                    try:
                        if process.poll() is None:
                            process.kill()
                        process.wait(timeout=30)
                    except Exception as error:
                        cleanup_errors.append(error)
                    finally:
                        process.stdout.close()
                for descriptor in descriptors:
                    os.close(descriptor)
                connection.close_sync(None)
                if cleanup_errors and sys.exc_info()[0] is None:
                    raise cleanup_errors[0]

        request('SetParentControl', '(ubu)',
                (child, False, json.loads(original)['daily_time_limit_minutes']))
        request('SetPreferences', '(us)', (child, original))
        require(request('GetPreferences', '(u)', (child,))[0] == original and
                account_states((other, parent)) == peers, 'restoration-mismatch')
        stage('cleanup', 'owned-apps-reaped; signal-fault-removed; normal-broker-and-policy-restored')


def native_policy_transition(accounts, record, variant='command', *, caller=None):
    """Representative hard/soft transitions, with UID isolation throughout."""
    # One real caller owns this continuous history, including restoration. Keep
    # every observation fresh while avoiding a new interpreter/bus connection
    # for each policy write and readback. The shared caller owns its exact child.
    with (PersistentCaller(accounts['parent']) if caller is None else nullcontext(caller)) as caller:
        guest.require(caller.uid == accounts['parent'], 'enforcement:caller-identity')
        _native_policy_transition(accounts, record, variant, caller)


def _native_policy_transition(accounts, record, variant, caller):
    def request(method, signature='()', args=()):
        return accepted(caller.call(method, signature, args),
                        category='enforcement:broker-call-failed')

    guest.guard()
    target, desktop, desktop_id = native_paths(variant)
    guest.require(variant in ('command', 'whitespace', 'pattern', 'retention'),
                  'enforcement:fixture-variant')
    record_execution_backend(record)
    prefix = f'onpc.native.{variant}'
    record(f'{prefix}.fixture.sha256', guest.sha(target))
    child, other = (accounts[role] for role in ('child', 'other'))
    applications = request('ListApplications', '(u)', (child,))[0]
    matches = [row for row in applications if row[0] == desktop_id]
    guest.require(len(matches) == 1 and matches[0][4] == [str(target)],
                  'enforcement:catalog-target')
    original = request('GetPreferences', '(u)', (child,))[0]
    preferences = json.loads(original)
    guest.require(not preferences['apps'] and not preferences['parent_control_enabled'],
                  'enforcement:requires-clean-policy')
    other_before = request('GetPreferences', '(u)', (other,))[0]
    original_limit = preferences['daily_time_limit_minutes']
    screen_time_attempted = False
    future_created = False
    launcher_identity = desktop.lstat() if variant == 'retention' else None
    if variant == 'pattern':
        future, _, _ = native_paths('pattern-future')
        guest.require(not future.exists() and not future.is_symlink(),
                      'enforcement:future-fixture-collision')
    # Share the screen-time classes across fixtures: command owns hard/off,
    # hard/on and soft/on; whitespace owns hash matching and soft/off. Repeating
    # hard/off with the same hash renderer adds no boundary. Pattern and
    # retention retain their distinct matching/persistence and recovery checks.
    # Every fixture retains an initial allowed launch, denial and recovery.
    # Clear each denial before the next mode so stale rules cannot satisfy it.
    stages = (('allowed', None), ('hard', 'permanent'), ('restored', None))
    if variant == 'whitespace':
        stages = (('allowed', None), ('soft', 'conditional'), ('soft-restored', None))
    if variant == 'command':
        stages += (('enabled-hard', 'permanent'), ('enabled-restored', None),
                   ('enabled-soft', 'conditional'), ('enabled-soft-restored', None))
    try:
        # Clear and witness the hard denial before testing soft policy so stale
        # hard rules cannot satisfy the conditional-policy assertion.
        for stage, app_state in stages:
            enabled = stage.startswith('enabled-')
            if enabled and not screen_time_attempted:
                # SetPreferences deliberately cannot toggle screen-time control.
                # Mark before calling: even a failed reply can follow a write.
                screen_time_attempted = True
                request('SetParentControl', '(ubu)', (child, True, original_limit))
                toggled = json.loads(request('GetPreferences', '(u)', (child,))[0])
                guest.require(toggled['parent_control_enabled'] is True and
                              toggled['daily_time_limit_minutes'] == original_limit and
                              toggled['apps'] == preferences['apps'],
                              'enforcement:screen-time-readback')
            preferences['parent_control_enabled'] = enabled
            blocked = app_state is not None
            preferences['apps'] = ({desktop_id: {
                'state': app_state, 'targets': [str(target)],
                'patterns': [str(target.with_name('Versioned-*.AppImage'))] if variant == 'pattern' else [],
                'user_saved_match_rule': variant == 'pattern'}} if blocked else {})
            # The fresh original read already established the clean policy.
            # Observe its real rules/launches before any save; rewriting the
            # same empty policy only repeats native compilation and reload.
            if stage == 'allowed':
                saved = json.loads(original)
            else:
                transaction = (child, json.dumps(preferences))
                if variant == 'command' and stage == 'restored':
                    # Obligation 149: fail the real notification while lifting
                    # an already witnessed denial. Keep the daemon running;
                    # restored files and command errors alone prove no safety.
                    from product_logs import read_events
                    from system_assertions import account_states
                    from system_product_failures import allow_product_fault
                    from system_removal_faults import metadata, parents

                    prior = account_states(accounts.values())
                    early = RULES.with_name('01-oh-no-parent-control-deny.rules')
                    rule_bytes = tuple(path.read_bytes() for path in (early, RULES, COMPILED_RULES))
                    previous_events = {(row['segment'], row['sequence'])
                                       for row in read_events('broker')}
                    channel = Path('/run/fapolicyd/fapolicyd-update.fifo')
                    # Vendor tmpfiles declares root:fapolicyd 0770, while
                    # systemd's RuntimeDirectory=fapolicyd can recreate it as
                    # root:root 0755. Accept only these exact layouts; keep
                    # higher ancestors strict and pin this directory below.
                    parents(channel.parent)
                    directory_metadata = metadata(channel.parent.lstat())
                    record(f'{prefix}.reload-directory', json.dumps({
                        'is_directory': stat.S_ISDIR(directory_metadata[4]),
                        'root_owner': directory_metadata[2] == 0,
                        'root_group': directory_metadata[3] == 0,
                        'service_group': directory_metadata[3] == grp.getgrnam('fapolicyd').gr_gid,
                        'mode': format(stat.S_IMODE(directory_metadata[4]), '04o'),
                        'expected_layouts': ['root:root 0755', 'root:fapolicyd 0770'],
                    }, sort_keys=True))
                    guest.require(stat.S_ISDIR(directory_metadata[4]) and
                                  (*directory_metadata[2:4],
                                   stat.S_IMODE(directory_metadata[4])) in
                                  ((0, 0, 0o755), (0, grp.getgrnam('fapolicyd').gr_gid, 0o770)),
                                  'enforcement:reload-directory-identity')
                    # Match fapolicyd-cli: prefer the RPM plugin's update FIFO
                    # and fall back to the legacy name only if it is absent.
                    try:
                        original_metadata = metadata(channel.lstat())
                    except FileNotFoundError:
                        channel = channel.with_name('fapolicyd.fifo')
                        original_metadata = metadata(channel.lstat())
                    mode = stat.S_IMODE(original_metadata[4])
                    guest.require(stat.S_ISFIFO(original_metadata[4]) and mode == 0o660
                                  and original_metadata[2] == 0 and original_metadata[5] == 1,
                                  'enforcement:reload-channel-identity')
                    descriptor = os.open(channel, os.O_RDONLY | os.O_NONBLOCK |
                                         os.O_NOFOLLOW | os.O_CLOEXEC)
                    try:
                        def channel_identity():
                            guest.require(metadata(channel.parent.lstat()) == directory_metadata,
                                          'enforcement:reload-directory-changed')
                            current = metadata(os.fstat(descriptor))
                            guest.require(current == metadata(channel.lstat()),
                                          'enforcement:reload-channel-changed')
                            return (*current, tuple((name, os.getxattr(descriptor, name))
                                                    for name in sorted(os.listxattr(descriptor))))

                        original_channel = channel_identity()
                        guest.require(original_channel[:6] == original_metadata,
                                      'enforcement:reload-channel-changed')
                        # The vendor CLI refuses notification unless its FIFO
                        # mode is exactly 0660. Keep the compiler and CLI usable:
                        # Fedora's fagenrules also invokes --check-rules.
                        disabled = (*original_channel[:4],
                                    original_channel[4] & ~0o060, *original_channel[5:])
                        # AccountsService also signals the broker to reconcile
                        # asynchronously while the reload channel is disabled.
                        with allow_product_fault('broker', 'backend'):
                            os.fchmod(descriptor, mode & ~0o060)
                            try:
                                guest.require(channel_identity() == disabled,
                                              'enforcement:reload-fault-not-installed')
                                reply = caller.call('SetPreferences', '(us)', transaction)
                                guest.require(reply.get('error') == guest.BUS + '.Error.RollbackFailure'
                                              and 'result' not in reply,
                                              'enforcement:reload-failure-not-exposed')
                                events = [row for row in read_events('broker')
                                          if (row['segment'], row['sequence']) not in previous_events]
                                guest.require(any(row['event'] == 'execution-policy.014' and
                                                  row['fields'].get('stage') == 'notify'
                                                  for row in events) and
                                              not any(row['event'] in ('execution-policy.013',
                                                                       'execution-policy.014') and
                                                      row['fields'].get('stage') == 'compile'
                                                      for row in events),
                                              'enforcement:notification-failure-not-observed')
                                guest.require(account_states(accounts.values()) == prior and
                                              tuple(path.read_bytes() for path in
                                                    (early, RULES, COMPILED_RULES)) == rule_bytes,
                                              'enforcement:reload-rollback-mismatch')
                                record_rules('reload-failed', child, True, record)
                                observe_launch(child, False)
                                observe_launch(other, True)
                                record(f'{prefix}.reload-failure',
                                       'notify-failed; prior-rules-and-accounts-restored; child-denied; peer-allowed')
                                print('onpc-system: stage=native-command-reload-failure outcome=passed', flush=True)
                            finally:
                                guest.require(channel_identity() == disabled,
                                              'enforcement:reload-cleanup-identity-changed')
                                os.fchmod(descriptor, mode)
                                guest.require(channel_identity() == original_channel,
                                              'enforcement:reload-channel-not-restored')
                            # A reconciliation that hit the disabled FIFO can
                            # still report its failure after mode restoration.
                            # The identical save must succeed and synchronizes
                            # with that in-flight native policy work.
                            request('SetPreferences', '(us)', transaction)
                    finally:
                        os.close(descriptor)
                else:
                    request('SetPreferences', '(us)', transaction)
                saved = json.loads(request('GetPreferences', '(u)', (child,))[0])
            guest.require(saved['parent_control_enabled'] is enabled and
                          saved['daily_time_limit_minutes'] == original_limit and
                          saved['apps'] == preferences['apps'],
                          'enforcement:policy-readback')
            rules_before = record_rules(stage, child, blocked, record, variant=variant)
            if variant == 'retention' and stage == 'hard':
                remove_retention_launcher(launcher_identity)
                applications = request('ListApplications', '(u)', (child,))[0]
                guest.require(all(row[0] != desktop_id for row in applications),
                              'enforcement:launcher-still-listed')
                record(f'{prefix}.missing.catalog', 'absent')
                retained = json.loads(request('GetPreferences', '(u)', (child,))[0])
                guest.require(retained == saved, 'enforcement:missing-policy-lost')
                # Exercise the public save's catalog reconciliation, not just
                # persistence before the next write. The executable stays put.
                request('SetPreferences', '(us)', (child, json.dumps(retained)))
                retained = json.loads(request('GetPreferences', '(u)', (child,))[0])
                guest.require(retained == saved, 'enforcement:missing-policy-lost')
                record_rules('missing', child, True, record, variant=variant)
                record(f'{prefix}.missing.saved-policy', 'retained')
            if variant == 'pattern' and stage == 'hard':
                provision_future()
                future_created = True
                record(f'{prefix}.future.fixture.sha256', guest.sha(future))
            observe_launch(child, not blocked, variant=variant)
            record(f'{prefix}.{stage}.child', 'denied' if blocked else 'allowed')
            if variant == 'command' and stage == 'restored':
                observe_launch(other, True)
                guest.require(account_states((other, accounts['parent'])) ==
                              {uid: prior[uid] for uid in (other, accounts['parent'])},
                              'enforcement:reload-retry-changed-other-accounts')
                record(f'{prefix}.reload-retry',
                       'identical-save-committed; child-allowed; peers-unchanged; notification-channel-restored')
            # The initial control and each denied policy prove UID isolation.
            # Repeating the other user's allow after clearing this child's
            # denial adds no new result; the child's own recovery stays live.
            if stage == 'allowed' or blocked:
                observe_launch(other, True, variant=variant)
                record(f'{prefix}.{stage}.other', 'allowed')
            if blocked:
                # Check saved-state isolation while this policy is active;
                # later recovery must not hide a transient cross-user write.
                guest.require(request('GetPreferences', '(u)', (other,))[0] == other_before,
                              'enforcement:other-preferences-changed')
            if variant == 'pattern':
                for launch_variant in ('pattern-unrelated', 'pattern-future'):
                    if launch_variant == 'pattern-future' and not future_created:
                        continue
                    if launch_variant == 'pattern-unrelated' and stage != 'allowed' and not blocked:
                        # This nonmatch was allowed both before and during the
                        # denial. Only the blocked versions need a recovery.
                        continue
                    allowed = launch_variant == 'pattern-unrelated' or not blocked
                    observe_launch(child, allowed, variant=launch_variant)
                    record(f'{prefix}.{stage}.{launch_variant}.child',
                           'allowed' if allowed else 'denied')
                    if blocked:
                        observe_launch(other, True, variant=launch_variant)
                        record(f'{prefix}.{stage}.{launch_variant}.other', 'allowed')
                if stage == 'hard':
                    # Trusted files can encounter a distribution allow before
                    # late wildcard guards. Prove the same future version stays
                    # denied after native trust admission, with no policy rescan.
                    trust_future()
                    observe_launch(child, False, variant='pattern-future')
                    observe_launch(other, True, variant='pattern-future')
                    record(f'{prefix}.future.trusted-child-denied', 'passed')
                    rules_after = record_rules('hard-future', child, True, record, variant=variant)
                    guest.require(rules_after == rules_before, 'enforcement:future-rules-changed')
                    record(f'{prefix}.future.unchanged-rules', 'passed')
            print(f'onpc-system: stage=native-{variant}-{stage} outcome=passed', flush=True)
    finally:
        # This is the scenario's policy restoration. Outer VM baseline cleanup
        # remains authoritative on failure; never hide the original exception.
        failed = sys.exc_info()[0] is not None
        restoration_error = None
        if screen_time_attempted:
            try:
                request('SetParentControl', '(ubu)', (child, False, original_limit))
            except Exception as error:
                restoration_error = error
        # Restore app choices even if disabling screen time failed. The full
        # preference readback must still reject a retained enabled state.
        try:
            restored = None
            if not failed and restoration_error is None:
                try:
                    restored = request('GetPreferences', '(u)', (child,))[0]
                except Exception:
                    # A failed observation cannot prevent the original repair.
                    pass
            if restored != original:
                request('SetPreferences', '(us)', (child, original))
                restored = request('GetPreferences', '(u)', (child,))[0]
            guest.require(restored == original,
                          'enforcement:policy-restore-mismatch')
            # The active-policy checks above cover transient isolation. This
            # final comparison also covers recovery and policy restoration.
            guest.require(request('GetPreferences', '(u)', (other,))[0] == other_before,
                          'enforcement:other-preferences-changed')
        except Exception as error:
            restoration_error = restoration_error or error
        if restoration_error is not None:
            record(f'{prefix}.policy-restoration', 'failed')
            if not failed:
                raise restoration_error
        else:
            record(f'{prefix}.policy-restoration', 'passed')


def main():
    try:
        if len(sys.argv) == 3 and sys.argv[1] == 'trust-database-metadata':
            guest.guard()
            guest.require(re.fullmatch(r'[0-9a-f]{32}', sys.argv[2]) is not None and
                          sys.argv[2] != '0' * 32, 'enforcement:trust-diagnostic-identity')
            raw = guest.run(['systemctl', 'show', 'fapolicyd.service',
                             '--property=MainPID,InvocationID,ActiveState'], timeout=1)
            fields = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
            guest.require(fields.get('MainPID') == '0' and fields.get('ActiveState') == 'failed' and
                          fields.get('InvocationID') == sys.argv[2],
                          'enforcement:trust-diagnostic-not-exited')
            try:
                metadata = trust_database_metadata()
            except Exception:
                metadata = {'outcome': 'unavailable'}
            print(json.dumps(metadata, sort_keys=True), flush=True)
            return 0
        request = json.load(sys.stdin)
        guest.require(isinstance(request, dict) and set(request) == {'uid', 'variant'},
                      'enforcement:launch-request')
        return launch_as(request['uid'], request['variant'])
    except (guest.GuestError, OSError, ValueError, KeyError, TypeError):
        print('onpc-system: stage=native-launch outcome=failed', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
