"""Authselect ownership and restoration with private paths and command doubles."""
from contextlib import contextmanager
from dataclasses import replace
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

from tests.support.modules import load_module
from tests.support.package_scripts import prepared_lifecycle_machine
from tests.support.pam import fedora_machine, plasma_vendor, prepare_locker_directories
from tests.support.paths import ROOT


pam_machine = pytest.fixture(name='pam_machine')(fedora_machine)


def test_install_retry_and_remove_restore_original_profile_features(pam_machine):
    helper, current, commands = pam_machine
    original = current.copy()
    helper.configure('install')
    assert current == [helper.PROFILE, *original[1:]]
    before = helper.digests()
    helper.configure('install')
    assert helper.digests() == before
    assert [cmd[0] for cmd in commands].count('create-profile') == 1
    helper.configure('remove')
    assert current == original
    assert not helper.PROFILE_DIR.exists()
    helper.configure('remove')
    helper.configure('install')
    assert current == [helper.PROFILE, *original[1:]]
    assert all('--force' not in cmd for cmd in commands)


def test_upgrade_replaces_only_owned_managed_stack_and_keeps_original_profile(pam_machine):
    helper, current, commands = pam_machine
    helper.configure('install')
    original = {name: (helper.PROFILE_DIR / name).read_text().split(helper.END, 1)[1]
                for name in helper.PAM_FILES}
    helper.STACK.write_text(helper.STACK.read_text() + '# updated shipped policy\n')
    helper.configure('install')
    for name in helper.PAM_FILES:
        contents = (helper.PROFILE_DIR / name).read_text()
        assert '# updated shipped policy\n' in contents
        assert contents.split(helper.END, 1)[1] == original[name]
        assert contents.count(helper.BEGIN) == contents.count(helper.END) == 1
    assert [cmd[0] for cmd in commands].count('create-profile') == 1


def test_upgrade_removes_recorded_legacy_helper_and_preserves_vendor_profile(pam_machine):
    helper, current, _commands = pam_machine
    helper.configure('install')
    original = {}
    for name in helper.PAM_FILES:
        path = helper.PROFILE_DIR / name
        contents = path.read_text()
        original[name] = contents.split(helper.END, 1)[1]
        path.write_text(contents.replace(helper.BEGIN, helper.BEGIN +
                        'account required pam_exec.so quiet /usr/libexec/oh-no-parent-control-login-check\n'))
    record = json.loads(helper.STATE.read_text())
    record['files'] = helper.digests()
    helper.save(record)
    helper.run('select', *current)
    with pytest.raises(ValueError, match='integration does not match'):
        helper.verify_pam(installed=True)
    helper.configure('install')
    for name in helper.PAM_FILES:
        contents = (helper.PAM_DIR / name).read_text()
        assert 'oh-no-parent-control-login-check' not in contents
        assert contents.split(helper.END, 1)[1] == original[name]
    helper.configure('remove')
    assert current[0] == 'local'


@pytest.mark.parametrize('kind', ['account', 'session'])
def test_verification_requires_both_kiosk_admission_stages(pam_machine, kind):
    helper, _current, _commands = pam_machine
    helper.configure('install')
    path = helper.PAM_DIR / 'system-auth'
    control = 'required' if kind == 'account' else 'requisite'
    path.write_text(path.read_text().replace(f'{kind} {control} pam_oh_no_parent_control.so kiosk\n', ''))
    with pytest.raises(ValueError, match='integration does not match'):
        helper.verify_pam(installed=True)


def test_plasma_preparation_keeps_vendor_services_and_original_selection(pam_machine):
    helper, current, _commands = pam_machine
    current[:] = ['local', 'with-silent-lastlog', 'with-mdns4']
    original = current.copy()
    plasma_vendor(helper)
    vendor = {path: path.read_bytes() for path in helper.VENDOR_PAM.iterdir()}
    helper.configure('install')
    adapters = helper.configure('install', plasma=True)
    assert helper.configure('install', plasma=True) == adapters
    assert set(adapters) == {'plasmalogin', 'plasmalogin-greeter'}
    assert adapters['plasmalogin-greeter'].endswith(' --observe-greeter\n')
    assert current == [helper.PROFILE, *original[1:]]
    assert all(not (helper.PAM_DIR / name).exists() for name in adapters)
    assert all(path.read_bytes() == data for path, data in vendor.items())
    helper.configure('remove')
    assert current == original


