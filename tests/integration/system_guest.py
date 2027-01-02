#!/usr/bin/python3
"""Guarded installed-package smoke; imported by host tests without side effects."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import grp
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from owned_commands import Commands, CommandError

PAYLOAD = Path('/var/tmp/onpc-system-input')
MARKER = Path('/etc/onpc-system-test.json')
BASELINE = Path('/etc/oh-no-parent-control-test-baseline.json')
BUS = 'com.puffyslippers.OhNoParentControl1'
BROKER = 'oh-no-parent-control-broker.service'
DISPLAY = 'display-manager.service'
POLICY = 'fapolicyd.service'
FEDORA_POLICY_READY = 'oh-no-parent-control-execution-policy-ready.service'
PLASMA_LOGIN = 'plasmalogin.service'
PLASMA_LOGIN_PAM = ('plasmalogin', 'plasmalogin-autologin', 'plasmalogin-greeter')
PLASMA_LOGIN_INTEGRATION = Path('/etc/xdg/plasma-workspace/env/zz-oh-no-parent-control-plasmalogin.sh')
STATION_SHELL_LINK = Path('/usr/libexec/oh-no-parent-control-nologin')
EXPIRY_DIAGNOSTICS = Path('/var/lib/onpc-test-graphical-expiry')
KIOSK_CONFINEMENT_STATE = Path('/var/lib/oh-no-parent-control/kiosk-confinement.json')
commands = Commands()


class GuestError(RuntimeError):
    """Only fixed categories, never command output or account data."""


def require(condition, category):
    if not condition:
        raise GuestError(category)


def parse_properties(output, names, *, category, repeated=()):
    """Read complete systemctl/loginctl properties without losing duplicates.

    Callers own commands, identity checks and expected values. Only explicitly
    repeated properties (such as ExecStartPost) may contain multiple rows.
    """
    values = {}
    for row in output.splitlines():
        require('=' in row, category)
        name, value = row.split('=', 1)
        require(name in names and (name not in values or name in repeated), category)
        values[name] = values[name] + '\n' + value if name in values else value
    require(set(values) == set(names), category)
    return values


def run(argv, timeout=120, *, diagnostic_stdout=None):
    if argv[0] not in ('apt-get', 'dnf'):
        options = {} if diagnostic_stdout is None else {'diagnostic_stdout': diagnostic_stdout}
        return commands.run(argv, timeout=timeout, merge_stderr=False,
                            **options).decode('utf-8').strip()
    # Only package operations expose text. Identity/account probes and their
    # replies remain in private artifacts. Flush both APT streams over SSH while
    # it runs; the host spectator applies its normal redaction and size bounds.
    print('$ ' + shlex.join(argv), flush=True)

    def forward(data, stream):
        output = getattr(sys, stream).buffer
        output.write(data)
        output.flush()

    try:
        return commands.run(argv, timeout=timeout, merge_stderr=False,
                            on_output=forward, terminal=True).decode('utf-8').strip()
    finally:
        if commands.last_returncode is not None:
            print(f'[exit {commands.last_returncode}]', flush=True)


def enable_diagnostics():
    if commands.directory is None:
        directory = PAYLOAD / 'private'
        directory.mkdir(mode=0o700, exist_ok=True)
        commands.directory = Path(tempfile.mkdtemp(prefix='stage-', dir=directory))


def runtime_service_mask(unit, *, category, identity=None):
    """Create or verify an attempt-owned runtime mask, never adopt another one.

    Callers keep their service invocation, stop/start order and recovery policy.
    Supplying the recorded identity only verifies; it never changes the mask.
    """
    guard()
    require(re.fullmatch(r'[A-Za-z0-9_.@:-]+\.service', unit) is not None,
            category + ':mask-unit')
    path = Path('/run/systemd/system') / unit
    if identity is None:
        require(not path.exists() and not path.is_symlink(), category + ':foreign-mask')
        run(['systemctl', 'mask', '--runtime', unit], timeout=30)
    current = path.lstat()
    require(stat.S_ISLNK(current.st_mode) and current.st_uid == current.st_gid == 0
            and os.readlink(path) == '/dev/null', category + ':mask-owner')
    observed = (current.st_dev, current.st_ino)
    require(identity is None or observed == identity, category + ':mask-replaced')
    return observed


def remove_runtime_service_mask(unit, identity, *, category):
    """Remove only the unchanged mask created by this attempt."""
    require(identity is not None, category + ':missing-mask-identity')
    runtime_service_mask(unit, category=category, identity=identity)
    run(['systemctl', 'unmask', '--runtime', unit], timeout=30)


@contextmanager
def isolated_broker_for_faults():
    """Give direct fault injection sole policy ownership in this leased guest."""
    guard()
    mask = Path('/run/systemd/system') / BROKER
    require(not mask.exists() and not mask.is_symlink(), 'expiry:foreign-broker-mask')
    invocation = run(['systemctl', 'show', BROKER,
                      '--property=InvocationID', '--value'])
    require(run(['systemctl', 'is-active', BROKER]) == 'active'
            and re.fullmatch(r'[0-9a-f]{32}', invocation) is not None
            and invocation != '0' * 32, 'expiry:fault-broker-not-active')
    identity = runtime_service_mask(BROKER, category='expiry:fault-broker')
    try:
        require(run(['systemctl', 'show', BROKER,
                     '--property=InvocationID', '--value']) == invocation,
                'expiry:fault-broker-replaced')
        run(['systemctl', 'stop', BROKER], timeout=30)
        require(run(['systemctl', 'show', BROKER,
                     '--property=ActiveState', '--value']) == 'inactive',
                'expiry:fault-broker-not-stopped')
        yield
    finally:
        remove_runtime_service_mask(BROKER, identity, category='expiry:fault-broker')
        # We already stopped this invocation under the mask. A second stop
        # after unmasking can cancel a live client's newly queued activation.
        activate_broker(restart=False)


@contextmanager
def isolated_extension_monitor():
    """Use the installed broker with only its optional monitor factory absent."""
    from oh_no_parent_control import extension_monitor

    guard()
    overrides = Path('/run/systemd/system') / (BROKER + '.d')
    override = overrides / 'onpc-test-extension-monitor.conf'
    overrides.mkdir(exist_ok=True)
    # Keep the bind source visible to systemd when the broker uses PrivateTmp.
    with tempfile.TemporaryDirectory(prefix='no-extension-monitor-', dir=overrides) as work:
        module = Path(work) / 'extension_monitor.py'
        module.write_text('ExtensionMonitor = None\n')
        unit = f'[Service]\nBindReadOnlyPaths={module}:{extension_monitor.__file__}\n'
        identity = None
        started = False
        try:
            with isolated_broker_for_faults():
                with override.open('x') as stream:
                    status = os.fstat(stream.fileno())
                    identity = (status.st_dev, status.st_ino)
                    stream.write(unit)
                run(['systemctl', 'daemon-reload'])
            started = True
            yield
        finally:
            if identity is not None:
                status = override.lstat()
                require((status.st_dev, status.st_ino) == identity,
                        'extension-parent:monitor-override-replaced')
                override.unlink()
                run(['systemctl', 'daemon-reload'])
                if started:
                    # Prevent pending child requests from cancelling the stop.
                    with isolated_broker_for_faults():
                        pass


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate_marker(marker, expected, machine, domain):
    require(isinstance(marker, dict) and marker.get('purpose') == 'onpc-system-test', 'marker-purpose')
    require(re.fullmatch(r'[0-9a-f]{32}', expected or '') and marker.get('run') == expected, 'run-identity')
    require(marker.get('machine_id') == machine and machine != marker.get('host_machine_id'), 'machine-identity')
    require(marker.get('domain_uuid') == domain.lower(), 'domain-identity')
    for key in ('baseline_sha256', 'preparation_sha256', 'package_sha256',
                'selected_inputs_sha256'):
        require(isinstance(marker.get(key), str) and re.fullmatch(r'[0-9a-f]{64}', marker[key]), 'marker-digest')


def check_prepared_hostname(expected_digest, hostname):
    require(sha(BASELINE) == expected_digest, 'preparation-digest')
    prepared = json.loads(BASELINE.read_text())
    require(hostname == prepared['guest']['hostname'], 'hostname')


def os_release():
    return {key: value.strip('"\'') for key, value in
            (line.split('=', 1) for line in Path('/etc/os-release').read_text().splitlines()
             if '=' in line)}


def guard(*, expected_selinux='Enforcing'):
    # Only the explicit enforcement-fault fixture expects Permissive. Keep
    # every guest/run/input ownership check and require the exact planned state.
    require(expected_selinux in ('Enforcing', 'Permissive'), 'selinux-expected-state')
    require(os.geteuid() == 0, 'root-required')
    info = MARKER.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == info.st_gid == 0 and
            stat.S_IMODE(info.st_mode) == 0o600, 'marker-permissions')
    marker = json.loads(MARKER.read_text())
    validate_marker(marker, os.environ.get('ONPC_EXPECTED_RUN'),
                    Path('/etc/machine-id').read_text().strip(),
                    Path('/sys/class/dmi/id/product_uuid').read_text().strip())
    require(run(['systemd-detect-virt', '--vm']) in {'kvm', 'qemu'}, 'virtualization')
    check_prepared_hostname(marker['preparation_sha256'], Path('/etc/hostname').read_text().strip())
    fedora = os_release().get('ID') == 'fedora'
    require(fedora or expected_selinux == 'Enforcing', 'selinux-expected-state')
    package = PAYLOAD / ('package.rpm' if fedora else 'package.deb')
    require(package == package_path(), 'package-platform')
    if fedora:
        require(run(['getenforce']) == expected_selinux, 'selinux-enforcing')
    require(sha(package) == marker['package_sha256'], 'package-digest')
    inventory = json.loads((PAYLOAD / 'transfer-sha256.json').read_text())
    for relative, expected in inventory.items():
        path = PAYLOAD / relative
        require(not Path(relative).is_absolute() and '..' not in Path(relative).parts and
                not path.is_symlink() and path.is_file() and sha(path) == expected, 'transfer-digest')
    return marker


def package_path():
    require(not ((PAYLOAD / 'package.rpm').exists() and (PAYLOAD / 'package.deb').exists()),
            'ambiguous-package-format')
    return PAYLOAD / ('package.rpm' if (PAYLOAD / 'package.rpm').exists() else 'package.deb')


def package_identity(package, *, installed=False):
    if package.suffix == '.rpm':
        identity = '%{NAME}-%{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH}'
        return run(['rpm', '-q' if installed else '-qp', '--queryformat', identity,
                    'oh-no-parent-control' if installed else str(package)])
    return run(['dpkg-query', '-W', '-f=${Version}', 'oh-no-parent-control'] if installed
               else ['dpkg-deb', '-f', str(package), 'Version'])


def verify_package_payload(package=None, *, category='package'):
    """Verify retained payload even while native configuration needs recovery."""
    package = package_path() if package is None else package
    require(package_identity(package, installed=True) == package_identity(package),
            category + '-version')
    require(not run(['rpm' if package.suffix == '.rpm' else 'dpkg', '--verify',
                     'oh-no-parent-control']), category + '-file-digests')
    if package.suffix == '.rpm':
        require(run(['getenforce']) == 'Enforcing', 'selinux-enforcing')


def verify_package_files(package=None, *, category='package'):
    package = package_path() if package is None else package
    if package.suffix != '.rpm':
        require(run(['dpkg-query', '-W', '-f=${Status}', 'oh-no-parent-control']) ==
                'install ok installed', category + '-status')
    verify_package_payload(package, category=category)


def verify_package():
    verify_package_files()
    if package_path().suffix == '.rpm':
        # RPM can commit its database despite a failed post-transaction
        # scriptlet. Require the configured app and its independent boot gate.
        config = Path('/etc/oh-no-parent-control/config.json').stat()
        require(config.st_uid == 0 and stat.S_IMODE(config.st_mode) == 0o600,
                'configuration-permissions')
        # The broker is a static Type=dbus service. A public read exercises
        # normal activation after reboot, without restarting a service.
        started = time.monotonic()
        try:
            verify_installed_broker(reboot_required=False)
        except CommandError:
            try:
                broker_setup_failure_diagnostic(time.monotonic() - started)
            except Exception:
                # An unavailable diagnostic must not replace the failed check.
                pass
            raise
        for unit in (BROKER, FEDORA_POLICY_READY):
            require(run(['systemctl', 'is-active', unit]) == 'active', 'service-ready')


def broker_setup_failure_diagnostic(call_seconds):
    """Bounded independent discovery read; preserve the first setup failure.

    Do not start/restart a service, accept the reread, or emit account replies,
    D-Bus owner names or exception messages. The retained SSH stdout owns this
    observation even when setup fails before guest artifacts can be collected.
    """
    original_returncode = commands.last_returncode
    observation = {'event': 'broker-setup-failure',
                   'command_returncode': original_returncode,
                   'call_seconds': round(call_seconds, 3),
                   'discovery': 'unavailable', 'services': {}}

    def discovery():
        try:
            from gi.repository import Gio, GLib
            connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            try:
                connection.call_sync(BUS, '/com/puffyslippers/OhNoParentControl1', BUS,
                    'ListManagedUsers', None, GLib.VariantType.new('(a(uss))'),
                    Gio.DBusCallFlags.NO_AUTO_START, 1000, None)
                return 'succeeded'
            except GLib.Error as error:
                remote = Gio.DBusError.get_remote_error(error)
                known = {BUS + '.Error.' + code: 'product:' + code for code in (
                    'RebootRequired', 'AccessDenied', 'InvalidRequest', 'Failed',
                    'BackendFailure', 'Busy')}
                known.update({'org.freedesktop.DBus.Error.' + code: 'dbus:' + code
                              for code in ('ServiceUnknown', 'NameHasNoOwner',
                                           'NoReply', 'Timeout', 'AccessDenied')})
                return known.get(remote, 'other-error')
        except Exception:
            return 'unavailable'

    def service_state(unit):
        try:
            state = commands.run(['systemctl', 'is-active', unit], timeout=3,
                                 check=False, merge_stderr=False).decode().strip()
            return state if state in (
                'active', 'inactive', 'failed', 'activating', 'deactivating',
                'reloading', 'unknown') else 'unavailable'
        except Exception:
            return 'unavailable'

    try:
        observation['discovery'] = discovery()
        for unit in (BROKER, 'oh-no-parent-control-execution-policy-ready.service'):
            observation['services'][unit] = service_state(unit)
        print(json.dumps(observation, sort_keys=True), flush=True)
        # Observe the already requested startup through its documented service
        # budget. Never activate/restart the broker or accept a later success as
        # repairing the original call. Emit fixed, bounded records only.
        if observation['services'][BROKER] == 'activating':
            settled_at = time.monotonic()
            deadline = settled_at + 180
            state = 'activating'
            while state == 'activating' and time.monotonic() < deadline:
                time.sleep(min(1, max(0, deadline - time.monotonic())))
                state = service_state(BROKER)
            terminal = {'event': 'broker-setup-settlement',
                        'observation_seconds': round(time.monotonic() - settled_at, 3),
                        'service': state, 'discovery': discovery(),
                        'result': 'unavailable', 'exit_status': None}
            try:
                raw = commands.run(['systemctl', 'show', BROKER,
                    '--property=Result', '--property=ExecMainStatus'], timeout=3,
                    check=False, merge_stderr=False).decode()
                properties = dict(line.split('=', 1) for line in raw.splitlines()
                                  if '=' in line)
                result = properties.get('Result')
                if result in ('success', 'exit-code', 'signal', 'core-dump',
                              'timeout', 'watchdog', 'start-limit-hit', 'resources',
                              'protocol', 'oom-kill'):
                    terminal['result'] = result
                status = properties.get('ExecMainStatus', '')
                if re.fullmatch(r'[0-9]{1,3}', status):
                    terminal['exit_status'] = int(status)
            except Exception:
                pass
            print(json.dumps(terminal, sort_keys=True), flush=True)
        broker_startup_cause_diagnostic()
    finally:
        commands.last_returncode = original_returncode


def broker_startup_cause_diagnostic():
    """Project known startup errors and a single outside-service trust read.

    The service can fail before the normal artifact collector is available.
    Never print raw journal text, account data or unrelated trust records, and
    never refresh trust or activate a service from this failure-only probe.
    """
    observation = {'event': 'broker-startup-cause', 'journal': 'unavailable',
                   'causes': [], 'outside_service_trust': 'unavailable'}
    known = {
        'onpc.service: saved-data migration is incomplete': 'migration-incomplete',
        'onpc.service: child trust database is not ready': 'child-trust-not-ready',
        'onpc.runtime startup failed': 'runtime-import-failed',
    }
    try:
        raw = commands.run(['journalctl', '--no-pager', '-b', '-u', BROKER,
                            '--lines=100', '--output=json'], timeout=5,
                           check=False, merge_stderr=False).decode()
        causes = set()
        for line in raw.splitlines():
            message = json.loads(line).get('MESSAGE')
            if not isinstance(message, str):
                continue
            if message in known:
                causes.add(known[message])
            # These are fixed helper error categories. Validate the complete
            # message; discard module names instead of forwarding journal text.
            match = re.fullmatch(
                r'oh-no-parent-control: child trust database is not ready '
                r'\((deadline modules=[A-Za-z0-9_,.\-]+|cli-timeout|'
                r'cli-exit status=[0-9]+|output-decoding|manifest-or-read)\)', message)
            if match:
                causes.add('child-trust-' + match[1].split()[0])
        observation['journal'] = 'read' if commands.last_returncode == 0 else 'read-failed'
        observation['causes'] = sorted(causes)
    except Exception:
        pass
    try:
        manifest = Path('/usr/share/oh-no-parent-control/child-extension.trust')
        expected = {tuple(line.split()) for line in manifest.read_text().splitlines()
                    if line.strip() and not line.startswith('#')}
        require(bool(expected) and all(len(row) == 3 for row in expected),
                'diagnostic-trust-manifest')
        raw = commands.run(['/usr/libexec/oh-no-parent-control-package-activation',
                            'read-child-trust'], timeout=5,
                           check=False, merge_stderr=False)
        if commands.last_returncode == 0:
            rows = json.loads(raw)
            require(isinstance(rows, list) and all(isinstance(row, list) and
                    len(row) == 3 and all(isinstance(value, str) for value in row)
                    for row in rows), 'diagnostic-trust-reply')
            present = {tuple(row) for row in rows}
            require(present <= expected, 'diagnostic-trust-unexpected-record')
            observation['outside_service_trust'] = (
                'complete' if present == expected else 'missing-records')
            observation['missing_records'] = len(expected - present)
        else:
            observation['outside_service_trust'] = 'read-failed'
    except Exception:
        pass
    print(json.dumps(observation, sort_keys=True), flush=True)
    child_trust_inputs_diagnostic()


def child_trust_inputs_diagnostic(*, include_timing=False):
    """Separate missing integration inputs from a daemon/database load failure.

    Only fixed categories and numeric observations leave this probe. It does
    not reload the database, repair files, or accept a subsequent startup.
    """
    observation = {'event': 'child-trust-inputs', 'installed_trust': 'unavailable',
                   'file_backend': 'unavailable', 'daemon_journal': 'unavailable',
                   'daemon_events': []}

    def read_fixed(path):
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
                    info.st_size <= 65536, 'diagnostic-trust-input')
            contents = stream.read(65537)
            require(len(contents) <= 65536, 'diagnostic-trust-input-size')
            return contents.decode('utf-8')

    try:
        manifest = read_fixed('/usr/share/oh-no-parent-control/child-extension.trust')
        installed = read_fixed('/etc/fapolicyd/trust.d/oh-no-parent-control.trust')
        observation['installed_trust'] = 'matches' if installed == manifest else 'differs'
    except FileNotFoundError:
        observation['installed_trust'] = 'missing-input'
    except Exception:
        pass
    try:
        config = read_fixed('/etc/fapolicyd/fapolicyd.conf')
        selections = re.findall(r'^\s*trust\s*=\s*([^#\n]+)', config, re.MULTILINE)
        if len(selections) == 1:
            observation['file_backend'] = (
                'enabled' if 'file' in [value.strip() for value in selections[0].split(',')]
                else 'disabled')
        elif not selections:
            observation['file_backend'] = 'distribution-default'
        else:
            observation['file_backend'] = 'ambiguous'
    except Exception:
        pass
    try:
        raw = commands.run(['journalctl', '--no-pager', '-b', '-u', 'fapolicyd.service',
                            '--lines=200', '--output=json'], timeout=5,
                           check=False, merge_stderr=False).decode()
        events = set()
        timeline = []
        for line in raw.splitlines():
            entry = json.loads(line)
            message = entry.get('MESSAGE')
            if not isinstance(message, str):
                continue
            if include_timing:
                event = {
                    'It looks like there was an update of the system... Syncing DB.': 'refresh-start',
                    'Updating trust database': 'database-update',
                    'Creating trust database': 'database-create',
                    'Loading trust data from file backend': 'file-backend-load',
                    'Importing trust data from file backend': 'file-backend-import',
                    'Updated': 'refresh-completed',
                }.get(message)
                count = re.fullmatch(r'Computing hashes for ([0-9]+) packages\.', message)
                if count:
                    event = 'package-hashing'
                timestamp = str(entry.get('__MONOTONIC_TIMESTAMP', ''))
                if event and timestamp.isascii() and timestamp.isdecimal():
                    row = {'event': event, 'boot_seconds': int(timestamp) / 1000000}
                    if count:
                        row['packages'] = int(count[1])
                    timeline.append(row)
            if message in ('Loading trust data from file backend', 'Loading file backend',
                           'Importing trust data from file backend'):
                events.add('file-backend-load')
            if message == 'Updated':
                events.add('refresh-completed')
            if re.fullmatch(r'(?:Failed to load (?:trust )?data from backend|'
                            r'Failed to create trust database, create_database\(\)|'
                            r'Cannot update trust database!)' + r'(?: \([0-9]+\))?', message):
                events.add('database-load-error')
            # Project only errors naming the package-owned trust file. Never
            # forward the journal's paths, unrelated records or free text.
            if '/etc/fapolicyd/trust.d/oh-no-parent-control.trust' in message and any(
                    token in message.lower() for token in ('cannot', "can't", 'denied', 'error')):
                events.add('owned-trust-file-error')
        observation['daemon_journal'] = 'read' if commands.last_returncode == 0 else 'read-failed'
        observation['daemon_events'] = sorted(events)
        if include_timing:
            observation['daemon_timeline'] = timeline
    except Exception:
        pass
    print(json.dumps(observation, sort_keys=True), flush=True)


def pam_service_path(name):
    """Locate the effective service file without following a local symlink."""
    local = Path('/etc/pam.d') / name
    require(not local.is_symlink(), 'pam-original:unsafe-local')
    return local if local.exists() else Path('/usr/lib/pam.d') / name


LOCKER_PAM_SERVICES = ('kde', 'kde-fingerprint', 'kde-smartcard', 'kde-face', 'kde-u2f')
PLASMA_PAM_SERVICES = ('sddm', 'sddm-autologin', 'sddm-greeter', *LOCKER_PAM_SERVICES)


def sddm_active():
    """Kubuntu pairs SDDM with Plasma; GDM keeps the GNOME route."""
    return unit_properties(DISPLAY, 'Id')['Id'] == 'sddm.service'


def plasma_active():
    """Whether SDDM or Plasma Login Manager signs users in, and so into Plasma."""
    return unit_properties(DISPLAY, 'Id')['Id'] in ('sddm.service', PLASMA_LOGIN)


def plasma_login_service():
    """The live Plasma login manager's desktop PAM service: SDDM or Plasma Login Manager."""
    require(plasma_active(), 'plasma:display-manager')
    return unit_properties(DISPLAY, 'Id')['Id'].removesuffix('.service')


