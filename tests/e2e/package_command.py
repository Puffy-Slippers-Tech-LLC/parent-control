"""AUTH03/FILE02/FILE06: finite install/upgrade and independent public readback.

The administrator desktop authorizes the operation; the owned test transport
supplies system authority. No password, terminal, or private product probe is used.
"""

import inspect
import json
from pathlib import Path
import re

from private_artifacts import require
import session_control
import sign_in_routes
from watch_activity import operation
from vm_transport import package_operation
from installation_observations import UNRELATED_ARGV, UNRELATED_SCRIPTS, unrelated_observation

BINDING = 'install-staged-package'
ARGV = ('/usr/bin/apt-get', '-o', 'DPkg::Lock::Timeout=120', 'install',
        '--no-install-recommends', '-y',
        '/var/lib/onpc-e2e-assets/package.deb')
COMPLETE = 'PASS: Oh No! Parent Control package configuration completed successfully.'
NOTICE = '*** REBOOT REQUIRED: reboot before using the kiosk session. ***'
LIMIT = 1024 * 1024
OLD_INSTALL = 'install-previous-release'
UPGRADE = 'upgrade-staged-package'
REMOVE = 'remove-current-package'
PURGE = 'purge-current-package'
REINSTALL = 'reinstall-staged-package'
FRESH_INSTALL = 'install-after-purge'
LIFECYCLE = (REMOVE, PURGE, REINSTALL, FRESH_INSTALL)
INSTALLATIONS = (BINDING, REINSTALL, FRESH_INSTALL)
REMOVAL_NOTICE = '*** REBOOT REQUIRED: reboot to finish removing Oh No! Parent Control. ***'
PURGE_COMPLETE = 'oh-no-parent-control: saved-state purge outcome=accepted'
UNRELATED = 'reconfigure-unrelated-libc6'
BINDINGS = (BINDING, OLD_INSTALL, UPGRADE, *LIFECYCLE, UNRELATED)
CATALOGUE = {'install-catalogue-old': ('old', '1.0', None),
             'update-catalogue-new': ('new', '2.0', '1.0'),
             'install-catalogue-new': ('new', '2.0', None),
             'remove-catalogue-new': ('new', '2.0', '2.0'),
             'reinstall-catalogue-new': ('new', '2.0', None)}
# Downloaded desktops on general VMs, installed from local files only.
OFFLINE = {'install-sway': (sign_in_routes.SWAY_PACKAGES, 'sway')}


def guest_catalogue(binding, expected):
    """The finite fixture transaction; retain administrator and replay guards."""
    import hashlib
    import stat
    import subprocess
    label, version, previous = CATALOGUE[binding]
    fedora = session_control.package_format() == 'rpm'
    session_control.require(os.geteuid() == 0, 'catalogue-package-target')
    account = pwd.getpwnam(session_control.ACCOUNTS['parent'])
    session_control.require(account.pw_uid >= 1000 and grp.getgrnam(session_control.administrator_group()).gr_gid
        in os.getgrouplist(account.pw_name, account.pw_gid), 'administrator-authority')
    source = session_control.source_session(session_control.sessions(), account.pw_uid)
    path = Path('/var/lib/onpc-e2e-assets/catalogue-' + label + ('.rpm' if fedora else '.deb'))
    for item in (path, *path.parents):
        info = item.lstat()
        session_control.require(item.resolve() == item and info.st_uid == info.st_gid == 0
            and not info.st_mode & 0o022 and (stat.S_ISDIR(info.st_mode) if item != path else
                stat.S_ISREG(info.st_mode) and info.st_nlink == 1), 'catalogue-package-file')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        def identity(info):
            return tuple(getattr(info, field) for field in (
                'st_dev', 'st_ino', 'st_mode', 'st_uid', 'st_gid', 'st_nlink',
                'st_size', 'st_mtime_ns', 'st_ctime_ns'))
        session_control.require(identity(before) == identity(os.fstat(stream.fileno()))
            == identity(path.lstat()) and digest == expected, 'catalogue-package-digest')
    if previous is None:
        session_control.require(not any(os.path.lexists(item) for item in (
            '/opt/onpc-test-fixtures/Applications/Catalogue',
            '/usr/share/applications/com.puffyslippers.ONPCTest.Update.desktop')),
            'catalogue-package-collision')
    header = subprocess.run((['/usr/bin/rpm', '-qp', '--queryformat',
                              '%{NAME}\n%{EPOCHNUM}:%{VERSION}-%{RELEASE}\n%{ARCH}\n', str(path)] if fedora else
                             ['/usr/bin/dpkg-deb', '-f', str(path), 'Package', 'Version', 'Architecture']),
                            check=True, capture_output=True, timeout=30).stdout.decode().splitlines()
    session_control.require(header == (['onpc-catalogue-fixture', '0:' + version + '-1', 'x86_64'] if fedora else
                                      ['Package: onpc-catalogue-fixture', 'Version: ' + version,
                                       'Architecture: amd64']), 'catalogue-package-header')
    query = subprocess.run((['/usr/bin/rpm', '-q', '--queryformat', '%{VERSION}-%{RELEASE}\n',
                             'onpc-catalogue-fixture'] if fedora else
                            ['/usr/bin/dpkg-query', '-W', '-f=${Status}\\n${Version}\\n',
                             'onpc-catalogue-fixture']), capture_output=True, timeout=30,
                            env={**os.environ, 'LC_ALL': 'C'})
    absent = (query.stdout.decode().splitlines() == ['package onpc-catalogue-fixture is not installed']
              if fedora else not query.stdout)
    session_control.require(query.returncode == 1 and absent if previous is None else
        query.returncode == 0 and query.stdout.decode().splitlines() == (
            [previous + '-1'] if fedora else ['install ok installed', previous]),
        'catalogue-package-phase')
    session_control.require(session_control.source_session(session_control.sessions(), account.pw_uid) == source,
                            'source-changed')
    descriptor = os.open('/var/lib/onpc-e2e-assets/.' + binding + '-used',
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.close(descriptor)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LANG='C.UTF-8',
                      DEBIAN_FRONTEND='noninteractive', TERM='dumb')
    os.dup2(1, 2)
    if fedora:
        argv = (('/usr/bin/dnf', '--quiet', 'remove', '--no-autoremove', '-y', 'onpc-catalogue-fixture')
                if binding == 'remove-catalogue-new' else
                ('/usr/bin/dnf', '--quiet', 'install', '-y', str(path)))
    else:
        argv = ((*ARGV[:3], 'remove', '-y', 'onpc-catalogue-fixture')
                if binding == 'remove-catalogue-new' else (*ARGV[:-1], str(path)))
    os.execv(argv[0], argv)


