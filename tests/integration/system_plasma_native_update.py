"""Signed native Plasma updates and the installed integration's RPM refresh on Fedora KDE.

Each controlled update repacks the installed `plasma-workspace` with only its
locker PAM files changed, so RPM and DNF run a real signed transaction. The
guest lease restores the native package, signing key and accounts.
"""

from contextlib import contextmanager
import ctypes
from itertools import count
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import tempfile

import rpm

import system_guest as guest
from system_assertions import accepted, call, validation_stage
from system_enforcement import sign_out
from system_entry_ordering import helper_steps, journal_cursor, journal_lines
from system_entry_retry import desktop_session
from system_first_configure import configure_fault, interrupted_install
from system_removal import (PLASMALOGIN_MARKER, PLASMALOGIN_SUSPENSION, plasmalogin_admits, removal_command,
                            verify_locker_wrappers)
from system_saved_time_lock import temporary_password
from system_sddm_station import session_control
from system_session_expiry import NON_GDM_DENIAL, PAM_PERM_DENIED, identities, pam_password_status


PACKAGE = 'plasma-workspace'
SIGNER = 'Oh No Parent Control native update test'
PAM = Path('/etc/pam.d')
NATIVE_COPIES = Path('/etc/oh-no-parent-control')
PACKAGED_LOCKERS = ('kde', 'kde-fingerprint', 'kde-smartcard')  # The locker services `plasma-workspace` ships.
CHANGE = b'# Controlled native update\n'
LOCAL_EDIT = b'# Local administrator edit\n'
DAILY_MINUTES = 600
# `rpmbuild` also passes these flags from RPM's public headers, which Python does not name.
SPEC_NOFINALIZE = 1 << 4
MAKE_BUILD_DIRECTORY = 1 << 23
BUILD_MACROS = {
    '_binary_payload': 'w1.gzdio', '_build_id_links': 'none', '__os_install_post': '%{nil}',
    '__check_files': '%{nil}', 'debug_package': '%{nil}'}
FILE_FLAGS = ((rpm.RPMFILE_GHOST, '%ghost'), (rpm.RPMFILE_DOC, '%doc'), (rpm.RPMFILE_LICENSE, '%license'))
RELATIONS = (('Provides', 'providenevrs'), ('Requires', 'requirenevrs'), ('Obsoletes', 'obsoletenevrs'),
             ('Conflicts', 'conflictnevrs'))


def require(condition, reason):
    guest.require(condition, 'plasma-native-update:' + reason)


def installed_header():
    headers = list(rpm.TransactionSet().dbMatch('name', PACKAGE))
    require(len(headers) == 1, 'ambiguous-native-package')
    return headers[0]


def literal(text):
    return text.replace('%', '%%')


def file_entry(path, mode, user, group, flags, language):
    words = ['%attr(' + ('-' if stat.S_ISLNK(mode) else format(stat.S_IMODE(mode), '04o')) + f', {user}, {group})']
    if flags & rpm.RPMFILE_CONFIG:
        words.append('%config(noreplace)' if flags & rpm.RPMFILE_NOREPLACE else '%config')
    words.extend(word for flag, word in FILE_FLAGS if flags & flag)
    if language:
        words.append(f'%lang({language})')
    if stat.S_ISDIR(mode):
        words.append('%dir')
    return ' '.join((*words, f'"{literal(path)}"'))