def display_pam_services():
    """Record the active manager's PAM services and any associated lockers."""
    manager = unit_properties(DISPLAY, 'Id')['Id']
    if manager == PLASMA_LOGIN:
        return (*PLASMA_LOGIN_PAM, *LOCKER_PAM_SERVICES)
    return PLASMA_PAM_SERVICES if manager == 'sddm.service' else ('gdm-password',)


def station_shell():
    """The installed Plasma Login Manager integration retains its link under GDM."""
    native = '/usr/sbin/nologin'
    if not (os.path.lexists(PLASMA_LOGIN_INTEGRATION) or display_pam_services()[0] == 'plasmalogin'):
        return native
    require(os.path.lexists(STATION_SHELL_LINK), 'kiosk-shell:missing-link')
    info = STATION_SHELL_LINK.lstat()
    require(stat.S_ISLNK(info.st_mode) and info.st_uid == info.st_gid == 0
            and info.st_nlink == 1 and os.readlink(STATION_SHELL_LINK) == native,
            'kiosk-shell:unsafe-link')
    return str(STATION_SHELL_LINK)


def pam_service_state():
    """Measure the original service bytes and local/vendor selection independently.

    These fixed, root-owned files are read before installation and again after
    removal. Product restoration records are deliberately not the oracle. A
    locker service the system ships no rules for is recorded as absent.
    """
    services = {}
    for name in (*display_pam_services(), 'systemd-user'):
        path = pam_service_path(name)
        source = 'local' if path.parent == Path('/etc/pam.d') else 'vendor'
        if name.startswith('kde') and not path.exists():
            services[name] = {'source': 'absent'}
            continue
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, 'rb') as stream:
                info = os.fstat(stream.fileno())
                require(stat.S_ISREG(info.st_mode) and info.st_uid == info.st_gid == 0 and
                        not info.st_mode & 0o022 and info.st_nlink == 1 and
                        info.st_size <= 65536, 'pam-original:unsafe-file')
                contents = stream.read(65537)
                require(len(contents) <= 65536, 'pam-original:oversized-file')
        except OSError:
            raise GuestError('pam-original:unreadable-file') from None
        services[name] = {'source': source, 'sha256': hashlib.sha256(contents).hexdigest(),
                          'mode': stat.S_IMODE(info.st_mode)}
    return services