def guest_offline(binding):
    """The administrator installs verified local packages without an index refresh.

    apt's --no-download also refuses local package paths, so Ubuntu relies on the
    verified manifest; Fedora disables every repository.
    """
    session_control.require(binding in OFFLINE and os.geteuid() == 0, 'package-binding')
    directory, name = OFFLINE[binding]
    account = pwd.getpwnam(session_control.ACCOUNTS['parent'])
    session_control.require(account.pw_uid >= 1000 and grp.getgrnam(session_control.administrator_group()).gr_gid
        in os.getgrouplist(account.pw_name, account.pw_gid), 'administrator-authority')
    source = session_control.source_session(session_control.sessions(), account.pw_uid)
    package_format = session_control.package_format()
    paths = sign_in_routes.offline_packages(directory)
    session_control.require(not sign_in_routes.installed(name), 'offline-desktop-installed')
    session_control.require(session_control.source_session(session_control.sessions(), account.pw_uid) == source,
                            'source-changed')
    # Offline cases stage no product assets; mark the attempt beside the prepared apps.
    descriptor = os.open(str(Path(directory).parent / ('.' + binding + '-used')),
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.close(descriptor)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LANG='C.UTF-8',
                      DEBIAN_FRONTEND='noninteractive', TERM='dumb')
    os.dup2(1, 2)
    argv = (('/usr/bin/dnf', '-y', 'install', '--setopt=install_weak_deps=False', '--disablerepo=*', *paths)
            if package_format == 'rpm' else
            (*ARGV[:3], 'install', '-y', '--no-install-recommends', *paths))
    os.execv(argv[0], argv)


def rpm_scriptlet_output(lines, package, binding):
    """Read the exact product callback, excluding DNF's framing and footer."""
    scriptlet = '%postun' if binding == REMOVE else '%posttrans'
    identity = package['name'] + '-' + package['version'] + '.' + package['architecture']
    label = scriptlet + ' scriptlet: ' + identity
    started, finished = '>>> Running ' + label, '>>> Finished ' + label
    require(lines.count(started) == lines.count(finished) == 1, 'package:scriptlet-output')
    end = lines.index(finished)
    require(lines.index(started) < end and lines[end + 1:end + 2] == ['>>> Scriptlet output:'],
            'package:scriptlet-output')
    output = []
    for line in lines[end + 2:]:
        if not line.startswith('>>> ') or line.startswith((
                '>>> Running ', '>>> Finished ', '>>> Scriptlet output:')):
            break
        output.append(line[4:])
    while output and not output[-1].strip():
        output.pop()
    require(output, 'package:scriptlet-output')
    return output