@pytest.fixture
def fedora_desktop_machine(pam_machine, tmp_path, monkeypatch):
    """Use real PAM files, authselect output and receipts with private RPM headers."""
    from oh_no_parent_control import desktops

    helper, current, _commands = pam_machine
    current[:] = ['local', 'with-silent-lastlog', 'with-mdns4']
    plasma_vendor(helper)
    machine = prepared_lifecycle_machine(tmp_path, monkeypatch, 'selinux', installed=False)
    monkeypatch.setitem(sys.modules, 'lifecycle_migration', machine.migration)
    plasma = load_module('fixture_plasma', ROOT / 'packaging/plasma.py')
    monkeypatch.setitem(sys.modules, 'plasma', plasma)
    for name in ('NATIVE_PAM', 'SHARE', 'LIBEXEC', 'PLASMA_ENV', 'SYSTEMD', 'RUNTIME', 'PLASMA_SESSION',
                 'PLASMA_COMMAND'):
        setattr(plasma, name, tmp_path / getattr(plasma, name).relative_to('/'))
    monkeypatch.setattr(helper, 'SELINUX_ENFORCE', tmp_path / 'sys/fs/selinux/enforce')
    plasma.SYSTEMD.mkdir(parents=True)
    locker = SimpleNamespace(enabled=False, active=False)
    reload_command = ['/usr/bin/busctl', '--system', 'call', 'org.freedesktop.DBus',
                      '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ReloadConfig']

    def locker_endpoint():
        assert locker.active and plasma.SYSTEMD.is_dir()
        return SimpleNamespace(st_mode=stat.S_IFSOCK | 0o666, st_uid=0)

    plasma.LOCKER_ENDPOINT = SimpleNamespace(lstat=locker_endpoint)

    def run(arguments):
        if arguments == ['/usr/bin/systemd-tmpfiles', '--create', plasma.TMPFILES]:
            plasma.RUNTIME.mkdir(mode=0o755, exist_ok=True)
        elif arguments[0] == '/usr/bin/systemctl':
            operation, *parameters = arguments[1:]
            assert plasma.LOCKER_SOCKET in parameters
            if operation == 'enable':
                locker.enabled = True
            elif operation == 'disable':
                locker.enabled = False
            elif operation == 'start':
                assert plasma.SYSTEMD.is_dir()
                locker.active = True
            elif operation == 'stop':
                assert plasma.SYSTEMD.is_dir()
                locker.active = False
            elif operation == 'is-enabled' and not locker.enabled:
                raise subprocess.CalledProcessError(1, arguments)
            elif operation == 'is-active' and not locker.active:
                raise subprocess.CalledProcessError(1, arguments)
        elif arguments == reload_command:
            assert locker.active and plasma.SYSTEMD.is_dir()
        return machine.migration.run(arguments)

    original_run = machine.migration.run

    def lifecycle_run(arguments, **options):
        if arguments[:2] == ['usermod', '--shell']:
            machine.user.pw_shell = arguments[2]
        return original_run(arguments, **options)

    plasma.run = run
    # Removal uses the live system bus in production. Keep this private
    # package machine independent of the host bus.
    plasma.remove_runtime = lambda: None
    machine.migration.run = lifecycle_run
    machine.user.pw_shell = plasma.NATIVE_SHELL
    machine.migration.quarantine(machine.user.pw_uid)
    prepare_locker_directories(tmp_path)
    plasma.PLASMA_ENV.mkdir(parents=True)
    plasma.PLASMA_SESSION.parent.mkdir(parents=True)
    plasma.PLASMA_COMMAND.parent.mkdir(parents=True)
    plasma.write(plasma.PLASMA_SESSION, b'[Desktop Entry]\nExec=/usr/bin/startplasma-wayland\n', 0o644)
    plasma.write(plasma.PLASMA_COMMAND, b'startplasma', 0o755)
    template = 'oh-no-parent-control-plasma-locker'
    plasma.write(plasma.SHARE / 'pam' / template, (ROOT / 'data/pam-configs' / template).read_bytes(), 0o644)
    (plasma.SHARE / 'plasma-env').mkdir()
    for name in (plasma.EARLY_ENV, plasma.FINAL_ENV):
        plasma.write(plasma.SHARE / 'plasma-env' / name, (ROOT / 'data/plasma-env' / name).read_bytes(), 0o644)
    plasma.LIBEXEC.mkdir()
    for name in ('oh-no-parent-control-plasma-locker-auth', 'oh-no-parent-control-plasma-locker-check'):
        plasma.write(plasma.LIBEXEC / name, b'executable fixture\n', 0o755)
    (tmp_path / plasma.NATIVE_SHELL.lstrip('/')).parent.mkdir()
    plasma.write(tmp_path / plasma.NATIVE_SHELL.lstrip('/'), b'fixture nologin\n', 0o755)

    headers = {}

    def ship(path, data, owner='plasma-workspace', algorithm=8):
        digest = hashlib.new({8: 'sha256', 10: 'sha512'}[algorithm], data).hexdigest()
        headers[path] = dict(name=owner, filenames=['/unrelated', str(path)],
                             filedigestalgo=algorithm, filedigests=['0' * len(digest), digest])
        return data

    def owners(index, name):
        assert index == 'installed' and Path(name).is_relative_to(tmp_path)
        header = headers.get(Path(name))
        return iter([header] if header else [])

    database = SimpleNamespace(openDB=lambda: 0, dbMatch=owners)
    monkeypatch.setitem(sys.modules, 'rpm', SimpleNamespace(RPMDBI_INSTFILENAMES='installed',
                                                            TransactionSet=lambda: database))
    for path in helper.VENDOR_PAM.glob('plasmalogin*'):
        path.chmod(0o644)
        ship(path, path.read_bytes(), 'plasma-login-manager')
    other = helper.PAM_DIR / 'other'
    plasma.write(other, ship(other, b'auth required pam_deny.so\n', 'pam'), 0o644)
    kde = helper.PAM_DIR / 'kde'
    plasma.write(kde, ship(kde, b'auth include system-auth\naccount include system-auth\n'), 0o644)
    helper.refresh()
    assert not list(helper.STATE.parent.glob('installed-plasma-*'))
    marker = plasma.final_env('plasmalogin')
    manager = replace(desktops.PLASMA_LOGIN, hooks=marker)
    monkeypatch.setattr(desktops, '_read_os_release', lambda: 'ID=fedora\n')
    return SimpleNamespace(helper=helper, plasma=plasma, kde=kde, backup=plasma.NATIVE_PAM / 'pam-kde',
                           other=other, headers=headers, ship=ship, marker=marker, current=current, manager=manager,
                           machine=machine, reload_command=reload_command)


@pytest.fixture
def fedora_desktop(fedora_desktop_machine):
    desktop = fedora_desktop_machine
    desktop.helper.install()
    desktop.helper.activate()
    desktop.helper.verify_desktop()
    assert desktop.manager.active and desktop.manager.admits_limited_desktop()
    return desktop


def test_fedora_scriptlet_reads_signed_pam_headers_without_relocking_rpm(fedora_desktop, monkeypatch):
    helper = fedora_desktop.helper
    rpm = sys.modules['rpm']
    database = rpm.TransactionSet()
    owners = database.dbMatch
    macros = {}
    loaded = False

    def load_keys(*, autoload):
        nonlocal loaded
        # The outer transaction holds .rpm.lock throughout the scriptlet.
        assert autoload and macros['_rpmlock_path'] == '%{_dbpath}/.keyring.lock'
        loaded = True

    def signed_headers(index, name):
        assert loaded and not macros
        return owners(index, name)

    monkeypatch.setenv('ONPC_RPM_SCRIPTLET', '1')
    rpm.expandMacro = lambda key: ''
    rpm.addMacro = macros.__setitem__
    rpm.delMacro = macros.pop
    database.getKeyring = load_keys
    database.dbMatch = signed_headers
    helper.verify_desktop()

    # Newer RPMs coordinate their own keyring reads. Standalone verification
    # also retains the system's normal locking on older RPMs.
    database.dbMatch = owners
    database.getKeyring = lambda **kwargs: pytest.fail('unexpected keyring override')
    rpm.expandMacro = lambda key: '/usr/lib/sysimage/rpm/.keyring.lock'
    helper.verify_desktop()
    monkeypatch.delenv('ONPC_RPM_SCRIPTLET')
    rpm.expandMacro = lambda key: ''
    helper.verify_desktop()


def test_fedora_activation_reload_failure_stays_closed_until_reconfiguration(fedora_desktop, monkeypatch, capsys):
    desktop = fedora_desktop
    helper, plasma = desktop.helper, desktop.plasma
    native_gdm = helper.PAM_DIR / 'gdm-password'
    gdm_rules = native_gdm.read_bytes()
    helper.install()
    assert not desktop.manager.admits_limited_desktop()

    run = plasma.run

    def fail_reload(arguments):
        if arguments == desktop.reload_command:
            assert not desktop.marker.exists()
            raise subprocess.CalledProcessError(1, arguments)
        return run(arguments)

    with monkeypatch.context() as patch:
        patch.setattr(plasma, 'run', fail_reload)
        with pytest.raises(subprocess.CalledProcessError):
            helper.activate()
    # An interrupted setup is retried by configuration, never from a trigger.
    helper.desktop_setup_needed()
    assert capsys.readouterr().out == 'no\n'
    helper.refresh()
    assert not desktop.manager.admits_limited_desktop()
    with pytest.raises(ValueError, match='suspended'):
        helper.verify_desktop()

    helper.install()
    helper.activate()
    helper.verify_desktop()
    assert desktop.manager.admits_limited_desktop()
    assert native_gdm.read_bytes() == gdm_rules
    assert desktop.machine.user.pw_shell == plasma.STATION_SHELL
    helper.remove_desktop()
    assert desktop.machine.user.pw_shell == plasma.NATIVE_SHELL
    assert not desktop.manager.active
    helper.install()  # Restore after an aborted erase.
    helper.activate()
    helper.verify_desktop()
    assert desktop.manager.admits_limited_desktop()