def fedora_kde_packages(phase, *, clean):
    """Save the transaction's two RPM inventories alongside normal diagnostics.

    `gnome` names the installed GNOME packages; a clean computer has none.
    """
    enable_diagnostics()
    release = os_release()
    require((release.get('ID'), release.get('VARIANT_ID')) == ('fedora', 'kde'),
            'fedora-kde:unexpected-os-edition')
    packages = sorted(run(['rpm', '-qa', '--queryformat',
                           '%{NAME}\t%{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH}\n']).splitlines())
    manager = unit_properties(DISPLAY, 'Id', 'FragmentPath')
    names = {row.split('\t')[0] for row in packages}
    observation = {'packages': packages, 'manager': manager, 'gnome': sorted(names & {'gdm', 'gnome-shell'})}
    path = commands.directory / f'fedora-kde-packages-{phase}.txt'
    with path.open('x') as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump(observation, stream, indent=2)
    require({'plasma-login-manager', 'plasma-workspace'} <= names
            and not (clean and observation['gnome']), f'fedora-kde:package-set-{phase}')
    require(manager['Id'] == PLASMA_LOGIN and Path(manager['FragmentPath']).name == PLASMA_LOGIN,
            f'fedora-kde:display-manager-{phase}')
    return observation


def pam_rules(path, section):
    return [rule for line in path.read_text().splitlines()
            if (rule := ' '.join(line.split('#', 1)[0].split())).split(' ', 1)[0]
            in (section, '-' + section, '@include')]


def stock_fedora_kde_pam(state):
    vendor = Path('/usr/lib/pam.d')
    local = Path('/etc/pam.d')
    records = run([
        'rpm', '-q', '--queryformat', '[%{FILENAMES}\t%{FILEDIGESTS}\n]',
        'plasma-login-manager']).splitlines()
    rpm_digests = dict(row.split('\t', 1) for row in records if '\t' in row)
    for name in PLASMA_LOGIN_PAM:
        digest = state[name]
        require(digest['source'] == 'vendor'
                and digest['sha256'] == rpm_digests.get(str(vendor / name)),
                'fedora-kde:modified-stock-manager-pam:' + name)
    require(pam_rules(vendor / 'plasmalogin', 'account') ==
            ['account required pam_nologin.so', 'account include password-auth']
            and pam_rules(local / 'password-auth', 'account') == ['account required pam_unix.so']
            and 'account include system-auth' in pam_rules(vendor / 'plasmalogin-autologin', 'account'),
            'fedora-kde:stock-account-order')
    run(['authselect', 'check'])
    authselect = run(['authselect', 'current', '--raw']).split()
    require(bool(authselect) and not authselect[0].startswith('custom/'), 'fedora-kde:stock-profile')
    return {'authselect_features': authselect[1:], 'install_started': int(time.time())}