def guest_phase(binding, packages):
    """Finite native package entry; no private product state or reboot guard."""
    import hashlib
    import re
    import stat
    import subprocess
    from pathlib import Path
    session_control.require(binding in (OLD_INSTALL, UPGRADE), 'package-binding')
    fedora = session_control.package_format() == 'rpm'
    session_control.require(type(packages) is dict and set(packages) == {'previous', 'current'},
                            'package-identities')
    for label in ('previous', 'current'):
        path = str(session_control.package_path(label))
        raw = subprocess.check_output((['/usr/bin/rpm', '-qp', '--queryformat',
            '%{NAME}\n%{EPOCHNUM}:%{VERSION}-%{RELEASE}\n%{ARCH}\n', path] if fedora else
            ['/usr/bin/dpkg-deb', '-f', path, 'Package', 'Version', 'Architecture']), timeout=30).decode()
        item = packages[label]
        session_control.require(item == {'name': 'oh-no-parent-control',
            'architecture': 'x86_64' if fedora else 'amd64',
            'version': item['version'], 'sha256': item['sha256']}
            and raw.splitlines() == ([item['name'], item['version'], item['architecture']] if fedora else
                ['Package: ' + item['name'], 'Version: ' + item['version'],
                 'Architecture: ' + item['architecture']])
            and session_control.package_digest(label) == item['sha256'], 'package-identity')
    if fedora:
        # Use RPM's native EVR order, as the immutable-input builder does.
        # Strict fields keep package header values out of Lua syntax.
        pattern = r'([0-9]+):([A-Za-z0-9][A-Za-z0-9._+~^]*)-([A-Za-z0-9][A-Za-z0-9._+~^]*)'
        versions = [re.fullmatch(pattern, packages[label]['version']) for label in ('current', 'previous')]
        session_control.require(all(versions), 'package-version')
        newer = False
        for current, previous in zip(versions[0].groups(), versions[1].groups()):
            result = subprocess.check_output(['/usr/bin/rpm', '--eval',
                '%{lua:print(rpm.vercmp("' + current + '","' + previous + '"))}'], timeout=30).strip()
            session_control.require(result in (b'-1', b'0', b'1'), 'package-version')
            if result != b'0':
                newer = result == b'1'
                break
        session_control.require(newer, 'package-version-order')
    else:
        subprocess.run(['/usr/bin/dpkg', '--compare-versions', packages['current']['version'],
                        'gt', packages['previous']['version']], check=True, timeout=30)
    query = subprocess.run((['/usr/bin/rpm', '-q', '--queryformat',
        '%{NAME}\n%{EPOCHNUM}:%{VERSION}-%{RELEASE}\n%{ARCH}\n', 'oh-no-parent-control'] if fedora else
        ['/usr/bin/dpkg-query', '-W', '-f=${Status}\n${Version}\n', 'oh-no-parent-control']),
        capture_output=True, timeout=30, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
    boot = hashlib.sha256(Path('/proc/sys/kernel/random/boot_id').read_bytes()).hexdigest()
    if binding == OLD_INSTALL:
        session_control.require(query.returncode == 1 and (query.stdout.decode().splitlines() ==
            ['package oh-no-parent-control is not installed'] if fedora else not query.stdout), 'package-phase')
    else:
        session_control.require(query.returncode == 0 and query.stdout.decode().splitlines() ==
            ([packages['previous']['name'], packages['previous']['version'], packages['previous']['architecture']]
             if fedora else ['install ok installed', packages['previous']['version']]), 'package-phase')
        marker = Path('/var/lib/onpc-e2e-assets/.previous-install-used')
        info = marker.lstat()
        session_control.require(marker.resolve() == marker and info.st_uid == 0
            and stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_mode & 0o7777 == 0o600,
            'package-activation-reboot')
        previous_boot = marker.read_text()
        session_control.require(re.fullmatch('[0-9a-f]{64}', previous_boot)
            and previous_boot != boot, 'package-activation-reboot')
    return boot


def guest_read(packages):
    """Public installed identity and engineering preservation, never product internals."""
    import hashlib
    import os
    import pwd
    import subprocess
    from pathlib import Path
    from account_language_guest import AccountsAPI, accounts, system_locale
    api = AccountsAPI()
    values = {}
    users = accounts()
    for account in users:
        name = account.pw_name
        _, language = api.resolve(account)
        values[str(account.pw_uid)] = {'identity': list(account), 'groups': os.getgrouplist(name, account.pw_gid),
                        'language': language}
    session_control.require(accounts() == users,
                            'package-accounts-changed')
    files = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest()
             for name in ('/etc/hostname', '/etc/machine-id')}
    # Some supported baselines have no static MOTD. Preserve that absence too:
    # creation/removal must differ from the entry, and other read errors refuse.
    try:
        files['/etc/motd'] = hashlib.sha256(Path('/etc/motd').read_bytes()).hexdigest()
    except FileNotFoundError:
        files['/etc/motd'] = None
    fedora = session_control.package_format() == 'rpm'
    query = subprocess.run((['/usr/bin/rpm', '-q', '--queryformat',
                            '%{NAME}\n%{EPOCHNUM}:%{VERSION}-%{RELEASE}\n%{ARCH}\n', 'oh-no-parent-control']
                           if fedora else ['/usr/bin/dpkg-query', '-W', '-f=${Status}\n${Version}\n',
                                           'oh-no-parent-control']), capture_output=True, timeout=30,
                           env={**os.environ, 'LC_ALL': 'C'})
    session_control.require(query.returncode in (0, 1), 'package-query')
    lines = query.stdout.decode().splitlines()
    retained_configuration = (not fedora and query.returncode == 0 and len(lines) == 2
                              and lines[0] == 'deinstall ok config-files')
    session_control.require(retained_configuration or (query.returncode == 1 and (lines == [
        'package oh-no-parent-control is not installed'] if fedora else not lines)) or
        (query.returncode == 0 and len(lines) == (3 if fedora else 2) and lines[0] == (
            'oh-no-parent-control' if fedora else 'install ok installed')
            and (not fedora or lines[2] == 'x86_64')), 'package-query')
    source = session_control.source_session(session_control.sessions(),
        pwd.getpwnam(session_control.ACCOUNTS['parent']).pw_uid)
    return {'version': lines[1] if query.returncode == 0 and not retained_configuration else None,
        'boot': hashlib.sha256(Path('/proc/sys/kernel/random/boot_id').read_bytes()).hexdigest(),
        'preserved': {'accounts': values, 'system_locale': system_locale(), 'files': files,
                      'observer_locale': {key: value for key, value in os.environ.items()
                          if key in ('LANG', 'LANGUAGE') or key.startswith('LC_')}},
        'session': source, 'packages': {label: session_control.package_digest(label)
                                      for label in packages}}