def test_fedora_cannot_publish_or_resume_admission_without_systemd(fedora_desktop_machine):
    desktop = fedora_desktop_machine
    helper, plasma = desktop.helper, desktop.plasma
    gdm = helper.PAM_DIR / 'gdm-password'
    gdm.unlink()  # A clean KDE installation has no GDM service.
    plasma.SYSTEMD.rmdir()
    helper.install()
    with pytest.raises(ValueError, match='requires a running systemd'):
        helper.activate()
    helper.refresh()
    assert not desktop.marker.exists() and desktop.reload_command not in desktop.machine.commands

    plasma.SYSTEMD.mkdir()
    helper.activate()
    helper.verify_desktop()
    assert desktop.manager.admits_limited_desktop()
    assert desktop.machine.commands.count(desktop.reload_command) == 1

    plasma.SYSTEMD.rmdir()
    with pytest.raises(ValueError, match='requires a running systemd'):
        helper.verify_desktop()
    with pytest.raises(ValueError, match='requires a running systemd'):
        helper.refresh()
    assert desktop.marker.is_file() and not desktop.manager.admits_limited_desktop()
    assert desktop.machine.commands.count(desktop.reload_command) == 1

    plasma.SYSTEMD.mkdir()
    helper.refresh()
    assert desktop.manager.admits_limited_desktop()
    assert desktop.machine.commands.count(desktop.reload_command) == 2
    assert not gdm.exists()


def test_fedora_reconfigure_with_no_plasma_session_retires_integration(fedora_desktop):
    desktop = fedora_desktop
    helper, plasma = desktop.helper, desktop.plasma
    native_locker = desktop.backup.read_bytes()
    plasma.PLASMA_SESSION.unlink()
    helper.install()
    helper.activate()
    helper.verify_desktop()
    assert not desktop.manager.active and not helper.has_desktop_state()
    assert desktop.machine.user.pw_shell == plasma.NATIVE_SHELL
    assert not (desktop.machine.root / plasma.STATION_SHELL.lstrip('/')).is_symlink()
    assert desktop.kde.read_bytes() == native_locker
    assert not any((helper.PAM_DIR / name).exists() for name in helper.ADAPTERS)


def test_fedora_trigger_asks_for_one_setup_when_plasma_arrives_later(fedora_desktop_machine, capsys):
    desktop = fedora_desktop_machine
    helper, plasma = desktop.helper, desktop.plasma

    def answer():
        helper.desktop_setup_needed()
        return capsys.readouterr().out

    session = plasma.PLASMA_SESSION.read_bytes()
    plasma.PLASMA_SESSION.unlink()
    helper.install()  # Workstation alone.
    helper.activate()
    assert answer() == 'no\n'
    plasma.write(plasma.PLASMA_SESSION, session, 0o644)
    assert answer() == 'yes\n'
    guard = plasma.STATE_DIRECTORY / 'migration-in-progress'
    guard.touch()  # A configuration is already under way.
    assert answer() == 'no\n'
    guard.unlink()
    helper.install()
    helper.activate()
    assert desktop.manager.active and answer() == 'no\n'


def test_fedora_does_not_enroll_sddm_without_plasma_login_manager(fedora_desktop_machine):
    desktop = fedora_desktop_machine
    helper, plasma = desktop.helper, desktop.plasma
    for path in helper.VENDOR_PAM.glob('plasmalogin*'):
        del desktop.headers[path]
        path.unlink()
    # Workstation alone, then a Plasma desktop with the unsupported manager.
    session = plasma.PLASMA_SESSION.read_bytes()
    plasma.PLASMA_SESSION.unlink()
    helper.install()
    helper.activate()
    helper.verify_desktop()
    assert not helper.has_desktop_state()
    plasma.write(plasma.PLASMA_SESSION, session, 0o644)
    sddm = helper.PAM_DIR / 'sddm'
    native = b'auth include password-auth\n'
    plasma.write(sddm, native, 0o644)
    assert not plasma.setup_needed(helper.MANAGER, helper.manager_installed)
    plasma.SYSTEMD.rmdir()
    helper.install()
    helper.activate()
    helper.verify_desktop()
    assert sddm.read_bytes() == native
    assert not desktop.manager.active and not plasma.RUNTIME.exists()
    assert not helper.has_desktop_state()
    assert desktop.machine.user.pw_shell == plasma.NATIVE_SHELL
    helper.verify_pam(installed=True)


def test_fedora_rechecks_reused_runtime_labels_before_pam_activation(fedora_desktop_machine, monkeypatch):
    desktop = fedora_desktop_machine
    helper, plasma = desktop.helper, desktop.plasma
    from oh_no_parent_control import plasma_policy

    plasma.RUNTIME.mkdir(mode=0o755)
    limits = plasma.RUNTIME / 'limits.conf'
    locker = plasma.RUNTIME / 'system.kdeglobals'
    plasma.write(limits, b'<busconfig>foreign contents</busconfig>\n', 0o644)
    plasma.write(locker, plasma_policy.LOCKER_CONFIG, 0o640)
    helper.SELINUX_ENFORCE.parent.mkdir(parents=True)
    helper.SELINUX_ENFORCE.write_text('1\n')
    labels = dict.fromkeys((plasma.RUNTIME, limits, locker), b'system_u:object_r:var_run_t:s0')
    wanted = b'system_u:object_r:system_dbusd_var_run_t:s0'
    wheel = plasma.GROUP + 1
    run, read, getxattr = plasma.run, plasma.read, os.getxattr
    relabelled = []

    def group(name):
        assert name == 'wheel'
        return SimpleNamespace(gr_gid=wheel)

    def scoped_restorecon(arguments):
        if arguments[0] == '/usr/sbin/restorecon':
            assert arguments[1:] == [str(plasma.RUNTIME), str(limits), str(locker)]
            relabelled.append(arguments)
            labels[plasma.RUNTIME] = wanted
            return
        return run(arguments)

    def read_with_label(path, **options):
        value = read(path, **options)
        if path in (limits, locker) and value is not None:
            info, contents, attributes = value
            attributes['security.selinux'] = labels[path]
            return SimpleNamespace(st_mode=info.st_mode, st_gid=wheel), contents, attributes
        return value

    lease = desktop.machine.migration.LOCKS[0]

    def directory_label(descriptor, name, *arguments, **options):
        if name == 'security.selinux' and isinstance(descriptor, int):
            info = os.fstat(descriptor)
            if lease.exists() and os.path.samestat(info, lease.stat()):
                return b'system_u:object_r:xdm_var_run_t:s0'
            if stat.S_ISDIR(info.st_mode):
                assert os.path.samestat(info, plasma.RUNTIME.stat())
                return labels[plasma.RUNTIME]
        return getxattr(descriptor, name, *arguments, **options)

    monkeypatch.setattr(plasma, 'runtime_policy', lambda: plasma_policy)
    monkeypatch.setattr(plasma, 'read', read_with_label)
    monkeypatch.setattr(plasma, 'run', scoped_restorecon)
    monkeypatch.setattr(os, 'getxattr', directory_label)
    monkeypatch.setattr(helper.grp, 'getgrnam', group)
    with pytest.raises(ValueError, match='unrecognized Plasma policy'):
        helper.install()
    assert not relabelled and not helper.STATE.exists()
    plasma.write(limits, b'<busconfig>\n</busconfig>\n', 0o644)
    with pytest.raises(ValueError, match='wrong SELinux type.*limits.conf'):
        helper.install()
    assert not helper.STATE.exists() and not desktop.manager.active

    labels[limits] = labels[locker] = wanted
    helper.install()
    helper.activate()
    helper.verify_desktop()
    helper.refresh()
    assert desktop.manager.admits_limited_desktop()

    def remove_policy():
        limits.unlink()
        locker.unlink()

    monkeypatch.setattr(plasma, 'remove_runtime', remove_policy)
    helper.remove_desktop()
    assert not desktop.manager.active and not helper.has_desktop_state()
    assert not limits.exists() and not locker.exists()