def verify_fedora_kde_install(before, *, reboot_required):
    require(unit_properties(DISPLAY, 'Id')['Id'] == before['fedora_kde']['manager']['Id'] == PLASMA_LOGIN,
            'fedora-kde:display-manager-changed')
    vendor = Path('/usr/lib/pam.d')
    local = Path('/etc/pam.d')
    for name in PLASMA_LOGIN_PAM:
        require(sha(vendor / name) == before['pam_services'][name]['sha256'],
                'fedora-kde:vendor-pam-changed:' + name)
    features = run(['authselect', 'current', '--raw']).split()[1:]
    require(features == before['fedora_kde']['authselect_features'], 'fedora-kde:authselect-features-changed')
    module = 'pam_oh_no_parent_control.so'
    kiosk = f'account required {module} kiosk'
    normal = local / 'plasmalogin'
    require(pam_rules(normal, 'auth') == [f'auth include {vendor}/plasmalogin']
            and pam_rules(normal, 'account') ==
            [f'account requisite {module} reset', 'account requisite pam_nologin.so',
             'account include password-auth'], 'fedora-kde:normal-account-include')
    password = pam_rules(local / 'password-auth', 'account')
    require(password[:3] ==
            ['account [success=1 auth_err=ignore default=die] pam_succeed_if.so quiet service != plasmalogin',
             'account [success=ok default=die] pam_unix.so', kiosk]
            and password[-2:] ==
            ['account [success=1 auth_err=ignore default=die] pam_succeed_if.so quiet service = plasmalogin',
             'account required pam_unix.so'], 'fedora-kde:protected-native-account-order')
    require(pam_service_path('plasmalogin-autologin') == vendor / 'plasmalogin-autologin'
            and pam_rules(local / 'system-auth', 'account')[:1] == [kiosk],
            'fedora-kde:automatic-account-order')
    require(pam_rules(local / 'plasmalogin-greeter', 'account') ==
            [f'account include {vendor}/plasmalogin-greeter'], 'fedora-kde:greeter-account-order')
    socket = 'oh-no-parent-control-plasma-locker.socket'
    require(run(['systemctl', 'is-active', socket]) == 'active', 'fedora-kde:locker-socket-not-ready')
    label = run(['stat', '--format=%C', '/run/oh-no-parent-control-plasma'])
    require(label.split(':')[2:3] == ['system_dbusd_var_run_t'], 'fedora-kde:runtime-selinux-label')
    audit = access_audit(related_only=True,
                         since=before['fedora_kde']['install_started'] if reboot_required else 0)
    print(json.dumps({'event': 'fedora-kde-selinux-audit', **audit}, sort_keys=True),
          file=sys.stderr, flush=True)
    require(audit.get('available'), 'fedora-kde:audit-unavailable')
    require(not audit['denials'], 'fedora-kde:related-selinux-denial')


def before_install(*, fedora_kde=False, clean=False):
    marker = guard()
    kde = fedora_kde_packages('before', clean=clean) if fedora_kde else None
    status = (kde['packages'] if kde is not None else
              run(['rpm', '-qa', '--queryformat', '%{NAME}\n'] if package_path().suffix == '.rpm'
                  else ['dpkg-query', '-W', '-f=${Package}\t${db:Status-Abbrev}\n']).splitlines())
    require(not any(line.split('\t')[0] == 'oh-no-parent-control' for line in status),
            'baseline-product-present')
    require(not Path('/etc/oh-no-parent-control').exists() and
            not Path('/var/lib/oh-no-parent-control').exists(), 'baseline-product-residue')
    pam = pam_service_state()
    if kde is not None:
        del kde['packages']
        kde.update(stock_fedora_kde_pam(pam))
    (PAYLOAD / 'before.json').write_text(json.dumps({
        'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
        'package_sha256': marker['package_sha256'], 'baseline_sha256': marker['baseline_sha256'],
        'pam_services': pam,
        **({'fedora_kde': kde} if kde is not None else {}),
    }))
    print('onpc-system: stage=pre-install outcome=passed', flush=True)
    return kde


def install(*, kiosk_examples=False, fedora_kde=False, clean=False):
    before = before_install(fedora_kde=fedora_kde, clean=clean)
    transaction = install_package(recommends=kiosk_examples)
    if fedora_kde:
        after = fedora_kde_packages('after', clean=clean)
        require(after['gnome'] == before['gnome'], 'fedora-kde:gnome-packages-changed')
        require('oh-no-parent-control' in {row.split('\t')[0] for row in after['packages']},
                'fedora-kde:product-missing-after-install')
        stdout = transaction.read_text(errors='replace')
        stderr = transaction.with_name(transaction.stem + '-stderr.txt')
        if stderr.exists():
            stdout += '\n' + stderr.read_text(errors='replace')
        require(not re.search(
            r'(?im)^.*\bstop\b[^\n]*oh-no-parent-control-broker\.service[^\n]*'
            r'(?:not loaded|not found|could not be found|does not exist|no such unit)', stdout),
            'fedora-kde:stopped-missing-broker-at-first-install')
    if kiosk_examples:
        # Exercise the session menu users get from a normal Kubuntu install.
        sessions = Path('/usr/share/wayland-sessions')
        for example in ('gnome-kiosk-script-wayland', 'org.gnome.Kiosk.SearchApp.Session'):
            require((sessions / f'{example}.desktop').is_file(), f'setup:missing-session:{example}')


def sample_install_trust(stop, samples):
    """Observe rebuild cost without reading package data or changing the daemon.

    Retain at most ten minutes of numeric guest/process counters. No command
    lines, account identities, unrelated trust records or process signals.
    """
    started = time.monotonic()
    for _ in range(60):
        row = {'seconds': round(time.monotonic() - started, 3)}
        try:
            row['boot_seconds'] = float(Path('/proc/uptime').read_text().split()[0])
            cpu = Path('/proc/stat').read_text().splitlines()[0].split()
            row['guest_cpu_ticks'] = [int(value) for value in cpu[1:]]
            for kind in ('cpu', 'io', 'memory'):
                pressure = Path('/proc/pressure', kind).read_text()
                match = re.search(r'^some .*\btotal=([0-9]+)$', pressure, re.MULTILINE)
                if match:
                    row[kind + '_pressure_us'] = int(match[1])
        except (OSError, ValueError):
            row['guest_counters'] = 'unavailable'
        try:
            # Observe file-cache churn directly; CPU and read-byte totals alone
            # do not show whether the guest is reclaiming cached package data.
            for line in Path('/proc/vmstat').read_text().splitlines():
                key, value = line.split()
                if key in ('pgmajfault', 'pswpin', 'pswpout', 'pgscan_kswapd',
                           'pgscan_direct', 'workingset_refault_file'):
                    row['guest_' + key] = int(value)
            for line in Path('/proc/meminfo').read_text().splitlines():
                key, value = line.split(':', 1)
                if key in ('MemAvailable', 'Cached', 'SwapFree'):
                    row['guest_' + key + '_kb'] = int(value.split()[0])
        except (OSError, ValueError):
            row['guest_cache_counters'] = 'unavailable'
        try:
            # Separate cold-read volume from slow virtual-disk service. Keep
            # numeric device IDs only, and omit partitions to avoid counting
            # the same I/O twice. Deltas describe this installation interval.
            disks = []
            for line in Path('/proc/diskstats').read_text().splitlines():
                fields = line.split()
                major, minor = int(fields[0]), int(fields[1])
                if (int(fields[3]) == 0 or
                        Path('/sys/dev/block', f'{major}:{minor}', 'partition').exists()):
                    continue
                if len(disks) == 32:
                    row['guest_disks_truncated'] = True
                    break
                disks.append({'major': major, 'minor': minor,
                              'reads': int(fields[3]), 'read_sectors': int(fields[5]),
                              'read_ms': int(fields[6]), 'in_flight': int(fields[11]),
                              'io_ms': int(fields[12]), 'weighted_io_ms': int(fields[13])})
            row['guest_disks'] = disks
        except (OSError, ValueError, IndexError):
            row['guest_disks'] = 'unavailable'
        try:
            pid = int(Path('/run/fapolicyd.pid').read_text().strip())
            require(pid > 1, 'diagnostic-daemon-pid')
            process = Path('/proc', str(pid))
            require((process / 'comm').read_text().strip() == 'fapolicyd',
                    'diagnostic-daemon-identity')
            fields = (process / 'stat').read_text().rpartition(')')[2].split()
            row['daemon_start_ticks'] = int(fields[19])
            row['daemon_cpu_ticks'] = int(fields[11]) + int(fields[12])
            row['daemon_block_io_ticks'] = int(fields[39])
            row['daemon_minor_faults'] = int(fields[7])
            row['daemon_major_faults'] = int(fields[9])
            for line in (process / 'io').read_text().splitlines():
                key, value = line.split(':', 1)
                if key in ('rchar', 'syscr', 'read_bytes'):
                    row['daemon_' + key] = int(value)
            # A restart during sampling cannot join two processes' counters.
            current = (process / 'stat').read_text().rpartition(')')[2].split()
            require(current[19] == fields[19], 'diagnostic-daemon-replaced')
        except (OSError, ValueError, IndexError, GuestError):
            row = {key: value for key, value in row.items()
                   if not key.startswith('daemon_')}
            row['daemon_counters'] = 'unavailable'
        samples.append(row)
        if stop.wait(10):
            break


def install_package(*, recommends=False):
    """Install through Make and return its private transaction stdout path."""
    from contextlib import redirect_stdout
    import threading
    from guest_install_recipe import install as install_recipe
    enable_diagnostics()
    # The retained failure ended while debdb was still hashing. Observe that
    # interval, rather than guessing from counters collected after it finishes.
    # This guest-only observer owns no subprocess, storage or VM resource.
    started = time.monotonic()
    samples = []
    stop = threading.Event()
    observer = threading.Thread(target=sample_install_trust, args=(stop, samples))
    try:
        observer.start()
    except RuntimeError:
        # An unavailable observer must not prevent the real installation.
        observer = None
    failed = True
    try:
        install_recipe(run, guard, package_path(), recommends=recommends)
        # Later diagnostic commands advance the shared sequence. Keep the
        # native transaction's identity for callers checking its receipt.
        transaction = commands.directory / f'command-{commands.sequence:04d}.txt'
        failed = False
    finally:
        elapsed = time.monotonic() - started
        stop.set()
        if observer is not None:
            observer.join()
        original_returncode = commands.last_returncode
        try:
            # Keep successful measurements too: an intermittent timeout needs
            # a comparison, and later reboots replace the current-boot journal.
            # Reuse the existing private directory and redacted *.txt collector.
            path = commands.directory / 'install-trust-diagnostic.txt'
            with path.open('x') as output, redirect_stdout(output):
                os.fchmod(output.fileno(), 0o600)
                print(json.dumps({'event': 'install-trust-cost',
                                  'installation': 'failed' if failed else 'passed',
                                  'duration_seconds': round(elapsed, 3),
                                  'ticks_per_second': os.sysconf('SC_CLK_TCK'),
                                  'samples': samples}, sort_keys=True), flush=True)
                child_trust_inputs_diagnostic(include_timing=True)
                # Read only; never request another refresh or accept this
                # observation as a successful installation.
                raw = commands.run([
                    '/usr/libexec/oh-no-parent-control-package-activation',
                    'read-child-trust'], timeout=5, check=False, merge_stderr=False)
                if commands.last_returncode == 0:
                    rows = json.loads(raw)
                    expected = Path('/usr/share/oh-no-parent-control/child-extension.trust')
                    expected = {tuple(line.split()) for line in expected.read_text().splitlines()
                                if line.strip() and not line.startswith('#')}
                    present = {tuple(row) for row in rows}
                    require(bool(expected) and present <= expected,
                            'diagnostic-trust-unexpected-record')
                    print(json.dumps({'event': 'install-trust-after-install',
                                      'missing_records': len(expected - present)}), flush=True)
        except Exception:
            # Optional evidence must never change the installation outcome.
            pass
        finally:
            commands.last_returncode = original_returncode
    print('onpc-system: stage=package-install outcome=passed', flush=True)
    return transaction