def guest_lifecycle_phase(binding, packages):
    """Recheck the public native package phase immediately before consuming input."""
    import subprocess
    session_control.require(binding in LIFECYCLE and type(packages) is dict
                            and set(packages) == {'current'}, 'package-identities')
    item = packages['current']
    session_control.require(item['name'] == 'oh-no-parent-control'
                            and session_control.package_digest() == item['sha256'], 'package-identity')
    if session_control.package_format() == 'rpm':
        query = subprocess.run(['/usr/bin/rpm', '-q', '--queryformat',
            '%{NAME}\n%{EPOCHNUM}:%{VERSION}-%{RELEASE}\n%{ARCH}\n', 'oh-no-parent-control'],
            capture_output=True, timeout=30, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
        installed = query.returncode == 0 and query.stdout.decode().splitlines() == [
            item['name'], item['version'], item['architecture']]
        absent = query.returncode == 1 and query.stdout.decode().splitlines() == [
            'package oh-no-parent-control is not installed']
    else:
        query = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f=${Status}\n${Version}\n',
                                'oh-no-parent-control'], capture_output=True, timeout=30)
        lines = query.stdout.decode().splitlines()
        installed = query.returncode == 0 and lines == ['install ok installed', item['version']]
        absent = (query.returncode == 1 and not lines) or (
            query.returncode == 0 and lines == ['deinstall ok config-files', item['version']])
    session_control.require(installed if binding in (REMOVE, PURGE) else absent, 'package-phase')


def guest_submit(binding, expected, packages=None):
    """Executed under vm_transport's guest marker guard; consume before exec."""
    import os
    import grp
    import pwd
    if binding in CATALOGUE:
        return guest_catalogue(binding, expected)
    if binding in OFFLINE:
        return guest_offline(binding)
    session_control.require(binding in BINDINGS and os.geteuid() == 0, 'package-binding')
    account = pwd.getpwnam(session_control.ACCOUNTS['parent'])
    session_control.require(account.pw_uid >= 1000 and grp.getgrnam(session_control.administrator_group()).gr_gid
        in os.getgrouplist(account.pw_name, account.pw_gid), 'administrator-authority')
    source = session_control.source_session(session_control.sessions(), account.pw_uid)
    label = 'previous' if binding == OLD_INSTALL else 'current'
    if binding == UNRELATED:
        session_control.require(type(packages) is dict and set(packages) == {'current', 'unrelated'}
                                and type(packages['unrelated']) is dict, 'package-identities')
        actual = unrelated_observation(packages['unrelated'], entry=True)['package']['sha256']
    else:
        actual = (session_control.package_digest() if binding in (BINDING, *LIFECYCLE)
                  else session_control.package_digest(label))
    session_control.require(actual == expected, 'package-changed')
    boot = guest_phase(binding, packages) if binding in (OLD_INSTALL, UPGRADE) else None
    if binding in LIFECYCLE:
        guest_lifecycle_phase(binding, packages)
    if binding == UNRELATED:
        item = packages['current']
        query = guest_read({'current': item})
        session_control.require(query['version'] == item['version']
            and query['packages']['current'] == item['sha256'], 'package:product-identity')
    session_control.require(session_control.source_session(
        session_control.sessions(), account.pw_uid) == source, 'source-changed')
    if session_control.package_format() == 'rpm':
        session_control.require(binding in (BINDING, OLD_INSTALL, UPGRADE, *LIFECYCLE), 'package-binding')
        argv = (('/usr/bin/dnf', '--quiet', 'remove', '--no-autoremove', '-y', 'oh-no-parent-control')
                if binding == REMOVE else
                ('/usr/bin/dnf', '--quiet', 'install', '-y', str(session_control.package_path(label))))
    else:
        argv = (('/usr/bin/apt-get', '-o', 'DPkg::Lock::Timeout=120', 'remove', '-y',
                 'oh-no-parent-control') if binding == REMOVE else
                (*ARGV[:-1], '/var/lib/onpc-e2e-assets/previous/package.deb') if binding == OLD_INSTALL else ARGV)
    if binding == PURGE:
        argv = ('/usr/bin/oh-no-parent-control-purge', '--yes')
    if binding == UNRELATED:
        argv = UNRELATED_ARGV
    # FIX04 owns this root-only parent. An uncertain exec leaves the marker in
    # place, and another controller object cannot replay it in this attempt.
    marker = {BINDING: '.package-install-used', OLD_INSTALL: '.previous-install-used',
              UPGRADE: '.package-upgrade-used', REMOVE: '.package-remove-used',
              PURGE: '.package-purge-used', REINSTALL: '.package-reinstall-used',
              FRESH_INSTALL: '.package-fresh-install-used',
              UNRELATED: '.package-unrelated-reconfigure-used'}[binding]
    fd = os.open('/var/lib/onpc-e2e-assets/' + marker,
                 os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    if boot is not None:
        os.write(fd, boot.encode())
        os.fsync(fd)
    os.close(fd)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LANG='C.UTF-8',
                      DEBIAN_FRONTEND='noninteractive', TERM='dumb')
    # Retain stdout/stderr ordering in the guarded command's private transcript.
    os.dup2(1, 2)
    os.execv(argv[0], argv)