@pytest.mark.parametrize('previous_product_profile', [False, True])
def test_interrupted_fedora_profile_publication_can_be_recovered(fedora_desktop_machine, monkeypatch,
                                                               previous_product_profile):
    desktop = fedora_desktop_machine
    helper = desktop.helper
    original = desktop.current.copy()
    if previous_product_profile:
        helper.configure('install')
    selected = desktop.current.copy()
    before = {name: (helper.PAM_DIR / name).read_bytes() for name in helper.PAM_FILES}
    first_service = helper.PROFILE_DIR / helper.PAM_FILES[0]
    first_copy = first_service.with_name('locker-' + first_service.name)
    interrupt_at = first_service if previous_product_profile else first_copy
    write = helper.write_profile_file

    def interrupt(path, contents, mode, *, expected):
        write(path, contents, mode, expected=expected)
        if path == interrupt_at:
            raise OSError('interrupted while publishing the profile')

    with monkeypatch.context() as patch:
        patch.setattr(helper, 'write_profile_file', interrupt)
        with pytest.raises(OSError, match='interrupted while publishing the profile'):
            helper.install()
    assert desktop.current == selected and not desktop.marker.exists()
    assert first_copy.exists()
    assert (first_service.read_bytes() != before[first_service.name]) == previous_product_profile
    assert all((helper.PAM_DIR / name).read_bytes() == contents for name, contents in before.items())

    copy = first_copy.read_bytes()
    foreign = b'auth requisite pam_deny.so\n'
    first_copy.write_bytes(foreign)
    for action in (helper.install, lambda: helper.configure('remove')):
        with pytest.raises(ValueError, match='profile changed'):
            action()
        assert first_copy.read_bytes() == foreign and desktop.current == selected
        assert (first_service.read_bytes() != before[first_service.name]) == previous_product_profile
    first_copy.write_bytes(copy)

    if not previous_product_profile:
        helper.install()
        helper.activate()
        helper.verify_desktop()
        assert desktop.manager.admits_limited_desktop()
        helper.remove_desktop()
    helper.configure('remove')
    assert desktop.current == original and not helper.PROFILE_DIR.exists()


@pytest.mark.parametrize(('upgrade', 'selected_before_interrupt'), [(True, False), (True, True), (False, False)])
def test_fedora_plasma_recovers_interrupted_authselect_switch(fedora_desktop_machine, monkeypatch,
                                                             upgrade, selected_before_interrupt):
    desktop = fedora_desktop_machine
    helper = desktop.helper
    original = desktop.current.copy()
    if upgrade:
        helper.configure('install')
    selected = desktop.current.copy()
    service = helper.PAM_DIR / 'system-auth'
    original_rules = service.read_bytes()
    run = helper.run
    new_selection = (helper.PROFILE, *original[1:])

    def authselect(*arguments, capture=False, text=True):
        if arguments[0] == 'test':
            name = arguments[2].removeprefix('--')
            assert capture and not text and name in helper.PAM_FILES
            assert (arguments[1], *arguments[3:]) == new_selection
            template = (helper.PROFILE_DIR / name).read_bytes()
            heading = b'File ' + os.fsencode(helper.PAM_DIR / name) + b':\n'
            return SimpleNamespace(stdout=heading + template + b'\n\n')
        assert text
        return run(*arguments, capture=capture)

    def interrupt(*arguments, capture=False):
        if arguments[0] == 'select':
            assert arguments[1:] == new_selection
            if selected_before_interrupt:
                authselect(*arguments, capture=capture)
                for name in helper.PAM_FILES:
                    path = helper.PAM_DIR / name
                    preamble = b'# Generated by authselect\n# Managed file\n# Tool help\n# See authselect(8)\n\n'
                    path.write_bytes(preamble + path.read_bytes())
            raise subprocess.CalledProcessError(1, ['authselect', *arguments])
        return authselect(*arguments, capture=capture)

    with monkeypatch.context() as patch:
        patch.setattr(helper, 'run', interrupt)
        with pytest.raises(subprocess.CalledProcessError):
            helper.install()
    assert helper.read_record()['phase'] == 'prepared'
    assert desktop.current == selected and not desktop.marker.exists()
    active = service.read_bytes()
    assert (active != original_rules) == selected_before_interrupt

    monkeypatch.setattr(helper, 'run', authselect)

    def remove():
        helper.configure('remove')

    recover = helper.install if upgrade else remove
    receipt = helper.STATE.read_bytes()
    foreign_rule = b'auth requisite pam_deny.so\n'
    foreign = (active.replace(b'# Tool help\n', foreign_rule, 1) if selected_before_interrupt
               else active + foreign_rule)
    service.write_bytes(foreign)
    with pytest.raises(ValueError, match='authselect generated PAM changed'):
        recover()
    assert service.read_bytes() == foreign and helper.STATE.read_bytes() == receipt
    if selected_before_interrupt:
        comment = helper.BEGIN.encode()
        edited = active.replace(comment, comment.removesuffix(b'\n') + b'\r', 1)
        assert edited != active
        service.write_bytes(edited)
        for action in (helper.install, remove):
            with pytest.raises(ValueError, match='authselect generated PAM changed'):
                action()
            assert service.read_bytes() == edited and helper.STATE.read_bytes() == receipt
    service.write_bytes(active)

    recover()
    if upgrade:
        helper.activate()
        helper.verify_desktop()
        assert desktop.manager.admits_limited_desktop()
        helper.remove_desktop()
        helper.configure('remove')
    assert desktop.current == original and not helper.PROFILE_DIR.exists()


def test_fedora_conffile_refresh_and_withdrawal_require_current_vendor_bytes(fedora_desktop):
    desktop = fedora_desktop
    helper, kde, backup = desktop.helper, desktop.kde, desktop.backup
    wrapper, native = kde.read_bytes(), backup.read_bytes()
    assert f'auth substack {backup}\n' in wrapper.decode()
    update = kde.with_suffix('.rpmnew')
    shipped = desktop.ship(kde, b'# updated\n' + native, algorithm=10)
    update.write_bytes(native)
    update.chmod(0o644)
    with pytest.raises(ValueError):
        helper.refresh()
    assert kde.read_bytes() == wrapper and backup.read_bytes() == native
    assert desktop.manager.active and not desktop.manager.admits_limited_desktop()
    update.write_bytes(shipped)
    desktop.headers[kde]['filedigestalgo'] = 8  # Digest length alone is not authority.
    with pytest.raises(ValueError):
        helper.remove_desktop()
    assert kde.read_bytes() == wrapper and backup.read_bytes() == native
    desktop.headers[kde]['filedigestalgo'] = 10
    desktop.headers[kde]['name'] = 'unrelated-package'
    with pytest.raises(ValueError, match='ownership'):
        helper.refresh()
    desktop.headers[kde]['name'] = 'plasma-workspace'
    helper.refresh()
    assert desktop.manager.active and desktop.manager.admits_limited_desktop()
    assert kde.read_bytes() == wrapper and backup.read_bytes() == update.read_bytes() == shipped
    assert stat.S_IMODE(backup.stat().st_mode) == 0o644
    backup.write_bytes(b'local changes\n')
    with pytest.raises(ValueError):
        helper.remove_desktop()
    assert backup.read_bytes() == b'local changes\n' and kde.read_bytes() == wrapper
    backup.write_bytes(shipped)
    helper.remove_desktop()
    helper.remove_desktop()
    assert not desktop.marker.exists() and not desktop.marker.with_suffix('.disabled').exists()
    assert kde.read_bytes() == shipped and not backup.exists()
    assert not list(helper.STATE.parent.glob('installed-plasma-*'))
    helper.configure('remove')
    assert desktop.current == ['local', 'with-silent-lastlog', 'with-mdns4']