def write_spec(top, header, release, contents):
    """Describe the installed package again, with `contents` replacing or dropping PAM files."""
    require(not any(header['filecaps'] or ()) and header['postinprog'] == ['/bin/sh'] and
            not any(header[name] for name in ('prein', 'preun', 'postun', 'pretrans', 'posttrans')),
            'unsupported-native-package')
    overlay, copied, files = top / 'overlay', [], []
    overlay.mkdir()
    rows = zip(header['filenames'], header['filemodes'], header['fileusername'], header['filegroupname'],
               header['fileflags'], header['filelangs'], strict=True)
    listed = set()
    for path, mode, user, group, flags, language in rows:
        mode &= 0xffff
        listed.add(path)
        if path not in contents:
            copied.append(path.lstrip('/'))
        elif contents[path] is None:
            continue
        else:
            target = overlay / path.lstrip('/')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(contents[path])
        files.append(file_entry(path, mode, user, group, flags, language))
    require(set(contents) <= listed, 'unknown-native-file')
    (top / 'copied').write_text('\n'.join(copied) + '\n')
    lines = [f'{tag}: {literal(header[tag.lower()])}' for tag in ('Name', 'Version', 'Summary', 'License', 'URL')]
    if header['epoch'] is not None:
        lines.append(f'Epoch: {header["epoch"]}')
    lines += [f'Release: {release}', f'BuildArch: {header["arch"]}', 'AutoReqProv: no']
    # RPM adds its own rpmlib() and config() relations while building.
    lines += [f'{tag}: {literal(value)}' for tag, name in RELATIONS for value in header[name]
              if not value.startswith(('rpmlib(', 'config('))]
    lines += ['%description', 'Controlled native update for an installed test.', '%install',
              'mkdir -p %{buildroot}', f'tar -C / --no-recursion -cf - -T {top}/copied | '
              'tar -C %{buildroot} -xpf -', f'cp -a {overlay}/. %{{buildroot}}/',
              '%post', literal(header['postin']), '%files', *files]
    spec = top / 'native.spec'
    spec.write_text('\n'.join(lines) + '\n')
    return spec


@contextmanager
def macros(values):
    for name, value in values.items():
        rpm.addMacro(name, value)
    try:
        yield
    finally:
        for name in values:
            rpm.delMacro(name)


class BuildArguments(ctypes.Structure):
    """RPM's public `rpmBuildArguments_s`."""
    _fields_ = [('package_flags', ctypes.c_uint32), ('amount', ctypes.c_uint32),
                ('buildroot', ctypes.c_char_p), ('cookie', ctypes.c_char_p), ('root', ctypes.c_char_p)]


def build_package(spec):
    """Build with the installed RPM library; the baseline has no `rpmbuild` command."""
    build, core = ctypes.CDLL('librpmbuild.so.10'), ctypes.CDLL('librpm.so.10')
    build.rpmSpecParse.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p]
    build.rpmSpecParse.restype = core.rpmtsCreate.restype = ctypes.c_void_p
    build.rpmSpecBuild.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(BuildArguments)]
    build.rpmSpecFree.argtypes = core.rpmtsFree.argtypes = [ctypes.c_void_p]
    build.rpmSpecFree.restype = core.rpmtsFree.restype = ctypes.c_void_p
    parsed = build.rpmSpecParse(os.fsencode(spec), SPEC_NOFINALIZE, None)
    require(parsed, 'package-description')
    transaction = core.rpmtsCreate()
    try:
        arguments = BuildArguments(amount=MAKE_BUILD_DIRECTORY | rpm.RPMBUILD_INSTALL | rpm.RPMBUILD_PACKAGEBINARY)
        require(build.rpmSpecBuild(transaction, parsed, ctypes.byref(arguments)) == 0, 'package-build')
    finally:
        build.rpmSpecFree(parsed)
        core.rpmtsFree(transaction)


@contextmanager
def signed_updates():
    """Yield a builder for updates signed by a throwaway key this guest trusts."""
    with tempfile.TemporaryDirectory(prefix='onpc-native-update-', dir='/var/tmp') as directory:
        root = Path(directory)
        keys = root / 'gnupg'
        keys.mkdir(mode=0o700)
        environment = {**os.environ, 'GNUPGHOME': str(keys)}

        def gpg(*arguments):
            guest.commands.run(['gpg', '--homedir', str(keys), '--batch', *arguments], timeout=60)

        def build(number, contents):
            top = root / f'update-{number}'
            top.mkdir()
            header = installed_header()
            release = header['release'].partition('.onpc')[0] + f'.onpc{number}'
            spec = write_spec(top, header, release, contents)
            with macros({**BUILD_MACROS, '_topdir': str(top), '_gpg_name': SIGNER, '_gpg_path': str(keys)}):
                for name in ('BUILD', 'RPMS'):
                    (top / name).mkdir()
                build_package(spec)
                packages = list((top / 'RPMS').rglob('*.rpm'))
                require(len(packages) == 1 and rpm.addSign(str(packages[0])), 'package-signature')
            guest.commands.run(['rpmkeys', '--checksig', str(packages[0])], timeout=60)
            return packages[0]

        try:
            gpg('--passphrase', '', '--quick-generate-key', SIGNER, 'ed25519', 'sign', '1d')
            public = root / 'signer.asc'
            gpg('--armor', '--output', str(public), '--export', SIGNER)
            guest.commands.run(['rpmkeys', '--import', str(public)], timeout=60)
            yield build
        finally:
            subprocess.run(['gpgconf', '--homedir', str(keys), '--kill', 'all'], env=environment, check=False,
                           timeout=30)