def restore_previous_debdb():
    """Give the historical installer the original Ubuntu configuration."""
    from native_trust import (BACKEND_CONFIG, BACKEND_RECORD, TRUST_FILE,
                              TRUST_PENDING, validate_backend_record)

    def read_owned(path, limit):
        require(path.resolve() == path, 'previous-package:backend-path')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == 0
                    and not info.st_mode & 0o022 and info.st_size <= limit,
                    'previous-package:backend-owner')
            return stream.read(limit + 1), info

    require(not any(os.path.lexists(path) for path in (TRUST_FILE, TRUST_PENDING)),
            'previous-package:fixture-trust-present')
    raw, receipt = read_owned(Path(BACKEND_RECORD), 300000)
    require(receipt.st_gid == 0 and stat.S_IMODE(receipt.st_mode) == 0o600,
            'previous-package:backend-receipt')
    record = validate_backend_record(json.loads(raw))
    config = Path(BACKEND_CONFIG)
    current, info = read_owned(config, 65536)
    before = bytes.fromhex(record['before_hex'])
    require(record['complete'] and record['os_id'] == 'ubuntu'
            and current == bytes.fromhex(record['after_hex'])
            and record['metadata'] == {'uid': info.st_uid, 'gid': info.st_gid,
                                       'mode': stat.S_IMODE(info.st_mode)},
            'previous-package:backend-substituted')
    if before == current:
        return

    # v1.3 uses its native reboot deferral when it enables the file backend.
    # The live daemon keeps its current configuration until that reboot.
    with tempfile.TemporaryDirectory(dir=config.parent) as directory:
        replacement = Path(directory) / config.name
        with replacement.open('xb') as staged:
            staged.write(before)
            staged.flush()
            os.fchown(staged.fileno(), info.st_uid, info.st_gid)
            os.fchmod(staged.fileno(), stat.S_IMODE(info.st_mode))
            os.fsync(staged.fileno())
        os.replace(replacement, config)


def install_previous(*, original_debdb=False):
    before_install()
    enable_diagnostics()
    previous = PAYLOAD / ('previous-package' + package_path().suffix)
    expected = json.loads((PAYLOAD / 'previous-inputs.json').read_text())
    require(sha(previous) == expected['sha256'], 'previous-package-digest')
    from guest_install_recipe import install as install_recipe
    if original_debdb:
        require(previous.suffix == '.deb' and expected['source'].get('release_name') == 'v1.3',
                'previous-package:original-debdb-release')
        restore_previous_debdb()
    install_recipe(run, guard, previous)
    if previous.suffix == '.rpm':
        # RPMs before v2.1 start this program without requiring it.
        run(['dnf', 'install', '-y', '/usr/bin/dbus-run-session'], timeout=600)
    verify_package_files(previous, category='previous-package')
    (PAYLOAD / 'results').mkdir(mode=0o700, exist_ok=True)
    (PAYLOAD / 'results/previous-install.json').write_text(json.dumps({
        'previous_package_sha256': expected['sha256'], 'payload_verified': True,
        'boot': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
    }))


def upgrade(*, match_activation=False):
    marker = guard()
    enable_diagnostics()
    wait_for_boot()
    before = json.loads((PAYLOAD / 'results/previous-install.json').read_text())
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    require(boot != before['boot'], 'previous-package-reboot-not-observed')
    require(reboot_cleared(),
            'previous-package-reboot-marker-retained')
    package = package_path()
    previous = PAYLOAD / ('previous-package' + package.suffix)
    require(sha(previous) == before['previous_package_sha256'], 'previous-package-digest')
    verify_package_files(previous, category='previous-package')
    old_version = package_identity(previous, installed=True)
    same_version = old_version == package_identity(package)
    before.update(boot_id=boot, package_sha256=marker['package_sha256'],
                  baseline_sha256=marker['baseline_sha256'])
    (PAYLOAD / 'before.json').write_text(json.dumps(before))
    from guest_install_recipe import install as install_recipe
    expected_reboot = True
    activation = Path('/usr/share/oh-no-parent-control/package-activation.json')
    with tempfile.TemporaryDirectory(dir=PAYLOAD / 'private') as directory:
        old_activation = Path(directory) / activation.name
        if match_activation and activation.is_file():
            shutil.copyfile(activation, old_activation)
        install_recipe(run, guard, package)
        verify_package_files(package)
        if match_activation:
            impacts = run(['/usr/libexec/oh-no-parent-control-package-activation', 'changed-impacts',
                           '--old', str(old_activation), '--new', str(activation)]).splitlines()
            expected_reboot = ('reboot' in impacts or
                               Path('/run/oh-no-parent-control-child-trust-reboot').is_file())
    prelease_gate = verify_upgrade_admission_receipt(boot)
    if expected_reboot:
        require(reboot_requested(), 'updated-package-did-not-request-reboot')
    else:
        require(reboot_cleared(), 'updated-package-requested-unexpected-reboot')
    (PAYLOAD / 'results/update-activation.json').write_text(json.dumps({
        'previous_package_sha256': before['previous_package_sha256'],
        'package_sha256': marker['package_sha256'], 'old_package_reboot_observed': True,
        'product_reboot_marker_absent_before_update': True, 'update_requested_reboot': expected_reboot,
        'same_version_reinstall': same_version,
        'prelease_removal_boot_gate': prelease_gate,
    }, sort_keys=True))


def verify_upgrade_admission_receipt(boot):
    """Verify the current integration and retirement of obsolete owned state."""
    guard()
    require(boot == Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'upgrade-integration-boot-changed')
    for name in ('kiosk-confinement.json', 'kiosk-confinement-removing',
                 'legacy-kiosk-policy.json', 'legacy-kiosk-policy'):
        require(not os.path.lexists(KIOSK_CONFINEMENT_STATE.parent / name),
                'upgrade-legacy-state-retained')
    require(not os.path.lexists('/usr/libexec/oh-no-parent-control-kiosk-confinement-integration'),
            'upgrade-retired-helper-retained')
    distribution = 'fedora' if package_path().suffix == '.rpm' else 'ubuntu'
    run(['/usr/libexec/oh-no-parent-control-distro-pam', '--distribution', distribution, 'verify'])
    return 'legacy-integration-retired-current-pam-verified'


def installed_group(path):
    groups = {
        '/usr/share/applications/com.puffyslippers.OhNoParentControl.Parent.desktop':
            'wheel' if package_path().suffix == '.rpm' else 'sudo',
    }
    return grp.getgrnam(groups.get(str(path), 'root')).gr_gid


def activate_broker(*, restart=True):
    # The static Type=dbus broker starts on demand. Use the explicitly allowed
    # public product interface, not an introspection interface its bus policy
    # does not expose. Suppress account labels returned by the read-only method.
    if restart:
        run(['systemctl', 'stop', BROKER])
    run(['busctl', '--system', 'call', 'org.freedesktop.DBus', '/org/freedesktop/DBus',
         'org.freedesktop.DBus', 'StartServiceByName', 'su', BUS, '0'])
    require(run(['systemctl', 'is-active', BROKER]) == 'active', 'dbus-activation')
    run(['busctl', '--system', '--quiet', 'call', BUS,
         '/com/puffyslippers/OhNoParentControl1', BUS, 'ListManagedUsers'])


def verify_reboot_gate(*, auto_start=True):
    # Check the protocol error name, not translated command stderr or a generic
    # failure. A transport failure or successful policy call must fail this check.
    from gi.repository import Gio, GLib
    connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    flags = Gio.DBusCallFlags.NONE if auto_start else Gio.DBusCallFlags.NO_AUTO_START
    try:
        connection.call_sync(BUS, '/com/puffyslippers/OhNoParentControl1', BUS,
            'ListManagedUsers', None, GLib.VariantType.new('(a(uss))'),
            flags, 30000, None)
    except GLib.Error as error:
        require(Gio.DBusError.get_remote_error(error) == BUS + '.Error.RebootRequired',
                'broker-reboot-error')
    else:
        raise GuestError('broker-policy-available-before-reboot')


def wait_for_boot():
    # SSH can be ready while fapolicyd still builds its trust database. Wait
    # for systemd's startup-complete event before exercising D-Bus activation.
    # A degraded boot is terminal too; the assertions below still require each
    # product dependency to be active. Do not restart services or retry tests.
    print('onpc-system: stage=boot-readiness outcome=waiting', flush=True)
    state = commands.run(['systemctl', 'is-system-running', '--wait'],
                         timeout=600, check=False, merge_stderr=False).decode().strip()
    require((commands.last_returncode, state) in {(0, 'running'), (1, 'degraded')},
            'boot-not-complete')
    print(f'onpc-system: stage=boot-readiness outcome=complete state={state}', flush=True)