def test_fedora_rpm_replacement_and_retirement_survive_interruption(fedora_desktop, monkeypatch):
    desktop = fedora_desktop
    helper, plasma = desktop.helper, desktop.plasma
    kde, backup = desktop.kde, desktop.backup
    saved = kde.with_suffix('.rpmsave')
    wrapper = kde.read_bytes()
    kde.rename(saved)
    shipped = desktop.ship(kde, b'# replacement\n' + backup.read_bytes())
    plasma.write(kde, shipped, 0o644)
    write = plasma.write

    def before_switch(path, data, mode=0o600):
        if path == kde:
            assert backup.read_bytes() == shipped and stat.S_IMODE(backup.stat().st_mode) == 0o644
            raise OSError('interrupted before switching PAM')
        write(path, data, mode)

    with monkeypatch.context() as patch:
        patch.setattr(plasma, 'write', before_switch)
        with pytest.raises(OSError, match='interrupted before switching'):
            helper.refresh()
    assert kde.read_bytes() == shipped and not saved.exists()
    assert desktop.manager.active and not desktop.manager.admits_limited_desktop()
    helper.refresh()
    assert desktop.manager.admits_limited_desktop()
    assert kde.read_bytes() == wrapper and backup.read_bytes() == shipped
    del desktop.headers[kde]
    saved.write_bytes(b'local saved file\n')
    fallback = desktop.other.read_bytes()
    desktop.other.write_bytes(b'auth required pam_permit.so\n')
    with pytest.raises(ValueError):
        helper.refresh()
    assert kde.read_bytes() == wrapper and backup.read_bytes() == shipped
    desktop.other.write_bytes(fallback)
    with monkeypatch.context() as patch:
        patch.setattr(plasma, 'write', before_switch)
        with pytest.raises(OSError, match='interrupted before switching'):
            helper.refresh()
    assert kde.read_bytes() == wrapper and backup.read_bytes() == shipped
    helper.refresh()
    assert f'auth substack {desktop.other}\n' in kde.read_text() and not backup.exists()
    helper.remove_desktop()
    assert not kde.exists() and saved.read_bytes() == b'local saved file\n'


def test_first_refresh_write_suspends_entry_and_a_foreign_guard_stays_closed(fedora_desktop, monkeypatch):
    desktop = fedora_desktop
    suspension = desktop.marker.with_suffix('.disabled')
    write = desktop.plasma.write

    def interrupt(path, data, mode=0o600):
        write(path, data, mode)
        raise OSError('stopped after first write')

    with monkeypatch.context() as patch:
        patch.setattr(desktop.plasma, 'write', interrupt)
        with pytest.raises(OSError, match='stopped after first write'):
            desktop.helper.refresh()
    assert desktop.manager.active and not desktop.manager.admits_limited_desktop()
    original = suspension.read_bytes()
    suspension.write_bytes(b'local rules\n')
    with pytest.raises(ValueError):
        desktop.helper.refresh()
    assert not desktop.manager.admits_limited_desktop() and suspension.read_bytes() == b'local rules\n'
    suspension.write_bytes(original)
    desktop.helper.refresh()
    assert desktop.manager.admits_limited_desktop() and not suspension.exists()


@pytest.mark.parametrize('conflict', ['vendor-group', 'private-parent'])
def test_fedora_retirement_waits_for_readable_vendor_rules(fedora_desktop, conflict):
    desktop = fedora_desktop
    helper = desktop.helper
    wrapper, native = desktop.kde.read_bytes(), desktop.backup.read_bytes()
    del desktop.headers[desktop.kde]
    vendor = helper.VENDOR_PAM / 'kde'
    desktop.plasma.write(vendor, desktop.ship(vendor, b'# moved\n' + native), 0o644)
    if conflict == 'vendor-group':
        # Exercise the locker path even when there are no manager rules to check.
        for path in helper.VENDOR_PAM.glob('plasmalogin*'):
            del desktop.headers[path]
            path.unlink()
    directory = vendor.parent if conflict == 'vendor-group' else vendor.parent.parent
    directory.chmod(0o705 if conflict == 'vendor-group' else 0o700)
    for action in (helper.refresh, helper.remove_desktop):
        with pytest.raises(ValueError):
            action()
        assert desktop.kde.read_bytes() == wrapper and desktop.backup.read_bytes() == native
        assert desktop.manager.active and not desktop.manager.admits_limited_desktop()
    directory.chmod(0o755)
    helper.refresh()
    assert f'auth substack {vendor}\n' in desktop.kde.read_text() and not desktop.backup.exists()
    assert desktop.manager.admits_limited_desktop() == (conflict != 'vendor-group')


def test_inherited_acl_stops_wrapper_replacement_and_native_restoration(fedora_desktop, monkeypatch):
    desktop = fedora_desktop
    helper = desktop.helper
    wrapper, native = desktop.kde.read_bytes(), desktop.backup.read_bytes()
    template = desktop.plasma.SHARE / 'pam/oh-no-parent-control-plasma-locker'
    template.write_bytes(b'# updated\n' + template.read_bytes())
    attributes = os.listxattr

    def with_default_acl(path, **kwargs):
        if path == helper.PAM_DIR:
            return ['system.posix_acl_default']
        return attributes(path, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'listxattr', with_default_acl)
        for action in (helper.refresh, helper.remove_desktop):
            with pytest.raises(ValueError):
                action()
            assert desktop.kde.read_bytes() == wrapper and desktop.backup.read_bytes() == native
            assert not desktop.manager.admits_limited_desktop()
    helper.refresh()
    assert desktop.kde.read_bytes() == b'# updated\n' + wrapper
    helper.remove_desktop()
    assert desktop.kde.read_bytes() == native and not desktop.backup.exists()


@pytest.mark.parametrize('conflict', ['script', 'receipt', 'private-file', 'private-directory', 'private-backup-dir'])
def test_fedora_conflicts_suspend_entry_without_disabling_a_live_desktop(fedora_desktop, conflict):
    desktop = fedora_desktop
    helper = desktop.helper
    copy = helper.PROFILE_DIR / 'locker-system-auth'
    if conflict in ('script', 'receipt'):
        path = desktop.marker if conflict == 'script' else desktop.plasma.receipt_for(desktop.marker)
        original = path.read_bytes()
        path.write_bytes(b'# local replacement\n')
    else:
        path = {'private-file': copy, 'private-directory': copy.parent,
                'private-backup-dir': desktop.backup.parent}[conflict]
        mode = stat.S_IMODE(path.stat().st_mode)
        path.chmod(mode & 0o700)
    with pytest.raises(ValueError):
        helper.refresh()
    assert desktop.manager.active and not desktop.manager.admits_limited_desktop()
    if conflict in ('script', 'receipt'):
        assert path.read_bytes() == b'# local replacement\n'
        path.write_bytes(original)
    else:
        assert stat.S_IMODE(path.stat().st_mode) == mode & 0o700
        path.chmod(mode)
    helper.refresh()
    assert desktop.manager.admits_limited_desktop()