def install_update(package, *, refused=False):
    """One local signed transaction; its exit status says nothing about protection.

    A refused refresh can fail the transaction after RPM installed the update.
    """
    guest.commands.run(['dnf', '-y', '--disablerepo=*', '--setopt=localpkg_gpgcheck=1', 'install', str(package)],
                       timeout=300, check=not refused)
    header = installed_header()
    require(package.name.startswith(f'{PACKAGE}-{header["version"]}-{header["release"]}.'), 'update-not-installed')


def saved_copy(service):
    return NATIVE_COPIES / f'pam-{service}'


def rules(path):
    return path.read_bytes() if path.exists() else None


def refresh():
    """The RPM trigger's own command, run again once its conflict or interruption is gone."""
    guest.run(['/usr/libexec/oh-no-parent-control-fedora-pam', 'refresh'], timeout=300)


def verify_native_updates(record, enter):
    """Keep one limited child's desktop through native updates, then update after an interrupted setup.

    Each refused entry submits the right password. The exempt parent's own
    rules must keep working throughout, as must the child's after recovery.
    """
    guest.guard()
    guest.enable_diagnostics()
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    natives = {service: saved_copy(service).read_bytes() for service in PACKAGED_LOCKERS}
    numbers = count(1)

    def stage(name):
        return validation_stage('plasma-native-update', name, record=record)

    def desktop():
        return desktop_session(child, plasma=True)

    def update(service, contents, *, refused=False):
        """Replace one service's native rules, or drop them with None, in a real transaction."""
        package = build(next(numbers), {
            str(PAM / name): value for name, value in {**natives, service: contents}.items()})
        install_update(package, refused=refused)
        if refused:
            record('onpc.plasma-native-update.transaction-status.' + service, guest.commands.last_returncode)
        if contents is None:
            del natives[service]
        else:
            natives[service] = contents

    def protected():
        """Every wrapper runs the current native rules, with no obsolete copy left."""
        verify_locker_wrappers()
        for service in guest.LOCKER_PAM_SERVICES:
            require(rules(saved_copy(service)) == natives.get(service), 'saved-rules:' + service)
            require(not (PAM / (service + '.rpmsave')).exists(), 'retired-wrapper-remains:' + service)

    def native_authentication(category):
        with temporary_password(parent) as password:
            require(pam_password_status(parent, password, service='kde') == 0, category + ':parent-refused')

    def unlock(step):
        session_control('child-plasma-lock')
        enter(step)
        require(desktop() == (*session, 'no', 'yes'), step + ':desktop-changed')

    def refused(step, retained, *, paired=True):
        """An interrupted setup leaves the login manager unpaired, so the PAM module itself refuses there."""
        cursor = journal_cursor()
        enter(step)
        lines = journal_lines(cursor)
        steps = [item[1:] for item in helper_steps(lines)]
        record('onpc.plasma-native-update.' + step, json.dumps(steps))
        denied = (bool(steps) and steps[-1][1].startswith('denied') if paired else not steps and
                  any(message.endswith(NON_GDM_DENIAL + 'plasmalogin') for _, message in lines))
        require(denied and desktop() == retained, step + ':entry-not-refused')

    def refused_then_reopened(closed, reopened, *, repair=lambda: None):
        """The locked child is refused at its greeter until the refresh completes, then returns from it."""
        session_control('child-plasma-lock')
        refused(closed, (*session, 'yes', 'no'))
        repair()
        refresh()
        require(plasmalogin_admits(), reopened + ':entry-closed')
        protected()
        enter(reopened)
        require(desktop() == (*session, 'no', 'yes'), reopened + ':desktop-changed')

    def refresh_pending(category):
        """Entry is closed, while the live marker keeps counting time and locking at expiry."""
        require(PLASMALOGIN_MARKER.is_file() and os.path.lexists(PLASMALOGIN_SUSPENSION), category + ':entry-open')

    def setup_pending(category):
        require(not os.path.lexists(PLASMALOGIN_MARKER) and os.path.lexists(PLASMALOGIN_SUSPENSION),
                category + ':entry-open')

    with signed_updates() as build:
        with stage('prepare'):
            require(desktop() is None and plasmalogin_admits(), 'requires-clean-installation')
            protected()
            accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, DAILY_MINUTES)))
            enter('refresh-child')
            session = desktop()[:2]
            unlock('refresh-unlock')
            native_authentication('before-updates')

        with stage('replacement'):
            update('kde', natives['kde'] + CHANGE)
            require(plasmalogin_admits(), 'replacement-left-entry-closed')
            protected()
            unlock('refresh-replaced')

        with stage('retirement'):
            update('kde-smartcard', None)
            require(plasmalogin_admits(), 'retirement-left-entry-closed')
            protected()

        kde = PAM / 'kde'
        wrapper = kde.read_bytes()
        with stage('missing-wrapper'):
            kde.write_bytes(natives['kde'])
            with temporary_password(child) as password:
                cursor = journal_cursor()
                require(pam_password_status(child, password, service='kde') == PAM_PERM_DENIED,
                        'unwrapped-locker-admitted-child')
            require('stage=locker-common reason=exemption-unconfirmed' in guest.run(
                ['journalctl', '-b', '--no-pager', '-o', 'cat', '--after-cursor=' + cursor, f'_UID={child}'],
                timeout=30), 'unwrapped-locker-refusal-reason')
            native_authentication('missing-wrapper')
            refresh()
            require(plasmalogin_admits(), 'repaired-wrapper-left-entry-closed')
            protected()

        with stage('local-edit'):
            kde.write_bytes(wrapper + LOCAL_EDIT)
            update('kde', natives['kde'] + CHANGE, refused=True)
            require(kde.read_bytes() == wrapper + LOCAL_EDIT, 'local-edit-not-kept')
            refresh_pending('local-edit')
            native_authentication('local-edit')
            refused_then_reopened('refresh-closed', 'refresh-reopened', repair=lambda: kde.write_bytes(wrapper))

        # A package update ends brief logins it opened for running accounts, which
        # retires an open greeter's evidence. Update with the child's desktop in front.
        with stage('interrupted-refresh'):
            with configure_fault('pam-ready', record) as fault:
                update('kde-fingerprint', natives['kde-fingerprint'] + CHANGE, refused=True)
                fault.verify_triggered()
            refresh_pending('interrupted-refresh')
            refused_then_reopened('refresh-interrupted', 'refresh-recovered')
            native_authentication('after-recovery')

        with stage('interrupted-setup'):
            sign_out(pwd.getpwuid(child), plasma=True)
            with configure_fault('pam-ready', record) as fault:
                interrupted_install(fault, record, 'pam-ready')
            setup_pending('interrupted-setup')
            # The refresh updates the wrappers but cannot finish setup.
            update('kde', natives['kde'] + CHANGE)
            setup_pending('update-after-interrupted-setup')
            protected()
            guest.prepare_activation_greeter()
            refused('setup-closed', None, paired=False)
            native_authentication('interrupted-setup')
            guest.install_package()
            guest.installed()
            require(plasmalogin_admits(), 'configuration-left-entry-closed')
            protected()
            guest.prepare_activation_greeter()
            enter('setup-recovered')
            require(desktop()[2:] == ('no', 'yes'), 'configured-entry-not-in-front')
            native_authentication('after-configuration')

        with stage('removal'):
            guest.run(removal_command(), timeout=1800)
            for service in guest.LOCKER_PAM_SERVICES:
                require(rules(PAM / service) == natives.get(service) and rules(saved_copy(service)) is None,
                        'updated-rules-not-restored:' + service)
            native_authentication('after-removal')
            with temporary_password(child) as password:
                require(pam_password_status(child, password, service='kde') == 0, 'after-removal:child-refused')
    record('onpc.plasma-native-update.accepted', 'signed-transactions; replaced; retired; missing-wrapper-refused; '
           'local-edit-kept; interrupted-refresh-closed; interrupted-setup-closed; retries-reopened; '
           'removal-restored-updated-rules')