def unit_properties(unit, *names):
    return parse_properties(run(['systemctl', 'show', unit, '--no-pager',
                                 '--property=' + ','.join(names)], timeout=10),
                            names, category='startup:unit-observation')


def service_outcome(unit):
    # Only systemd states, exit codes and boot-relative times leave the guest.
    result = unit_properties(unit, 'ActiveState', 'Result', 'ExecMainStatus', 'NRestarts',
                             'ExecMainStartTimestampMonotonic', 'ActiveEnterTimestampMonotonic')
    print(json.dumps({'event': 'installed-service-outcome', 'unit': unit, **result},
                     sort_keys=True), file=sys.stderr, flush=True)
    return result


def verify_installed_broker(*, reboot_required):
    first = state = service_outcome(BROKER)
    auto_start = (state['ActiveState'] == 'inactive'
                  and (reboot_required or state['ExecMainStartTimestampMonotonic'] == '0'))
    if state['ActiveState'] == 'activating':
        deadline = time.monotonic() + 180
        while unit_properties(BROKER, 'ActiveState')['ActiveState'] == 'activating':
            require(time.monotonic() < deadline, 'broker-startup-did-not-settle')
            time.sleep(1)
        state = service_outcome(BROKER)
    # The static broker may be idle on a fresh boot, or configuration may
    # have deferred activation for a pending reboot. Give it one public call.
    require(state['Result'] == 'success' and (state['ActiveState'] == 'active' or auto_start),
            'broker-original-startup')
    if reboot_required:
        verify_reboot_gate(auto_start=auto_start)
    else:
        run(['busctl', '--system', '--quiet', '--auto-start=' + ('yes' if auto_start else 'no'),
             'call', BUS, '/com/puffyslippers/OhNoParentControl1', BUS, 'ListManagedUsers'])
    return first


def set_baseline_display_gate(*, enabled):
    """Move the exact baseline override out of systemd's load path for one boot."""
    from baseline_environment import NATIVE_POLICY_FILES, native_policy_files

    guard()
    path = Path(NATIVE_POLICY_FILES[0])
    held = path.with_suffix('.onpc-package-boot')
    source, destination = (held, path) if enabled else (path, held)
    require(not os.path.lexists(destination), 'startup:baseline-display-gate-collision')
    try:
        info = source.lstat()
    except FileNotFoundError:
        raise GuestError('startup:baseline-display-gate-missing') from None
    os_id = 'fedora' if package_path().suffix == '.rpm' else 'ubuntu'
    data, mode, _ = native_policy_files(os_id)[str(path)]
    require(source.resolve(strict=True) == source and stat.S_ISREG(info.st_mode)
            and info.st_uid == info.st_gid == 0 and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == mode and source.read_bytes() == data,
            'startup:foreign-baseline-display-gate')
    # The next boot loads the packaged units. Leave the running GDM alone.
    source.rename(destination)


def verify_package_boot(*, fedora):
    """Observe the package's login gate before a broker call or greeter renewal."""
    from baseline_environment import NATIVE_POLICY_FILES

    gate = FEDORA_POLICY_READY if fedora else POLICY
    units = (POLICY, gate, DISPLAY) if fedora else (POLICY, DISPLAY)
    states = {unit: service_outcome(unit) for unit in units}
    dependencies = unit_properties(DISPLAY, 'DropInPaths', 'Requires', 'After')
    require(NATIVE_POLICY_FILES[0] not in dependencies['DropInPaths'].split(),
            'startup:baseline-display-gate-loaded')
    require(gate in dependencies['Requires'].split() and gate in dependencies['After'].split(),
            'startup:missing-packaged-display-ordering')
    require(all(state['ActiveState'] == 'active' and state['Result'] == 'success'
                and state['NRestarts'] == '0' for state in states.values()), 'startup:first-boot-services')
    policy_ready = int(states[POLICY]['ActiveEnterTimestampMonotonic'])
    gate_ready = int(states[gate]['ActiveEnterTimestampMonotonic'])
    display_started = int(states[DISPLAY]['ExecMainStartTimestampMonotonic'])
    require(0 < policy_ready <= gate_ready <= display_started, 'startup:display-before-policy')
    return states


def installed(*, reboot_required=False, package_boot=False):
    wait_for_boot()
    fedora = package_path().suffix == '.rpm'
    outcomes = verify_package_boot(fedora=fedora) if package_boot else {}
    verify_package_files()
    expectations = json.loads((PAYLOAD / 'installed-files.json').read_text())
    for entry in expectations:
        path = Path(entry['path'])
        info = path.lstat()
        require(info.st_uid == 0, 'installed-owner')
        if entry['kind'] == 'symlink':
            require(path.is_symlink() and os.readlink(path) == entry['target'], 'installed-symlink')
        else:
            require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == entry['mode'], 'installed-mode')
            expected_group = installed_group(path)
            if info.st_gid != expected_group:
                # Package inventory paths are static integration names, not user data.
                print(f'onpc-system: installed-group path={path} gid={info.st_gid}', flush=True)
            require(info.st_gid == expected_group, 'installed-group')
    private = Path('/etc/oh-no-parent-control/config.json').stat()
    require(private.st_uid == 0 and stat.S_IMODE(private.st_mode) == 0o600, 'configuration-permissions')
    rules_before = execution_rule_state() if reboot_required else None
    outcomes[BROKER] = verify_installed_broker(reboot_required=reboot_required)
    units = [BROKER, 'accounts-daemon.service', POLICY, DISPLAY]
    if fedora:
        units.append(FEDORA_POLICY_READY)
    # systemctl emits one state per requested unit. Keep every readiness
    # assertion while paying for a single process/system-bus connection.
    require(run(['systemctl', 'is-active', *units]).splitlines() == ['active'] * len(units),
            'service-ready')
    verify_pam()
    for name in ('child.request-own-access', 'kiosk.request-access'):
        path = Path('/usr/share/polkit-1/actions') / f'tech.puffyslippers.com.ohnoparentcontrol.{name}.policy'
        root = ET.parse(path).getroot()
        require(bool(root.findall('action')), 'polkit-action')
    for path in ('/usr/share/gdm/greeter/wayland-sessions/oh-no-parent-control.desktop',
                 '/usr/share/gnome-session/sessions/oh-no-parent-control.session',
                 '/usr/share/polkit-1/rules.d/00-oh-no-parent-control-session.rules'):
        require(Path(path).is_file(), 'session-or-polkit-registration')
    if reboot_required:
        # Diagnostics-only activation must preserve existing upgrade policy and
        # must not generate policy on a fresh installation before reboot.
        require(execution_rule_state() == rules_before, 'policy-changed-before-reboot')
    else:
        rules = Path('/etc/fapolicyd/rules.d/89-oh-no-parent-control.rules')
        require(rules.is_file() and rules.stat().st_uid == 0, 'generated-execution-rules')
    require(bool(run(['fapolicyd-cli', '--list'])), 'loaded-execution-rules')
    return outcomes


def execution_rule_state():
    state = {}
    for name in ('01-oh-no-parent-control-deny.rules', '89-oh-no-parent-control.rules'):
        path = Path('/etc/fapolicyd/rules.d', name)
        try:
            info = path.lstat()
        except FileNotFoundError:
            state[name] = None
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_uid == 0, 'generated-execution-rules')
            state[name] = (info.st_mode, info.st_uid, info.st_gid, sha(path))
    return state


def activation_state(phase):
    """Read the same-boot activation gate around real graphical entry."""
    guard()
    require(phase in ('installed', 'rebooted'), 'kiosk-activation:phase')
    if phase == 'installed':
        require(reboot_requested(), 'kiosk-activation:reboot-not-requested')
        verify_installed_broker(reboot_required=True)
    else:
        require(reboot_cleared(), 'kiosk-activation:reboot-request-retained')
    return {'phase': phase, 'boot_sha256': sha(Path('/proc/sys/kernel/random/boot_id')),
            'execution_rules': execution_rule_state()}


def prepare_activation_greeter():
    """Renew the product-free greeter after this attempt's installation.

    Never terminate a personal graphical session. This changes neither the
    boot nor the reboot request; the caller checks activation state around it.
    """
    guard()
    original = service_outcome(DISPLAY)
    require(original['ActiveState'] == 'active' and original['Result'] == 'success',
            'kiosk-activation:original-greeter-unhealthy')
    sessions = run(['loginctl', 'list-sessions', '--no-legend', '--no-pager'])
    for line in sessions.splitlines():
        session = line.split()[0]
        properties = run(['loginctl', 'show-session', session, '--property=Class',
                          '--property=Type', '--property=State'])
        values = dict(row.split('=', 1) for row in properties.splitlines())
        require(set(values) == {'Class', 'Type', 'State'} and all(values.values()),
                'kiosk-activation:session-state-unavailable')
        # A signed-out session stays listed until its last process exits;
        # Fedora 45's keyring helper runs for two minutes after sign-in.
        require(values.get('Class') == 'greeter' or values['State'] == 'closing' or
                values.get('Type') not in ('wayland', 'x11'),
                'kiosk-activation:personal-session-active')
    run(['systemctl', 'restart', DISPLAY], timeout=120)
    require(run(['systemctl', 'is-active', DISPLAY]) == 'active',
            'kiosk-activation:greeter-inactive')