def test_fedora_refresh_rechecks_manager_vendor_and_effective_stacks(fedora_desktop):
    desktop = fedora_desktop
    helper = desktop.helper
    greeter = helper.PAM_DIR / 'plasmalogin-greeter'
    adapter = greeter.read_bytes()
    assert helper.configure('install', plasma=True)[greeter.name].encode() == adapter
    greeter.unlink()
    helper.refresh()
    assert greeter.read_bytes() == adapter and desktop.marker.is_file()
    greeter.write_bytes(b'# administrator override\n')
    with pytest.raises(ValueError, match='preserving unowned or modified'):
        helper.refresh()
    with pytest.raises(ValueError):
        helper.configure('install', plasma=True)
    assert greeter.read_bytes() == b'# administrator override\n'
    assert desktop.manager.active and not desktop.manager.admits_limited_desktop()
    greeter.write_bytes(adapter)
    normal = helper.VENDOR_PAM / 'plasmalogin'
    original = normal.read_bytes()
    normal.write_bytes(b'# local edit\n' + original)
    with pytest.raises(ValueError):
        helper.refresh()
    assert normal.read_bytes() == b'# local edit\n' + original
    normal.write_bytes(original)
    for name, rule in [('plasmalogin', b'account required pam_access.so\n'),
                       ('plasmalogin-autologin', b'account sufficient pam_permit.so\n'),
                       ('plasmalogin-greeter', b'session include system-auth\n')]:
        path = helper.VENDOR_PAM / name
        previous = path.read_bytes()
        path.write_bytes(desktop.ship(path, rule + previous, 'plasma-login-manager'))
        with pytest.raises(ValueError):
            helper.refresh()
        assert path.read_bytes() == rule + previous
        path.write_bytes(desktop.ship(path, previous, 'plasma-login-manager'))
    helper.refresh()
    desktop.current.append('with-faillock')
    with pytest.raises(ValueError):
        helper.refresh()
    assert desktop.current[-1] == 'with-faillock'
    desktop.current.pop()
    for path in helper.VENDOR_PAM.glob('plasmalogin*'):
        del desktop.headers[path]
        path.unlink()
    helper.refresh()
    assert desktop.manager.active and not desktop.manager.admits_limited_desktop()
    assert f'auth substack {desktop.backup}\n' in desktop.kde.read_text()
    assert not (helper.PAM_DIR / 'plasmalogin').exists()
    assert not (helper.PAM_DIR / 'plasmalogin-greeter').exists()


@pytest.mark.parametrize('installed', [False, True])
@pytest.mark.parametrize('conflict', ['profile', 'account', 'vendor-account', 'session', 'autologin', 'greeter', 'local'])
def test_unsafe_plasma_path_stays_unpublished_without_replacing_policy(pam_machine, conflict, installed):
    helper, current, commands = pam_machine
    plasma_vendor(helper)
    if conflict == 'profile':
        current[:] = ['sssd']
    if installed:
        helper.configure('install')
    commands.clear()
    selected = current.copy()
    if conflict == 'account':
        path = helper.PAM_DIR / 'password-auth'
        path.write_text(path.read_text() + 'account required pam_access.so\n')
    elif conflict == 'local':
        path = helper.PAM_DIR / 'plasmalogin'
        path.write_text('account required pam_deny.so\n')
    elif conflict != 'profile':
        name, rule = {
            'vendor-account': ('plasmalogin', 'Account required pam_access.so'),
            'session': ('plasmalogin', 'Session required pam_env.so'),
            'autologin': ('plasmalogin-autologin', 'account SUFFICIENT pam_permit.so'),
            'greeter': ('plasmalogin-greeter', 'session include system-auth'),
        }[conflict]
        path = helper.VENDOR_PAM / name
        path.write_text(rule + '\n' + path.read_text())
    preserved = {path: path.read_bytes() for path in (*helper.VENDOR_PAM.iterdir(), *helper.PAM_DIR.iterdir())}
    with pytest.raises(ValueError, match='plasmalogin|session registration|skip the product'):
        helper.configure('install', plasma=True)
    assert current == selected
    assert helper.STATE.exists() == installed
    assert not any(cmd[0] in ('select', 'create-profile') for cmd in commands)
    assert all(path.read_bytes() == data for path, data in preserved.items())
    assert not (helper.PAM_DIR / 'plasmalogin-greeter').exists()


@pytest.mark.parametrize('common', [False, True])
def test_autologin_cannot_reset_a_managed_refusal(pam_machine, common):
    helper, current, _commands = pam_machine
    plasma_vendor(helper)
    path = helper.PAM_DIR / 'system-auth' if common else helper.VENDOR_PAM / 'plasmalogin-autologin'
    changed = path.read_text() + ('account [default=reset] pam_permit.so\n'
                                  'account required pam_permit.so\n')
    path.write_text(changed)
    with pytest.raises(ValueError, match='plasmalogin-autologin'):
        helper.configure('install', plasma=True)
    assert path.read_text() == changed and current[0] == 'local'
    assert not helper.STATE.exists() and not helper.PROFILE_DIR.exists()


@pytest.mark.parametrize('profile', ['existing', 'private-parent', 'new', 'remove-new'])
def test_private_pam_directory_can_be_corrected_before_plasma_retry(pam_machine, monkeypatch, profile):
    helper, current, _commands = pam_machine
    plasma_vendor(helper)
    directory = helper.PROFILE_DIR
    if profile == 'existing':
        helper.configure('install')
        before = helper.digests()
    elif profile == 'private-parent':
        directory = helper.PROFILE_DIR.parent
        directory.mkdir(parents=True)
        directory.parent.chmod(0o755)
    selected = current.copy()
    with monkeypatch.context() as patch:
        if profile in ('new', 'remove-new'):
            run = helper.run

            def private_profile(*args, **kwargs):
                result = run(*args, **kwargs)
                if args[0] == 'create-profile':
                    directory.chmod(0o700)
                return result

            patch.setattr(helper, 'run', private_profile)
        else:
            directory.chmod(0o700)
        with pytest.raises(ValueError):
            helper.configure('install', plasma=True)
    assert current == selected and stat.S_IMODE(directory.stat().st_mode) == 0o700
    if profile == 'existing':
        assert helper.digests() == before
    if profile != 'remove-new':
        directory.chmod(0o755)
        assert 'plasmalogin' in helper.configure('install', plasma=True)
    helper.configure('remove')
    assert current[0] == 'local' and not helper.PROFILE_DIR.exists()