def guest_source(*, read=False):
    # Freeze both maintained leaves in this submission; no guest import path.
    return ("import types, sys\n"
            "session_control = types.ModuleType('session_control')\n"
            "sys.modules['session_control'] = session_control\n"
            "exec(" + repr(Path(session_control.__file__).read_text()) +
            ", session_control.__dict__)\n" +
            "sign_in_routes = types.ModuleType('sign_in_routes')\n"
            "sys.modules['sign_in_routes'] = sign_in_routes\n"
            "exec(" + repr(Path(sign_in_routes.__file__).read_text()) +
            ", sign_in_routes.__dict__)\n" +
            "account_language_guest = types.ModuleType('account_language_guest')\n"
            "sys.modules['account_language_guest'] = account_language_guest\n"
            "exec(" + repr(Path(__file__).with_name('account_language_guest.py').read_text()) +
            ", account_language_guest.__dict__)\n" +
            'import os, grp, pwd\n' +
            'BINDING = ' + repr(BINDING) + '\nARGV = ' + repr(ARGV) + '\n' +
            'OLD_INSTALL = ' + repr(OLD_INSTALL) + '\nUPGRADE = ' + repr(UPGRADE) + '\n' +
            'BINDINGS = ' + repr(BINDINGS) + '\n' +
            'CATALOGUE = ' + repr(CATALOGUE) + '\nfrom pathlib import Path\n' +
            'OFFLINE = ' + repr(OFFLINE) + '\n' +
            'LIFECYCLE = ' + repr(LIFECYCLE) + '\nREMOVE = ' + repr(REMOVE) + '\n' +
            'PURGE = ' + repr(PURGE) + '\nREINSTALL = ' + repr(REINSTALL) + '\n' +
            'FRESH_INSTALL = ' + repr(FRESH_INSTALL) + '\n' +
            'UNRELATED = ' + repr(UNRELATED) + '\n' +
            'UNRELATED_SCRIPTS = ' + repr(UNRELATED_SCRIPTS) + '\n' +
            'UNRELATED_ARGV = ' + repr(UNRELATED_ARGV) + '\n' +
            inspect.getsource(unrelated_observation) +
            inspect.getsource(guest_phase) + inspect.getsource(guest_read) + inspect.getsource(guest_lifecycle_phase) +
            inspect.getsource(guest_catalogue) + inspect.getsource(guest_offline) +
            inspect.getsource(guest_submit) +
            '\nimport sys, json\n' + (
                'print(json.dumps(guest_read(json.loads(sys.argv[1])), sort_keys=True))\n' if read else
                'guest_submit(sys.argv[1], sys.argv[2], json.loads(sys.argv[3]) if len(sys.argv) == 4 else None)\n')).encode()