def verify_pam():
    fedora = package_path().suffix == '.rpm'
    stacks = (('system-auth', 'system-auth', 'system-auth'),
              ('password-auth', 'password-auth', 'password-auth'),
              ('fingerprint-auth', 'fingerprint-auth', 'fingerprint-auth'),
              ('smartcard-auth', 'smartcard-auth', 'smartcard-auth')) if fedora else (
              ('common-auth', 'common-account', 'common-session'),)
    if fedora:
        run(['authselect', 'check'])
        profile = run(['authselect', 'current', '--raw']).split()
        require(bool(profile) and profile[0] == 'custom/oh-no-parent-control', 'pam-profile')
    for auth, account, session in stacks:
        contents = {name: Path('/etc/pam.d', name).read_text() for name in (auth, account, session)}
        auth_stack = '\n'.join(line for line in contents[auth].splitlines()
                              if line.lstrip().startswith('auth'))
        require('pam_oh_no_parent_control.so' in auth_stack, 'pam-auth')
        account_stack = '\n'.join(line for line in contents[account].splitlines()
                                 if line.lstrip().startswith('account'))
        require('pam_malcontent.so' in account_stack, 'pam-account')
        # The kiosk admission mode legitimately precedes Malcontent. Only the
        # no-argument account callback replaces Malcontent's runtime cap.
        runtime = list(re.finditer(
            r'^account\s+required\s+pam_oh_no_parent_control\.so\s*$', account_stack, re.M))
        malcontent = list(re.finditer(
            r'^account\s+requisite\s+pam_malcontent\.so(?:\s+[^\n]*)?$', account_stack, re.M))
        require(len(runtime) == 1 and len(malcontent) == 1 and
                malcontent[0].start() < runtime[0].start(), 'pam-runtime-cap')
        require('oh-no-parent-control-clear-session-runtime-max' not in contents[session],
                'obsolete-session-runtime-hook')
    require(not Path('/usr/libexec/oh-no-parent-control-clear-session-runtime-max').exists(),
            'obsolete-session-runtime-hook')


def reboot_requested():
    if package_path().suffix == '.rpm':
        path = Path('/run/oh-no-parent-control-reboot-required')
        return path.is_file() and path.read_text().strip() == 'reboot'
    path = Path('/run/reboot-required.pkgs')
    return (Path('/run/reboot-required').is_file() and path.is_file() and
            'oh-no-parent-control' in path.read_text().splitlines())


def reboot_cleared():
    if package_path().suffix == '.rpm':
        return not Path('/run/oh-no-parent-control-reboot-required').exists()
    path = Path('/run/reboot-required.pkgs')
    return not path.exists() or 'oh-no-parent-control' not in path.read_text().splitlines()


def retain_identity_for_redaction(uid):
    """Keep a private pre-mutation identity for collection after deletion/rename."""
    guard()
    import pwd
    account = pwd.getpwuid(uid)
    require(account.pw_uid >= 1000, 'redaction-identity-range')
    directory = PAYLOAD / 'private' / 'redaction-identities'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, _ = tempfile.mkstemp(suffix='.json', dir=directory)
    with os.fdopen(descriptor, 'w') as stream:
        json.dump((account.pw_name, account.pw_gecos, account.pw_dir), stream)


def _audit_denials(raw, *, related_only=False, since=0):
    """Retain denial coordinates, excluding audit command lines and PROCTITLE."""
    rows = []
    for line in raw.decode(errors='replace').splitlines():
        header = re.match(r'(?:node=\S+ )?type=(AVC|USER_AVC) '
                          r'msg=audit\(([0-9.]+):([0-9]+)\):', line)
        if header is None or re.search(r'\bavc:\s+denied\b', line) is None:
            continue
        if float(header[2]) < since:
            continue
        if related_only and not re.search(
                r'oh[-_]no[-_]parent[-_]co|\bonpc[-_]|plasmalogin|plasma[-_]login|'
                r'name="(?:limits\.conf|system\.kdeglobals)"', line, re.I):
            continue
        row = {'type': header[1], 'epoch': header[2], 'serial': header[3],
               'broker_unit': BROKER in line}
        permissions = re.search(r'denied\s+\{([a-zA-Z0-9_\s]+)\}', line)
        if permissions:
            row['permissions'] = permissions[1].split()
        for field in ('pid', 'uid', 'ino', 'dev', 'scontext', 'tcontext', 'tclass', 'permissive'):
            match = re.search(r'\b' + field + r'=([a-zA-Z0-9_:.,-]+)', line)
            if match:
                row[field] = match[1]
        rows.append(row)
    return rows


def access_audit(*, related_only=False, since=0):
    """Read bounded denial coordinates without exporting audit command lines."""
    # Fedora's audit daemon can own AVC evidence not present in the journal.
    # This optional reader neither installs tools nor changes security policy.
    reader = shutil.which('ausearch')
    audit = {'status': 'reader-unavailable', 'denials': []}
    if reader is not None:
        commands = Commands()
        errors = []
        def retain_error(data, stream):
            if stream == 'stderr':
                errors.append(data)
        # The default format retains the record lines and reports an empty
        # search explicitly. Raw output omits that distinction from errors.
        output_format = [] if related_only else ['--raw']
        result = commands.run([reader, '--input-logs', '--start', 'boot',
                               '--message', 'AVC,USER_AVC', *output_format], timeout=30,
                              check=False, merge_stderr=False, on_output=retain_error)
        rows = _audit_denials(result, related_only=related_only, since=since)
        stderr = b''.join(errors)[:4096].decode(errors='replace')
        audit = {'returncode': commands.last_returncode, 'denials': rows[-100:],
                 'truncated': len(rows) > 100,
                 'stderr': stderr}
        if related_only:
            audit['available'] = (commands.last_returncode == 0 or
                                  (commands.last_returncode == 1 and stderr.strip() == '<no matches>'))
            del audit['stderr']
    return audit


def collect_seed_access(output, redacted):
    """Read the missing denial sources only for a failed graphical seed."""
    guard()
    result = Commands().run([
        'journalctl', '--no-pager', '--utc', '-b', '--lines=300',
        '_PID=1', '+', '_SYSTEMD_UNIT=dbus-broker.service', '+',
        '_SYSTEMD_UNIT=dbus.service'], timeout=30, check=False, merge_stderr=False)
    (output / 'graphical-expiry-access-journal.txt').write_text(
        redacted(result.decode(errors='replace')))
    (output / 'graphical-expiry-access-audit.json').write_text(
        redacted(json.dumps(access_audit(), sort_keys=True)))


def collect_kiosk_admission_access(output, redacted):
    """Observe an admission denial without repairing the lock or MAC policy."""
    guard()
    observations = {}
    for name, path in (
            ('runtime', Path('/run')),
            ('lock', Path('/run/oh-no-parent-control-kiosk-admission.lock'))):
        row = {}
        try:
            info = path.lstat()
            row.update(mode=stat.S_IMODE(info.st_mode), regular=stat.S_ISREG(info.st_mode),
                       uid=info.st_uid, gid=info.st_gid, nlink=info.st_nlink,
                       device=info.st_dev, inode=info.st_ino)
        except OSError as error:
            row['stat_errno'] = error.errno
        try:
            label = os.getxattr(path, 'security.selinux', follow_symlinks=False)
            # Only the security context, never a path or arbitrary xattr value.
            label = label.rstrip(b'\0').decode('ascii')
            row['selinux'] = label if re.fullmatch(r'[a-zA-Z0-9_:.,-]{1,256}', label) else 'invalid'
        except OSError as error:
            row['selinux_errno'] = error.errno
        except UnicodeError:
            row['selinux'] = 'invalid'
        observations[name] = row
    try:
        observations['audit'] = access_audit()
    except Exception as error:
        # Optional instrumentation must not lose the original failure logs.
        observations['audit'] = {'status': 'reader-failed', 'error': type(error).__name__}
    (output / 'kiosk-admission-access.json').write_text(
        redacted(json.dumps(observations, sort_keys=True)))


def collect(marker, outcome):
    """Copy only text diagnostics, redacting copies using the existing collector helper."""
    sys.path.insert(0, str(Path(__file__).parent / 'guest'))
    from redact import redact_text
    output = PAYLOAD / 'results'
    output.mkdir(parents=True, exist_ok=True)
    # Account names, home paths and host names are additional PII beyond secrets.
    import pwd
    identities = [(p.pw_name, p.pw_gecos, p.pw_dir) for p in pwd.getpwall() if p.pw_uid >= 1000]
    hostname = Path('/etc/hostname').read_text().strip()
    for source in sorted((PAYLOAD / 'private' / 'redaction-identities').glob('*.json')):
        require(source.is_file() and not source.is_symlink(), 'redaction-identity-file')
        identity = json.loads(source.read_text())
        require(isinstance(identity, list) and len(identity) == 3 and
                all(isinstance(value, str) for value in identity), 'redaction-identity-format')
        identities.append(identity)

    def redacted(contents):
        contents = redact_text(contents, marker['run'])
        for name, full, home in identities:
            for value in (home, full, name):
                if value and value != '/':
                    contents = contents.replace(value, '[Test user]')
        return contents.replace(hostname, '[Test VM]') if hostname else contents

    result = Commands().run(['journalctl', '--no-pager', '--utc', '-b', '-u', BROKER,
                             '-u', 'onpc-test-graphical-expiry-broker.service',
                             '-u', POLICY, '-u', 'gdm.service', '-u', PLASMA_LOGIN, '-u', FEDORA_POLICY_READY,
                             '-u', 'accounts-daemon.service',
                             '-u', 'slapd.service', '-u', 'sssd.service'],
                            timeout=60, check=False, merge_stderr=False)
    (output / 'service-journal.txt').write_text(redacted(result.decode(errors='replace')))
    # Session-expiry diagnostics need the login-manager/desktop failure that
    # can precede a broker outage. Only redacted copies leave the guest.
    result = Commands().run(['journalctl', '--no-pager', '--utc', '-b',
                             '_SYSTEMD_UNIT=gdm.service', '+',
                             '_SYSTEMD_UNIT=plasmalogin.service', '+',
                             '_SYSTEMD_UNIT=systemd-logind.service', '+',
                             '_COMM=gnome-shell'], timeout=60, check=False, merge_stderr=False)
    session_journal = result.decode(errors='replace')
    (output / 'session-journal.txt').write_text(redacted(session_journal))
    if outcome == 'failed' and 'onpc.pam kiosk admission outcome=denied' in session_journal:
        collect_kiosk_admission_access(output, redacted)
    for name in ('prepared', 'prerequisites', 'broker-ready', 'seed-attempt', 'seeded'):
        source = EXPIRY_DIAGNOSTICS / (name + '.json')
        if source.exists():
            require(source.is_file() and not source.is_symlink()
                    and source.stat().st_size <= 65536, 'expiry-diagnostic-file')
            (output / ('graphical-expiry-' + name + '.json')).write_text(
                redacted(source.read_text()))
    if (EXPIRY_DIAGNOSTICS / 'seed-attempt.json').exists():
        collect_seed_access(output, redacted)
    result = Commands().run(['journalctl', '--no-pager', '--utc', '-b',
                             '_SYSTEMD_UNIT=polkit.service', '+',
                             'SYSLOG_IDENTIFIER=polkit-agent-helper-1'],
                            timeout=60, merge_stderr=False)
    (output / 'authentication-journal.txt').write_text(redacted(result.decode(errors='replace')))
    # The product_logs pytest plugin captures one set after each case. The
    # controller transfers it independently before restoring the guest; do not
    # add a second cumulative copy of the same event files here.
    for source in sorted((PAYLOAD / 'private').glob('*/*.txt')):
        require(not source.is_symlink(), 'diagnostic-file-type')
        (output / f'{source.parent.name}-{source.name}').write_text(redacted(source.read_text(errors='replace')))
    collect_native_checkpoints(output, redacted)
    (output / 'result.json').write_text(json.dumps({
        'schema_version': 1, 'test': 'install-smoke', 'outcome': outcome,
        'package_sha256': marker['package_sha256'], 'baseline_sha256': marker['baseline_sha256'],
        'selected_inputs_sha256': marker['selected_inputs_sha256'],
    }, sort_keys=True) + '\n')
    for source in output.glob('*.xml'):
        # Redact decoded values, then let the serializer escape replacements.
        # Redacting serialized XML can insert literal <redacted> tags into
        # tracebacks or miss XML-escaped identity/credential values.
        tree = ET.parse(source)
        for element in tree.iter():
            if element.text is not None:
                element.text = redacted(element.text)
            if element.tail is not None:
                element.tail = redacted(element.tail)
            for name, value in element.attrib.items():
                element.set(name, redacted(value))
        tree.write(source, encoding='utf-8', xml_declaration=True)