@pytest.mark.parametrize('unsupported', ['', 'auth include vendor-stack\n'])
def test_unsupported_locker_rules_can_be_corrected_before_retry(pam_machine, unsupported):
    helper, current, _commands = pam_machine
    plasma_vendor(helper)
    path = helper.PAM_DIR / 'fingerprint-auth'
    original = path.read_text()
    path.write_text(unsupported)
    with pytest.raises(ValueError, match='locker authentication'):
        helper.configure('install', plasma=True)
    assert current[0] == 'local' and path.read_text() == unsupported
    assert not helper.STATE.exists() and not helper.PROFILE_DIR.exists()
    path.write_text(original)
    assert 'plasmalogin' in helper.configure('install', plasma=True)
    helper.configure('remove')
    assert current[0] == 'local' and not helper.PROFILE_DIR.exists()


@pytest.mark.parametrize('action', ['install', 'remove'])
def test_modified_owned_profile_is_preserved_and_selection_unchanged(pam_machine, action):
    helper, current, commands = pam_machine
    helper.configure('install')
    modified = helper.PROFILE_DIR / 'system-auth'
    modified.write_text('administrator replacement\n')
    original = current.copy()
    commands.clear()
    with pytest.raises(ValueError, match='profile changed'):
        helper.configure(action)
    assert current == original
    assert modified.read_text() == 'administrator replacement\n'
    assert not any(cmd[0] == 'select' for cmd in commands)


@pytest.mark.parametrize('collision', ['directory', 'symlink'])
def test_unowned_custom_profile_collision_precedes_mutation(pam_machine, collision):
    helper, current, commands = pam_machine
    helper.PROFILE_DIR.parent.mkdir(parents=True)
    if collision == 'directory':
        helper.PROFILE_DIR.mkdir()
    else:
        helper.PROFILE_DIR.symlink_to(helper.PAM_DIR, target_is_directory=True)
    with pytest.raises(ValueError, match='reserved authselect profile'):
        helper.configure('install')
    assert current[0] == 'local'
    assert not helper.STATE.exists()
    assert not any(cmd[0] in ('select', 'create-profile') for cmd in commands)


def test_changed_selected_profile_is_not_overwritten(pam_machine):
    helper, current, commands = pam_machine
    helper.configure('install')
    current[:] = ['sssd']
    commands.clear()
    with pytest.raises(ValueError, match='selection changed'):
        helper.configure('remove')
    assert current == ['sssd']
    assert not any(cmd[0] == 'select' for cmd in commands)


def test_nullok_policy_is_not_weakened(pam_machine):
    helper, current, commands = pam_machine
    current.append('without-nullok')
    with pytest.raises(ValueError, match='disallows the passwordless kiosk'):
        helper.configure('install')
    assert not helper.STATE.exists()
    assert not any(cmd[0] in ('create-profile', 'select') for cmd in commands)


def test_dangling_ownership_record_is_rejected(pam_machine):
    helper, current, commands = pam_machine
    helper.STATE.symlink_to(helper.STATE.parent / 'missing')
    with pytest.raises(ValueError, match='substituted path'):
        helper.configure('install')
    assert not any(cmd[0] in ('create-profile', 'select') for cmd in commands)


@pytest.fixture
def prepared_fedora(pam_machine, monkeypatch):
    """Compose the prepared caller with authselect and the private policy store."""
    authselect, current, commands = pam_machine
    source = ROOT / 'packaging/distro_pam.py'
    spec = importlib.util.spec_from_file_location('prepared_fedora_distro', source)
    prepared = importlib.util.module_from_spec(spec)
    exec(compile(source.read_bytes(), str(source), 'exec'), prepared.__dict__)
    monkeypatch.setattr(prepared, 'PAM', authselect.PAM_DIR)
    monkeypatch.setattr(prepared, 'VENDOR_PAM', authselect.VENDOR_PAM)
    monkeypatch.setattr(prepared, 'SSH_POLICY', authselect.STACK.with_name('onpc-ssh-accounts.cil'))
    monkeypatch.setattr(prepared, 'SSH_POLICY_RECEIPT', authselect.STATE.with_name('ssh-policy.json'))
    prepared.SSH_POLICY.write_bytes((ROOT / 'data/pam-configs/onpc-ssh-accounts.cil').read_bytes())
    policy = SimpleNamespace(active=True, installed=None, loaded=None, foreign=False,
                             fail_after_publish=False,
                             native_transaction=prepared.ssh_policy_transaction)

    def secure_policy_path(path, *, directory=False):
        path.lstat()  # Preserve FileNotFoundError for the first configuration.
        authselect.secure(path, directory=directory)

    monkeypatch.setattr(prepared, 'secure_ssh_policy_path', secure_policy_path)
    monkeypatch.setattr(prepared, 'ssh_policy_store_active', lambda: policy.active)

    @contextmanager
    def policy_transaction(*, writable, reload):
        draft = policy.installed

        def install(data):
            nonlocal draft
            assert writable
            commands.append(('policy-install',))
            draft = 'sha256:' + hashlib.sha256(data).hexdigest()

        def remove():
            nonlocal draft
            assert writable and draft is not None
            commands.append(('policy-remove',))
            draft = None

        def commit():
            assert writable
            policy.installed = draft
            if policy.fail_after_publish:
                policy.fail_after_publish = False
                raise OSError('test policy commit interrupted after store publication')
            if reload:
                policy.loaded = draft

        yield SimpleNamespace(inventory=lambda: (draft, policy.foreign), install=install,
                              remove=remove, commit=commit)

    monkeypatch.setattr(prepared, 'ssh_policy_transaction', policy_transaction)

    def run(arguments, *, input=None):
        assert input is None
        assert arguments[0] == str(prepared.FEDORA_HELPER)
        if arguments[1] == 'verify-desktop':
            assert not (authselect.VENDOR_PAM / 'plasmalogin').exists()
        else:
            assert arguments[1] in ('install', 'remove')
            authselect.configure(arguments[1])

    monkeypatch.setattr(prepared, 'run', run)
    return prepared, authselect, current, commands, policy


def test_prepared_fedora_transaction_preserves_profile_features_and_rolls_back(prepared_fedora):
    prepared, authselect, current, commands, policy = prepared_fedora
    original = current.copy()
    prepared.configure('fedora', 'install')
    assert current == [authselect.PROFILE, *original[1:]]
    assert policy.loaded == policy.installed and policy.loaded is not None
    install = ('policy-install',)
    assert commands.index(install) < commands.index(('select', *current))
    prepared.configure('fedora', 'restore')
    assert commands.count(install) == 1
    prepared.configure('fedora', 'remove')
    assert current == original
    assert not authselect.PROFILE_DIR.exists()
    remove = ('policy-remove',)
    assert commands.index(('select', *original)) < commands.index(remove)
    assert policy.loaded is policy.installed is None
    prepared.configure('fedora', 'remove')
    assert commands.count(remove) == 1
    prepared.configure('fedora', 'install')
    assert current == [authselect.PROFILE, *original[1:]]


def test_prepared_fedora_respects_explicit_passwordless_denial(prepared_fedora):
    prepared, authselect, current, commands, _policy = prepared_fedora
    current.append('without-nullok')
    with pytest.raises(ValueError, match='disallows the passwordless kiosk'):
        prepared.configure('fedora', 'install')
    assert not authselect.STATE.exists()
    assert not any(command[0] in ('create-profile', 'select') for command in commands)