class PackageCommand:
    def __init__(self, transport, verified):
        self.transport, self.verified = transport, verified
        self.identity = dict(transport.config)
        self.attempted = False
        self.receipt = None
        self.binding = None
        self.entry = None
        # Transport belongs to one attempt. A second controller cannot replay
        # an uncertain submission before it reaches the exclusive guest marker.
        if not hasattr(transport, 'package_attempts'):
            transport.package_attempts = set()

    def validate_fixture(self, binding):
        require(binding in CATALOGUE, 'package:unregistered-command')
        require(self.transport.config == self.identity, 'package:wrong-attempt')
        require(not self.attempted and binding not in self.transport.package_attempts, 'package:replay')
        self.verified.recheck()
        label, version, _previous = CATALOGUE[binding]
        fedora = 'package.rpm' in self.verified.asset_files
        key = 'catalogue-' + label + ('.rpm' if fedora else '.deb')
        require(('package.rpm' if fedora else 'package.deb') in self.verified.asset_files
                and key in self.verified.asset_files,
                'package:catalogue-input-required')
        from build_test_artifacts import package_identity
        expected = {'name': 'onpc-catalogue-fixture', 'version': '0:' + version + '-1' if fedora else version,
                    'architecture': 'x86_64' if fedora else 'amd64',
                    'sha256': self.verified.asset_files[key]}
        require(package_identity(self.verified.assets / key) == expected, 'package:wrong-artifact')
        return expected

    def submit_fixture(self, binding):
        item = self.validate_fixture(binding)
        with operation('Changing the catalogue fixture while preserving the parent editor'):
            context = session_control.observe(self.transport, 'parent-command-context')
            require(context['package_sha256'] == self.verified.inputs['package_sha256'],
                    'package:wrong-artifact')
            self.validate_fixture(binding)
            self._submit_transaction(binding, [binding, item['sha256']])
        return {'submitted': True}

    def read_fixture_result(self):
        require(self.transport.config == self.identity and self.receipt is not None
                and self.binding in CATALOGUE, 'package:missing-result')
        self.transport.guard(self.identity)
        self.verified.recheck()
        raw, status = self.receipt
        require(type(raw) is bytes and 0 < len(raw) <= LIMIT, 'package:output-bound')
        require(type(status) is int and status == 0, 'package:command-failed')
        version = CATALOGUE[self.binding][1]
        fedora = 'package.rpm' in self.verified.asset_files
        result = self.transport.call((['/usr/bin/rpm', '-q', '--queryformat', '%{VERSION}-%{RELEASE}\n',
                                       'onpc-catalogue-fixture'] if fedora else
                                      ['/usr/bin/dpkg-query', '-W', '-f=${Status}\\n${Version}\\n',
                                       'onpc-catalogue-fixture']), timeout=30, check=False)
        if self.binding == 'remove-catalogue-new':
            absent = (result.decode().splitlines() == ['package onpc-catalogue-fixture is not installed']
                      if fedora else not result)
            require(self.transport.commands.last_returncode == 1 and absent,
                    'package:removed-fixture')
            return {'operation': self.binding, 'outcome': 'passed', 'removed': True}
        require(self.transport.commands.last_returncode == 0, 'package:installed-version')
        require(result.decode().splitlines() == ([version + '-1'] if fedora else ['install ok installed', version]),
                'package:installed-version')
        return {'operation': self.binding, 'outcome': 'passed', 'version': version}

    def submit_offline(self, binding):
        require(binding in OFFLINE and self.transport.config == self.identity,
                'package:unregistered-command')
        require(not self.attempted and binding not in self.transport.package_attempts, 'package:replay')
        with operation('Installing a downloaded desktop from its local packages'):
            # The guest checks the administrator and the parent's desktop itself;
            # the product package plays no part in this install.
            self._submit_transaction(binding, [binding, 'local'])
        return {'submitted': True}

    def read_offline_result(self):
        require(self.transport.config == self.identity and self.receipt is not None
                and self.binding in OFFLINE, 'package:missing-result')
        self.transport.guard(self.identity)
        raw, status = self.receipt
        require(type(raw) is bytes and 0 < len(raw) <= LIMIT, 'package:output-bound')
        require(type(status) is int and status == 0, 'package:command-failed')
        name = OFFLINE[self.binding][1]
        self.transport.call(['/usr/bin/test', '-f', sign_in_routes.session_file(name)],
                            timeout=30, check=False)
        require(self.transport.commands.last_returncode == 0, 'package:offline-desktop-missing')
        return {'operation': self.binding, 'outcome': 'passed', 'installed': name}

    def validate_input(self, binding, digest, identity, *, unrelated=None):
        require(binding in BINDINGS, 'package:unregistered-command')
        require(identity == self.identity == self.transport.config, 'package:wrong-attempt')
        require(not self.attempted and binding not in self.transport.package_attempts, 'package:replay')
        self.verified.recheck()
        if binding in (OLD_INSTALL, UPGRADE):
            require(self.verified.upgrade_inputs is not None, 'package:upgrade-inputs-required')
        if binding in LIFECYCLE:
            require(self.verified.upgrade_inputs is None, 'package:lifecycle-current-only')
        if binding == UNRELATED:
            require(type(unrelated) is dict, 'package:unrelated-input-required')
            expected = unrelated.get('sha256')
        else:
            expected = (self.verified.inputs['package_sha256'] if binding in (BINDING, *LIFECYCLE) else
                        self.verified.upgrade_inputs['packages'][
                            'previous' if binding == OLD_INSTALL else 'current']['sha256'])
        require(type(digest) is str and re.fullmatch('[0-9a-f]{64}', digest)
                and digest == expected, 'package:wrong-artifact')

    def submit(self, binding, digest, identity, *, unrelated=None):
        self.validate_input(binding, digest, identity, unrelated=unrelated)
        with operation('Installing the verified package as the authorized administrator'):
            context = session_control.observe(self.transport, 'parent-command-context')
            require(context['package_sha256'] == self.verified.inputs['package_sha256'], 'package:wrong-artifact')
            self.validate_input(binding, digest, identity, unrelated=unrelated)
            arguments = [binding, digest]
            if binding in (OLD_INSTALL, UPGRADE):
                packages = self.verified.upgrade_inputs['packages']
                arguments.append(json.dumps(packages, sort_keys=True))
                self.entry = self._read_identity(packages)
                require(self.entry['version'] == (None if binding == OLD_INSTALL else
                        packages['previous']['version']), 'package:wrong-phase')
            elif binding in LIFECYCLE:
                packages = self.package_identities()
                arguments.append(json.dumps(packages, sort_keys=True))
                self.entry = self._read_identity(packages)
                require(self.entry['version'] == (packages['current']['version']
                        if binding in (REMOVE, PURGE) else None), 'package:wrong-phase')
            elif binding == UNRELATED:
                packages = self.package_identities()
                self.entry = self._read_identity(packages)
                require(self.entry['version'] == packages['current']['version'],
                        'package:wrong-phase')
                self.read_unrelated(unrelated, entry=True)
                arguments.append(json.dumps({**packages, 'unrelated': unrelated}, sort_keys=True))
            self._submit_transaction(binding, arguments)
        return {'submitted': True}

    def _submit_transaction(self, binding, arguments):
        """Consume once before guarded execution; callers own preflight and results."""
        self.attempted = True  # Even transport failure is uncertain input.
        self.binding = binding
        self.transport.package_attempts.add(binding)
        received = 0

        def bound(chunk):
            nonlocal received
            received += len(chunk)
            require(received <= LIMIT, 'package:output-bound')

        with package_operation(self.transport, 'Guest package transaction: ' + binding,
                               lease=getattr(self.verified, 'lease', None)):
            self.transport.guard(self.identity)
            self.verified.recheck()
            raw = self.transport.call(['/usr/bin/python3', '-I', '-', *arguments],
                input=guest_source(), timeout=660, check=False, on_output=bound)
        self.receipt = (raw, self.transport.commands.last_returncode)

    def read_unrelated(self, expected=None, *, entry=False):
        """Independent public distribution read through the same guarded transport."""
        require(self.transport.config == self.identity, 'package:wrong-attempt')
        self.transport.guard(self.identity)
        self.verified.recheck()
        source = guest_source().rsplit(b'\nimport sys, json\n', 1)[0]
        source += ('\nimport json, sys\nprint(json.dumps(unrelated_observation(json.loads(sys.argv[1]), entry=' +
                   repr(entry) + '), sort_keys=True))\n').encode()
        with operation('Verifying the unrelated Ubuntu package and its independent system reboot request'):
            raw = self.transport.call(['/usr/bin/python3', '-I', '-', json.dumps(expected, sort_keys=True)],
                                      input=source, timeout=90)
        self.transport.guard(self.identity)
        self.verified.recheck()
        require(type(raw) is bytes and 0 < len(raw) <= 65536, 'package:unrelated-bound')
        value = json.loads(raw)
        package = value.get('package') if type(value) is dict else None
        require(type(value) is dict and set(value) == {'package', 'integration_verified',
            'system_reboot_required', 'request_packages', 'message', 'product_request_absent'}
            and raw == (json.dumps(value, sort_keys=True) + '\n').encode()
            and type(package) is dict and set(package) == {
                'name', 'version', 'architecture', 'sha256', 'filename', 'origin', 'source', 'scripts'}
            and (package['name'], package['architecture'], package['origin'], package['source'])
                == ('libc6', 'amd64', 'Ubuntu', 'glibc')
            and type(package['scripts']) is dict and set(package['scripts']) == set(UNRELATED_SCRIPTS)
            and all(type(item) is str and re.fullmatch('[0-9a-f]{64}', item)
                    for item in (package['sha256'], *package['scripts'].values()))
            and type(package['version']) is str and re.fullmatch(r'[0-9][0-9A-Za-z.+:~\-]{0,127}', package['version'])
            and type(package['filename']) is str and re.fullmatch(
                r'pool/main/g/glibc/libc6_[0-9A-Za-z.+:~\-]{1,128}_amd64\.deb', package['filename'])
            and (expected is None or package == expected) and value['integration_verified'] is True
            and value['product_request_absent'] is True
            and value['system_reboot_required'] is (not entry)
            and type(value['request_packages']) is list
            and all(type(item) is str and re.fullmatch('[a-z0-9][a-z0-9+.-]{0,127}', item)
                    for item in value['request_packages'])
            and (value['request_packages'] == [] and value['message'] is None if entry else
                 'libc6' in value['request_packages'] and 'oh-no-parent-control' not in value['request_packages']
                 and value['message'] == '*** System restart required ***'), 'package:unrelated-schema')
        return value

    def read_identity(self):
        return self._read_identity()

    def _read_identity(self, packages=None):
        require(self.transport.config == self.identity, 'package:wrong-attempt')
        self.transport.guard(self.identity)
        self.verified.recheck()
        if packages is None:
            packages = self.package_identities()
        with operation('Reading installed package version, immutable inputs and preserved account languages'):
            raw = self.transport.call(['/usr/bin/python3', '-I', '-', json.dumps(packages, sort_keys=True)],
                input=guest_source(read=True), timeout=90)
        self.transport.guard(self.identity)
        self.verified.recheck()
        require(type(raw) is bytes and 0 < len(raw) <= 65536, 'package:identity-bound')
        value = json.loads(raw)
        require(type(value) is dict and set(value) == {'version', 'boot', 'preserved', 'session', 'packages'}
            and raw == (json.dumps(value, sort_keys=True) + '\n').encode()
            and type(value['boot']) is str and re.fullmatch('[0-9a-f]{64}', value['boot'])
            and value['packages'] == {label: item['sha256'] for label, item in packages.items()}
            and type(value['preserved']) is dict and type(value['session']) is str,
            'package:identity-schema')
        return value

    def package_identities(self):
        """Bind either the historical pair or the sole verified current package."""
        self.verified.recheck()
        if self.verified.upgrade_inputs is not None:
            return self.verified.upgrade_inputs['packages']
        from build_test_artifacts import package_identity
        from provenance import package_filename
        filename = package_filename(self.verified.asset_files)
        current = package_identity(self.verified.assets / filename)
        require(current['name'] == 'oh-no-parent-control' and current['architecture'] == (
                'x86_64' if filename == 'package.rpm' else 'amd64')
                and current['sha256'] == self.verified.inputs['package_sha256'],
                'package:current-identity')
        self.verified.recheck()
        return {'current': current}

    def read_result(self, *, include_identity=False):
        """Read completion at a later checkpoint and share the fresh identity witness."""
        require(self.transport.config == self.identity and self.receipt is not None,
                'package:missing-result')
        self.transport.guard(self.identity)
        self.verified.recheck()
        raw, status = self.receipt
        require(type(raw) is bytes and 0 < len(raw) <= LIMIT, 'package:output-bound')
        require(type(status) is int and status == 0, 'package:command-failed')
        text = raw.decode('utf-8', errors='strict')
        text = re.sub(r'\x1b\[[0-9;]*m', '', text)
        lines = text.splitlines()
        if self.binding == UNRELATED:
            # The later independent system read proves the genuine reboot request.
            completion = [line for line in lines if re.fullmatch(
                r'Processing triggers for systemd \([0-9][^()\s]{0,127}\) \.\.\.', line)]
            require(len(completion) == 1 and COMPLETE not in lines and NOTICE not in lines,
                    'package:unrelated-completion')
            result = {'operation': self.binding, 'outcome': 'passed', 'exit_status': status,
                      'interface': 'SSH stdout/stderr', 'completion': completion[0], 'notice': None}
            return (result, self.read_identity()) if include_identity else result
        rpm = 'package.rpm' in self.verified.asset_files
        label = 'previous' if self.binding == OLD_INSTALL else 'current'
        removing = self.binding in (REMOVE, PURGE)
        check_version = include_identity or removing or self.binding in LIFECYCLE or rpm
        packages = self.package_identities() if check_version else None
        if rpm and self.binding != PURGE:
            lines = rpm_scriptlet_output(lines, packages[label], self.binding)
        if removing:
            require((lines[-1] == REMOVAL_NOTICE if self.binding == REMOVE else
                    REMOVAL_NOTICE in lines and PURGE_COMPLETE in lines), 'package:completion-notice')
        else:
            no_restart_notice = (self.binding == UPGRADE and self.verified.upgrade_inputs is not None
                                 and self.verified.upgrade_inputs.get('activation') in (
                                     'none', 'process-restart', 'session-renewal'))
            require(COMPLETE in lines and (lines[-1] == COMPLETE and NOTICE not in lines
                    if no_restart_notice else lines[-1] == NOTICE if self.binding != OLD_INSTALL else
                    lines[-1] in (COMPLETE, NOTICE)), 'package:completion-notice')
        if check_version:
            identity = self._read_identity(packages)
            require(identity['version'] == (None if removing else packages[label]['version']),
                    'package:installed-version')
        # Retain actual matched public lines, never arbitrary package diagnostics.
        result = {'operation': self.binding, 'outcome': 'passed', 'exit_status': status,
                  'interface': 'SSH stdout/stderr', 'completion': (PURGE_COMPLETE if self.binding == PURGE
                      else None if removing else lines[lines.index(COMPLETE)]),
                  'notice': REMOVAL_NOTICE if removing else NOTICE if lines[-1] == NOTICE else None}
        return (result, identity) if include_identity else result