def collect_native_checkpoints(output, redacted):
    """Read bounded historical records without reviving their retired producers."""
    names = [f'native-update-{phase}.json' for phase in
             ('intent', 'old', 'retained-intent', 'updated', 'retired', 'loader-drained', 'complete')]
    names += ['required-ancestor.json', 'required-native-refusal.json', 'required-gdm-refusal.json',
              'required-restored.json', 'required-cleanup.json']
    # Literal migration vocabulary: the former writers and their protocols are
    # retired. These names permit evidence collection from an interrupted run.
    steps = ('initial', 'empty-added', 'empty-removed', 'replaced',
             'replacement-restored', 'writable', 'mode-restored', 'foreign-owned',
             'owner-restored', 'unlinked', 'unlinked-restored')
    kinds = ('file', 'directory', 'link', 'vanished', 'empty', 'added')
    ambient = ['prepare-intent', 'prepared', 'source', 'cleanup-intent', 'cleanup']
    ambient += ['created-' + name for name in kinds if name != 'added']
    ambient += ['observed-' + step for step in steps]
    ambient += [prefix + step for step in steps[1:] for prefix in ('intent-', 'changed-')]
    ambient += [prefix + name for name in ('file', 'directory', 'link')
                for prefix in ('saved-', 'replacement-')]
    ambient += ['removing-' + name for name in
                (*kinds, 'file-saved', 'directory-saved', 'link-saved')]
    names += ['retained-ambient-' + name + '.json' for name in ambient]
    names += ['required-history-' + branch + '-' + phase + '.json'
              for branch in ('native', 'config', 'policy', 'privilege')
              for phase in ('intent', 'mutated', 'refusal', 'public-refusal', 'restored', 'complete')]
    manager_phases = ('intent', 'starting', 'owned', 'retention', 'ready',
                      'cleanup', 'restored', 'stopped', 'complete')
    managers = sorted((PAYLOAD / 'private').glob('retained-manager-*.json'))
    require(len(managers) <= 5 * len(manager_phases), 'retained-history:collection-bound')
    for source in managers:
        require(re.fullmatch(r'retained-manager-[a-f0-9]{32}-(' +
                            '|'.join(manager_phases) + r')\.json', source.name),
                'retained-history:collection-name')
    names += [source.name for source in managers]
    for name in names:
        source = PAYLOAD / 'private' / name
        if not source.exists():
            continue
        info = source.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
                info.st_uid == info.st_gid == 0 and stat.S_IMODE(info.st_mode) == 0o600 and
                info.st_size <= 8 * 1024 * 1024, 'native-update:collection-checkpoint')
        contents = source.read_text()
        require(isinstance(json.loads(contents), dict), 'native-update:collection-format')
        (output / source.name).write_text(redacted(contents))


def install_setup(*, kiosk_examples=False):
    marker = guard()
    require(sha(PAYLOAD / 'selected-inputs.json') == marker['selected_inputs_sha256'],
            'selected-inputs-digest')
    install(kiosk_examples=kiosk_examples)


def install_suite():
    """Unconditional suite prerequisite; customer installation tests are separate."""
    marker = guard()
    require(sha(PAYLOAD / 'selected-inputs.json') == marker['selected_inputs_sha256'],
            'selected-inputs-digest')
    install_package()


def verify_setup():
    """Feature fixture setup only; no product-policy or activation assertions."""
    marker = guard()
    require(sha(PAYLOAD / 'selected-inputs.json') == marker['selected_inputs_sha256'],
            'selected-inputs-digest')
    wait_for_boot()
    verify_package()
    before = json.loads((PAYLOAD / 'before.json').read_text())
    require(before['boot_id'] != Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'setup-reboot-required')
    print('onpc-system: stage=feature-setup outcome=passed', flush=True)


def verify_snapshot():
    """Verify installation before publishing a reusable snapshot."""
    guard()
    wait_for_boot()
    verify_package()


def verify_installed():
    """Check the restored app against this attempt's package, without installing."""
    guard()
    installed()
    require(reboot_cleared(), 'snapshot-reboot-required')
    print('onpc-system: stage=snapshot-readiness outcome=passed', flush=True)


def prepare_toggle_session():
    """Prepare one disposable Parent autologin/autostart qualification session."""
    guard()
    installed()
    import pwd
    account = pwd.getpwnam('onpc-parent-jamie')
    home = Path(account.pw_dir)
    info = home.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == account.pw_uid
            and info.st_gid == account.pw_gid, 'toggle-session-home')
    executable = Path('/usr/bin/oh-no-parent-control-parent')
    info = executable.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
            and info.st_mode & 0o111, 'toggle-session-executable')

    directory = home / '.config'
    for path in (directory, directory / 'autostart'):
        try:
            info = path.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == account.pw_uid
                    and info.st_gid == account.pw_gid and not info.st_mode & 0o022,
                    'toggle-session-directory')
        except FileNotFoundError:
            path.mkdir(mode=0o700)
            os.chown(path, account.pw_uid, account.pw_gid)
    target = directory / 'autostart' / 'onpc-toggle-qualification.desktop'
    require(not target.exists() and not target.is_symlink(), 'toggle-session-collision')
    content = ('[Desktop Entry]\nType=Application\n'
               'Name=Parent Toggle Qualification\n'
               'Exec=/usr/bin/oh-no-parent-control-parent\n'
               'NoDisplay=true\nX-GNOME-Autostart-enabled=true\n')
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        os.fchown(stream.fileno(), account.pw_uid, account.pw_gid)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    require(target.read_text() == content, 'toggle-session-autostart-readback')

    object_path = f'/org/freedesktop/Accounts/User{account.pw_uid}'
    run(['busctl', '--system', 'call', 'org.freedesktop.Accounts', object_path,
         'org.freedesktop.Accounts.User', 'SetAutomaticLogin', 'b', 'true'])
    require(run(['busctl', '--system', 'get-property', 'org.freedesktop.Accounts', object_path,
                 'org.freedesktop.Accounts.User', 'AutomaticLogin']) == 'b true',
            'toggle-session-autologin-readback')
    print('onpc-system: stage=toggle-session-prepared outcome=passed', flush=True)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if len(argv) == 2 and argv[0] == 'collect' and argv[1] in {'passed', 'failed', 'installed'}:
            collect(guard(), argv[1])
        elif len(argv) == 2 and argv[0] == 'activation-state':
            print(json.dumps(activation_state(argv[1]), sort_keys=True))
        elif argv == ['prepare-activation-greeter']:
            prepare_activation_greeter()
        elif argv in (['hold-baseline-display-gate'], ['restore-baseline-display-gate']):
            set_baseline_display_gate(enabled=argv[0] == 'restore-baseline-display-gate')
        elif argv == ['install-previous', '--original-debdb']:
            install_previous(original_debdb=True)
        elif argv == ['upgrade', '--match-activation']:
            upgrade(match_activation=True)
        elif argv == ['install-setup', '--kiosk-examples']:
            install_setup(kiosk_examples=True)
        elif argv == ['install', '--kiosk-examples']:
            install(kiosk_examples=True)
        elif argv in (['install', '--fedora-kde'], ['install', '--clean-fedora-kde']):
            install(fedora_kde=True, clean=argv[1] == '--clean-fedora-kde')
        else:
            require(argv in (['guard'], ['before-install'], ['install'],
                             ['install-previous'], ['upgrade'], ['install-setup'],
                             ['verify-setup'], ['install-suite'], ['verify-installed'],
                             ['verify-snapshot'], ['prepare-toggle-session']),
                    'invalid-command')
            {'guard': guard, 'before-install': before_install, 'install': install,
             'install-previous': install_previous, 'upgrade': upgrade,
             'install-setup': install_setup, 'verify-setup': verify_setup,
             'install-suite': install_suite, 'verify-installed': verify_installed,
             'verify-snapshot': verify_snapshot,
             'prepare-toggle-session': prepare_toggle_session}[argv[0]]()
        return 0
    except Exception as error:
        category = str(error) if isinstance(error, (GuestError, CommandError)) else 'unexpected-failure'
        print(f'onpc-system: outcome=failed category={category}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