def test_prepared_fedora_owned_profile_edit_is_preserved_for_restore_and_remove(prepared_fedora):
    prepared, authselect, current, _commands, _policy = prepared_fedora
    prepared.configure('fedora', 'install')
    profile = authselect.PROFILE_DIR / 'system-auth'
    profile.write_text('administrator replacement\n')
    selected = current.copy()
    for action in ('restore', 'remove'):
        with pytest.raises(ValueError, match='profile changed'):
            prepared.configure('fedora', action)
        assert profile.read_text() == 'administrator replacement\n'
        assert current == selected


def test_prepared_fedora_preserves_replaced_selinux_module(prepared_fedora):
    prepared, _authselect, current, commands, policy = prepared_fedora
    prepared.configure('fedora', 'install')
    replacement = 'sha256:' + 'a' * 64
    policy.installed = replacement
    selected = current.copy()
    for action in ('restore', 'remove'):
        commands.clear()
        with pytest.raises(ValueError, match='unknown ownership'):
            prepared.configure('fedora', action)
        assert current == selected
        assert policy.installed == replacement
        assert not any(command[0] in ('select', 'policy-install', 'policy-remove')
                       for command in commands)


def test_prepared_fedora_does_not_shadow_an_existing_selinux_module(prepared_fedora):
    prepared, authselect, current, commands, policy = prepared_fedora
    policy.foreign = True
    with pytest.raises(ValueError, match='SSH SELinux policy'):
        prepared.configure('fedora', 'install')
    assert current[0] != authselect.PROFILE
    assert policy.installed is None and policy.foreign
    assert ('policy-install',) not in commands


def test_prepared_fedora_reloads_after_interrupted_policy_publication(prepared_fedora):
    prepared, authselect, current, _commands, policy = prepared_fedora
    original = current.copy()
    policy.fail_after_publish = True
    with pytest.raises(OSError, match='interrupted after store publication'):
        prepared.configure('fedora', 'install')
    assert policy.installed is not None and policy.loaded is None
    assert current == original
    prepared.configure('fedora', 'install')
    assert policy.loaded == policy.installed
    assert current[0] == authselect.PROFILE

    policy.fail_after_publish = True
    with pytest.raises(OSError, match='interrupted after store publication'):
        prepared.configure('fedora', 'remove')
    assert policy.installed is None and policy.loaded is not None
    assert current == original
    prepared.configure('fedora', 'remove')
    assert policy.loaded is None
    assert not prepared.SSH_POLICY_RECEIPT.exists()


def test_prepared_fedora_removes_policy_from_its_original_store(prepared_fedora):
    prepared, _authselect, current, _commands, policy = prepared_fedora
    original = current.copy()
    prepared.configure('fedora', 'install')
    # The now-active local store also has a module with the same digest.
    active_local_policy = policy.installed
    policy.active = False
    prepared.configure('fedora', 'remove')
    assert current == original
    assert policy.installed is None
    assert policy.loaded == active_local_policy
    assert not prepared.SSH_POLICY_RECEIPT.exists()


def test_prepared_fedora_never_opens_an_alternate_selinux_store_root(prepared_fedora, tmp_path, monkeypatch):
    prepared, _authselect, current, _commands, policy = prepared_fedora
    prepared.configure('fedora', 'install')
    selected = current.copy()
    original_policy = policy.installed

    source = ROOT / 'packaging/fedora_selinux.py'
    spec = importlib.util.spec_from_file_location('fedora_selinux', source)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    monkeypatch.setitem(sys.modules, 'fedora_selinux', adapter)
    config = tmp_path / 'semanage.conf'
    monkeypatch.setattr(adapter, 'SEMANAGE_CONFIG', config)
    monkeypatch.setattr(adapter, 'semanage', lambda: pytest.fail('opened an alternate policy store'))
    monkeypatch.setattr(prepared, 'ssh_policy_transaction', policy.native_transaction)
    for contents in ('store-root = "/alternate/selinux"\n',
                     'module-store = policy.example\n',
                     'module-store # administrator setting\n= policy.example\n',
                     'store-root = "/var/lib/selinux" \n',
                     'module-store = direct\nmodule-store = direct\n'):
        config.write_text(contents)
        assert adapter.configured_store() is None
        with pytest.raises(ValueError, match='store root and direct connection'):
            prepared.configure('fedora', 'remove')
    assert current == selected
    assert policy.installed == original_policy
    assert prepared.SSH_POLICY_RECEIPT.exists()

    config.write_text('# store-root = "/alternate/selinux"\nmodule-store = direct\n'
                      'ignoredirs = /srv/store-root\nstore-root = "/var/lib/selinux"\n')
    events = []
    lib = SimpleNamespace(
        semanage_handle_create=lambda: 1,
        semanage_set_store_root=lambda _handle, root: events.append(('root', root)),
        semanage_select_store=lambda _handle, name, _mode: events.append(('name', name)),
        semanage_connect=lambda _handle: events.append(('connect',)) or 0,
        semanage_disconnect=lambda _handle: 0,
        semanage_handle_destroy=lambda _handle: None,
    )
    monkeypatch.setattr(adapter, 'semanage', lambda: lib)
    with adapter.module_store('targeted', prepared.SSH_POLICY.stem, 200, writable=False, reload=False):
        pass
    assert set(events[:2]) == {('root', b'/var/lib/selinux'), ('name', b'targeted')}
    assert events[2:] == [('connect',)]


def test_prepared_fedora_ready_under_migration_state_lock(prepared_fedora, monkeypatch):
    prepared, _authselect, _current, _commands, _policy = prepared_fedora
    prepared.configure('fedora', 'install')
    payload = SimpleNamespace(stat=lambda: SimpleNamespace(st_mode=stat.S_IFREG | 0o755, st_uid=0))
    monkeypatch.setattr(prepared, 'MODULES', {'fedora': payload})
    monkeypatch.setattr(prepared, 'LOGIN_CHECK', payload)
    monkeypatch.setattr(prepared, 'TIME_CHECK', payload)
    # An accidental recursive lock must fail immediately instead of hanging pytest.
    monkeypatch.setattr(prepared, 'fcntl', SimpleNamespace(
        LOCK_EX=fcntl.LOCK_EX, flock=lambda fd, op: fcntl.flock(fd, op | fcntl.LOCK_NB)))
    descriptor = os.open(prepared.SSH_POLICY_RECEIPT.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            prepared.runtime_ready('fedora')
        prepared.runtime_ready('fedora', state_locked=True)
    finally:
        os.close(descriptor)
    prepared.runtime_ready('fedora')


def test_prepared_fedora_interrupted_select_keeps_original_for_exact_retry(prepared_fedora, monkeypatch):
    prepared, authselect, current, _commands, _policy = prepared_fedora
    import subprocess
    original, real_run = current.copy(), authselect.run

    def fail_select(*arguments, capture=False):
        if arguments[0] == 'select':
            raise subprocess.CalledProcessError(1, ['authselect', *arguments])
        return real_run(*arguments, capture=capture)

    monkeypatch.setattr(authselect, 'run', fail_select)
    with pytest.raises(subprocess.CalledProcessError):
        prepared.configure('fedora', 'install')
    assert current == original
    assert json.loads(authselect.STATE.read_text())['original'] == original
    assert json.loads(authselect.STATE.read_text())['phase'] == 'prepared'
    monkeypatch.setattr(authselect, 'run', real_run)
    prepared.configure('fedora', 'install')
    prepared.configure('fedora', 'remove')
    assert current == original
