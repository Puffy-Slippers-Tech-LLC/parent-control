"""Selected native/PAM composition using private files, libpam and OS doubles.

No host account, PAM configuration, bus, service or privilege transition is used.
Module-scoped compiler outputs and all helper children stay within pytest scratch.
"""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import ctypes
from dataclasses import replace
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from tests.support.paths import ROOT
from tests.support.pam import load_private_pam
from tools.test_storage import scratch_descriptors

PROFILES = ROOT / 'data/pam-configs'
LOGIN_CHECK = ROOT / 'tools/oh-no-parent-control-login-check'
PAM_MODULE = ROOT / 'tools/pam_oh_no_parent_control.c'
DISTRO_PAM = ROOT / 'packaging/distro_pam.py'


def prepared_pam_output(root, distribution):
    """Render selected production profiles through the maintained distro translator."""
    source = root / 'profile-source'
    profiles = source / 'data/pam-configs'
    profiles.mkdir(parents=True)
    for name in ('oh-no-parent-control-kiosk-only', 'oh-no-parent-control-session-limits'):
        (profiles / name).write_bytes((PROFILES / name).read_bytes())
    namespace = {'__name__': 'prepared_profile_stage'}
    path = ROOT / 'packaging/stage_distribution.py'
    exec(compile(path.read_bytes(), str(path), 'exec'), namespace)
    stack = namespace['pam_stack'](source)
    if distribution == 'fedora':
        return {name: stack for name in ('system-auth', 'password-auth', 'fingerprint-auth', 'smartcard-auth')}
    stack = stack.replace('ingroup wheel', 'ingroup sudo')
    result = {}
    for name, kind in (('common-auth', 'auth'), ('common-account', 'account'), ('common-password', 'password'),
                       ('common-session', 'session'), ('common-session-noninteractive', 'session')):
        result[name] = ''.join(line + '\n' for line in stack.splitlines() if line.startswith(kind + ' '))
    return result


@pytest.fixture
def routing(monkeypatch, tmp_path):
    # Module globals must remain writable for test doubles.
    spec = importlib.util.spec_from_loader('selected_login', loader=None)
    helper = importlib.util.module_from_spec(spec)
    exec(compile(LOGIN_CHECK.read_bytes(), str(LOGIN_CHECK), 'exec'), helper.__dict__)
    monkeypatch.setattr(helper, 'OWNERSHIP_ROOT', tmp_path)
    monkeypatch.setattr(helper, '_OWNER_UID', os.getuid())
    monkeypatch.setattr(helper, '_OWNER_GID', os.getgid())
    marker = tmp_path / helper.KIOSK_OWNERSHIP
    marker.parent.mkdir(parents=True)
    marker.write_text('12345\n')
    marker.chmod(0o600)
    state = SimpleNamespace(reply='s "oh-no-parent-control"\ns "wayland"\n',
                            calls=[], records=[], fault=None)
    monkeypatch.setenv('PAM_USER', helper.KIOSK_USER)
    monkeypatch.setenv('PAM_SERVICE', 'gdm-password')
    monkeypatch.setenv('XDG_SESSION_TYPE', 'wayland')
    monkeypatch.setattr(helper.os, 'geteuid', lambda: 0)
    monkeypatch.setattr(helper.pwd, 'getpwnam', lambda name: SimpleNamespace(pw_name=name, pw_uid=12345))
    monkeypatch.setattr(helper.syslog, 'syslog', lambda level, value: state.records.append(value))

    def command(arguments, **options):
        state.calls.append(arguments)
        if state.fault:
            raise state.fault
        return SimpleNamespace(stdout=state.reply)

    monkeypatch.setattr(subprocess, 'run', command)
    return helper, state


@pytest.mark.parametrize('service', ['gdm-password', 'gdm-autologin', 'adjacent-graphical'])
def test_public_identity_checks_have_no_bus_dependency(routing, monkeypatch, service):
    helper, state = routing
    monkeypatch.setenv('PAM_SERVICE', service)
    assert helper.main(['--kiosk-account']) == helper.main(['--kiosk-session']) == 0
    assert state.calls == []
    assert state.records == [
        'onpc.pam kiosk identity stage=account outcome=allowed reason=none',
        'onpc.pam kiosk identity stage=session outcome=allowed reason=none']


@pytest.mark.parametrize('reply,fault', [
    ('s "ubuntu"\ns "wayland"\n', None), ('s ""\ns ""\n', None),
    ('s "oh-no-parent-control"\ns "x11"\n', None), ('malformed routing reply', None),
    ('', subprocess.TimeoutExpired('private-account', 5)),
])
def test_saved_routing_and_discovery_failures_do_not_affect_admission(routing, reply, fault):
    helper, state = routing
    state.reply, state.fault = reply, fault
    assert helper.main(['--kiosk-account']) == helper.main(['--kiosk-session']) == 0
    assert state.calls == []
    assert (state.reply, state.fault) == (reply, fault)
    state.fault = None
    assert helper.main(['--kiosk-account']) == 0


@pytest.mark.parametrize('transport', ['x11', '', 'tty'])
def test_pam_transport_is_not_an_identity_admission_input(routing, monkeypatch, transport):
    helper, state = routing
    monkeypatch.setenv('XDG_SESSION_TYPE', transport)
    assert helper.main(['--kiosk-session']) == 0
    assert state.calls == []


@pytest.mark.parametrize('user,service,result', [
    ('ordinary', 'sshd', 0), ('oh-no-parent-control', 'gdm-password', 0),
    ('oh-no-parent-control', 'systemd-user', 0), ('oh-no-parent-control', 'su-l', 1),
    ('ordinary', 'su-l', 0), ('oh-no-parent-control', 'gdm-autologin', 0),
    ('oh-no-parent-control', 'adjacent-graphical', 0), ('oh-no-parent-control', '', 2),
])
def test_service_dispatch_preserves_ordinary_control_without_bus(routing, monkeypatch, user, service, result):
    helper, state = routing
    monkeypatch.setenv('PAM_USER', user)
    monkeypatch.setenv('PAM_SERVICE', service)
    assert helper.main([]) == result
    assert state.calls == []


@pytest.mark.parametrize('fault', [KeyError('private-account'), OSError('private-account'), None])
def test_invalid_identity_is_unavailable_and_diagnostic_has_no_os_values(routing, monkeypatch, fault):
    helper, state = routing
    def account(name):
        assert name == helper.KIOSK_USER
        if fault is not None:
            raise fault
        return SimpleNamespace(pw_name=name, pw_uid=0)
    monkeypatch.setattr(helper.pwd, 'getpwnam', account)
    assert helper.main(['--kiosk-account']) == helper.main(['--kiosk-session']) == 2
    assert state.records[-1] == 'onpc.pam kiosk identity stage=session outcome=unavailable reason=account'
    assert 'private-account' not in ''.join(state.records)
    assert state.calls == []
    monkeypatch.setattr(helper.pwd, 'getpwnam', lambda name: SimpleNamespace(pw_name=name, pw_uid=12345))
    assert helper.main(['--kiosk-account']) == 0


def test_identity_check_requires_root(routing, monkeypatch):
    helper, state = routing
    monkeypatch.setattr(helper.os, 'geteuid', lambda: 12345)
    assert helper.main(['--kiosk-account']) == helper.main(['--kiosk-session']) == 2
    assert state.calls == []


@pytest.mark.parametrize('conflict', ['different-uid', 'missing', 'symlink', 'writable'])
def test_ownership_conflict_rejects_entry_and_restoration_allows_retry(routing, conflict):
    helper, state = routing
    marker = helper.OWNERSHIP_ROOT / helper.KIOSK_OWNERSHIP
    if conflict == 'different-uid':
        marker.write_text('23456\n')
    elif conflict == 'missing':
        marker.unlink()
    elif conflict == 'symlink':
        saved = marker.with_name('saved-uid')
        marker.rename(saved)
        marker.symlink_to(saved.name)
    else:
        marker.chmod(0o666)
    assert helper.main(['--kiosk-account']) != 0
    assert helper.main(['--kiosk-session']) != 0
    assert state.records[-1] == 'onpc.pam kiosk identity stage=session outcome=unavailable reason=account'
    assert state.calls == []
    if marker.is_symlink():
        marker.unlink()
        saved.rename(marker)
    marker.write_text('12345\n')
    marker.chmod(0o600)
    assert helper.main(['--kiosk-account']) == helper.main(['--kiosk-session']) == 0


@pytest.fixture
def sddm_route(routing, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / 'broker'))
    from oh_no_parent_control import desktops, greeter_return

    helper, _state = routing
    main = tmp_path / 'etc/sddm.conf'
    dropin = main.parent / 'sddm.conf.d/90-oh-no-parent-control.conf'
    launcher, gate = tmp_path / 'wayland-session', tmp_path / 'session-gate'
    hooks = tmp_path / 'plasma-hook'
    home, system_profile = tmp_path / 'home', tmp_path / 'system-profile'
    for name, value in [('SDDM_CONFIG', dropin), ('SDDM_MAIN_CONFIG', main),
                        ('SDDM_VENDOR_CONFIG', tmp_path / 'vendor'),
                        ('SDDM_SESSION_COMMAND', launcher), ('GATE', gate),
                        ('KIOSK_HOME', home), ('SYSTEM_PROFILE', system_profile)]:
        monkeypatch.setattr(helper, name, value)
    home.mkdir(mode=0o755)
    profile = home / '.profile'
    profile.write_text('# Stock useradd profile\n')
    profile.chmod(0o644)
    monkeypatch.setattr(helper.pwd, 'getpwnam', lambda name: SimpleNamespace(
        pw_name=name, pw_uid=os.getuid() or 12345, pw_dir=str(home), pw_shell=str(helper.NOLOGIN)))
    # The protected home and ownership record represent an ordinary station
    # UID even when this test happens to run as root.
    uid = os.getuid() or 12345
    (helper.OWNERSHIP_ROOT / helper.KIOSK_OWNERSHIP).write_text(f'{uid}\n')
    for name in ('SDDM', 'PLASMA_LOGIN'):
        monkeypatch.setattr(desktops, name, replace(getattr(desktops, name), hooks=hooks))
    overrides, vendor = tmp_path / 'wayland-local', tmp_path / 'wayland-vendor'
    for path in (overrides, vendor):
        path.mkdir(mode=0o755)
    monkeypatch.setattr(greeter_return, 'WAYLAND_SESSION_DIRS', (overrides, vendor))
    protected = {*tmp_path.parents, tmp_path}
    lstat = Path.lstat

    def trusted_lstat(path):
        if path in protected:
            return SimpleNamespace(st_uid=os.getuid(), st_gid=os.getgid(), st_mode=stat.S_IFDIR | 0o755)
        if path == home:
            return SimpleNamespace(st_uid=uid, st_mode=lstat(path).st_mode)
        return lstat(path)

    monkeypatch.setattr(Path, 'lstat', trusted_lstat)
    entry_file = overrides / 'plasma.desktop'
    command = os.fsencode(gate) + b' startplasma-wayland'
    entry_file.write_bytes(b'[Desktop Entry]\nExec=' + command + b'\nX-Oh-No-Parent-Control-Gate=true\n')
    entry_file.chmod(0o644)
    kiosk_file = vendor / 'oh-no-parent-control.desktop'
    kiosk_file.write_bytes(b'[Desktop Entry]\nExec=' + os.fsencode(gate) + b'\n')
    kiosk_file.chmod(0o644)
    process = tmp_path / 'sddm-helper'
    process.mkdir(mode=0o755)
    process.chmod(0o755)
    (process / 'cmdline').write_bytes(b'\0'.join((b'sddm-helper', b'--socket', b'/private', b'--id', b'1',
                                                b'--user', helper.KIOSK_USER.encode(), b'--start',
                                                command, b'')))
    monkeypatch.setattr(greeter_return, '_helper_origin', lambda _manager: (process, 50, 250))
    monkeypatch.setenv('PAM_SERVICE', 'sddm')
    monkeypatch.setenv('ONPC_PAM_UID', str(uid))
    monkeypatch.setenv('DESKTOP_SESSION', 'plasma')
    monkeypatch.setattr(greeter_return.Gio, 'bus_get_sync', lambda *_: SimpleNamespace())
    monkeypatch.setattr(greeter_return, '_call', lambda *_: ([],))
    # Match installed permissions even on hosts with a group-writable umask.
    main.parent.mkdir(mode=0o755)
    dropin.parent.mkdir(mode=0o755)
    payload = ROOT / 'data/sddm.conf.d/90-oh-no-parent-control.conf'
    dropin.write_text(payload.read_text())
    dropin.chmod(0o644)
    for path in (launcher, gate, hooks):
        path.touch(mode=0o755)
        path.chmod(0o755)
    main.write_text('[X11]\nSessionCommand=/vendor/x11-session\n[General]\nDisplayServer=x11\n')
    main.chmod(0o644)
    return helper, dropin, main


@pytest.mark.parametrize('service', ['sddm', 'plasmalogin'])
def test_plasma_station_can_open_with_only_logind(sddm_route, monkeypatch, service):
    from oh_no_parent_control import greeter_return

    helper, _dropin, _main = sddm_route
    calls = []

    def logind(_connection, destination, path, interface, method, *parameters):
        assert destination == greeter_return.LOGIN
        calls.append(method)
        if method == 'GetAll':
            return (session,)
        assert method == 'ListSessions'
        return ((('42', int(os.environ['ONPC_PAM_UID']), 'station', 'seat0', '/session/42'),),)

    session = {'Class': 'manager', 'State': 'active'}
    monkeypatch.setattr(greeter_return, '_call', logind)
    monkeypatch.setenv('PAM_SERVICE', service)
    if service == 'plasmalogin':
        monkeypatch.setenv('DESKTOP_SESSION', str(greeter_return.WAYLAND_SESSION_DIRS[0] / 'plasma.desktop'))
    for stage in ('account', 'session'):
        assert helper.main([f'--kiosk-{stage}']) == 0
    assert calls == ['ListSessions', 'GetAll'] * 2
    session.update(Class='user')
    assert helper.main(['--kiosk-account']) != 0
    session.update(State='closing')
    assert helper.main(['--kiosk-account']) == 0


def test_sddm_route_requires_package_identity_and_effective_wayland_binding(sddm_route, monkeypatch):
    from oh_no_parent_control import greeter_return

    helper, dropin, main = sddm_route
    assert helper.main(['--kiosk-account']) == helper.main(['--kiosk-session']) == 0

    # SDDM reads a legacy section alias and even snippets without a .conf suffix.
    conflict = dropin.with_name('99-local')
    conflict.write_text('[WaylandDisplay]\nSessionCommand=/vendor/custom-session # local\n')
    conflict.chmod(0o644)
    assert helper.main(['--kiosk-account']) != 0
    conflict.unlink()
    with main.open('a') as settings:
        settings.write('[Wayland]\nSessionCommand=/vendor/custom-session\n')
    assert helper.main(['--kiosk-session']) != 0
    main.unlink()
    assert helper.main(['--kiosk-account']) == 0
    with monkeypatch.context() as changes:
        changes.setenv('ONPC_PAM_UID', '23456')
        assert helper.main(['--kiosk-account']) != 0
    with monkeypatch.context() as changes:
        changes.setattr(greeter_return, 'helper_attempt', lambda *_: (None, 250))
        assert helper.main(['--kiosk-account']) != 0
    selected = greeter_return.WAYLAND_SESSION_DIRS[0] / 'plasma.desktop'
    selected.write_text(selected.read_text().replace('Gate=true', 'Gate=false'))
    assert helper.main(['--kiosk-session']) != 0
    selected.write_text(selected.read_text().replace('Gate=false', 'Gate=true').replace('startplasma', 'changed'))
    assert helper.main(['--kiosk-session']) != 0
    monkeypatch.setenv('PAM_SERVICE', 'sddm-autologin')
    assert helper.main(['--kiosk-account']) != 0


@pytest.mark.parametrize('service', ['sddm', 'plasmalogin'])
def test_plasma_station_rejects_the_old_dedicated_entry(sddm_route, monkeypatch, service):
    from oh_no_parent_control import desktops, greeter_return

    helper, _, _ = sddm_route
    monkeypatch.setattr(greeter_return, 'helper_attempt', lambda *_: (os.fsencode(helper.GATE), 250))
    monkeypatch.setenv('PAM_SERVICE', service)
    selection = desktops.KIOSK_DESKTOP
    if service == 'plasmalogin':
        selection = str(greeter_return.WAYLAND_SESSION_DIRS[1] / f'{selection}.desktop')
    monkeypatch.setenv('DESKTOP_SESSION', selection)
    assert helper.main(['--kiosk-account']) != 0
    assert helper.main(['--kiosk-session']) != 0


def test_station_rejects_unsafe_profile_or_missing_hook(sddm_route):
    from oh_no_parent_control import desktops

    helper, _, _ = sddm_route
    profile = helper.KIOSK_HOME / '.profile'
    profile.chmod(0o666)
    assert helper.main(['--kiosk-account']) != 0
    profile.chmod(0o644)
    profile.rename(profile.with_name('saved'))
    profile.symlink_to('saved')
    assert helper.main(['--kiosk-account']) != 0
    profile.unlink()
    assert helper.main(['--kiosk-account']) == 0
    desktops.SDDM.hooks.unlink()
    assert helper.main(['--kiosk-account']) != 0


def test_station_rejects_an_old_selection_and_preserves_an_unwrapped_entry(sddm_route, monkeypatch):
    from oh_no_parent_control import greeter_return

    helper, _, _ = sddm_route
    monkeypatch.setenv('PAM_SERVICE', 'plasmalogin')
    overrides, vendor = greeter_return.WAYLAND_SESSION_DIRS
    monkeypatch.setenv('DESKTOP_SESSION', str(vendor / 'plasma.desktop'))
    assert helper.main(['--kiosk-session']) != 0
    selected = overrides / 'plasma.desktop'
    monkeypatch.setenv('DESKTOP_SESSION', str(selected))
    assert helper.main(['--kiosk-session']) == 0
    unwrapped = b'[Desktop Entry]\nExec=startplasma-wayland\n'
    selected.write_bytes(unwrapped)
    assert helper.main(['--kiosk-session']) != 0
    monkeypatch.setattr(greeter_return, 'helper_attempt', lambda *_: (b'startplasma-wayland', 250))
    assert helper.main(['--kiosk-account']) != 0
    assert selected.read_bytes() == unwrapped


@pytest.mark.parametrize('contents', [
    '\ufeff[Wayland]\n\ufeffSessionCommand=/vendor/custom-session\n',
    '[Wayland]\n\x1c[X11]\nSessionCommand=/vendor/custom-session\n',
])
def test_sddm_route_refuses_overrides_seen_by_qt(sddm_route, contents):
    helper, dropin, _main = sddm_route
    local = dropin.with_name('99-local')
    local.write_text(contents, encoding='utf-8')
    local.chmod(0o644)
    assert helper.main(['--kiosk-account']) != 0


def test_sddm_route_allows_trusted_group_writes_to_local_config(sddm_route, monkeypatch):
    helper, dropin, _main = sddm_route
    theme = dropin.with_name('theme.conf')
    theme.write_text('[Theme]\nCurrent=breeze\n')
    theme.chmod(0o664)
    trusted_gid = theme.stat().st_gid
    monkeypatch.setattr(helper, '_OWNER_GID', trusted_gid)
    assert helper.main(['--kiosk-account']) == 0
    monkeypatch.setattr(helper, '_OWNER_GID', trusted_gid + 1)
    # Changing the trusted group can also affect the separate UID marker's
    # parent directories. Check the refusal of the theme file itself.
    with pytest.raises(ValueError, match='^unsafe SDDM configuration$'):
        helper.verify_sddm_configuration()
    monkeypatch.setattr(helper, '_OWNER_GID', dropin.parent.stat().st_gid)
    theme.chmod(0o644)
    dropin.parent.chmod(0o775)
    assert helper.main(['--kiosk-account']) == 0
    dropin.parent.chmod(0o777)
    assert helper.main(['--kiosk-account']) != 0


def test_sddm_install_refuses_to_override_native_greeter_choice(sddm_route):
    helper, dropin, main = sddm_route
    stock = dropin.with_name('10-wayland.conf')
    stock.write_text('[General]\nDisplayServer=wayland\n')
    stock.chmod(0o644)
    assert helper.main(['--verify-sddm-configuration']) == 0
    main.write_text('[General]\nDisplayServer=wayland\n')
    assert helper.main(['--preflight-sddm-configuration']) != 0
    assert main.read_text() == '[General]\nDisplayServer=wayland\n'


def test_sddm_station_theme_selection_preserves_local_overrides(sddm_route, capsys):
    helper, dropin, main = sddm_route
    stock = dropin.with_name('20-kubuntu.conf')
    stock.write_text('[Theme]\nCurrent=kubuntu\n')
    stock.chmod(0o644)
    assert helper.main(['--preflight-sddm-configuration']) == 0
    assert capsys.readouterr().out.strip() == 'kubuntu'
    with dropin.open('a') as config:
        config.write('[Theme]\nCurrent=.oh-no-parent-control/kubuntu\n')
    assert helper.main(['--verify-sddm-configuration']) == 0
    assert capsys.readouterr().out.strip() == 'kubuntu'
    stock.unlink()
    for override in (main, dropin.with_name('99-local.conf')):
        override.write_text('[Theme]\nCurrent=breeze\n')
        override.chmod(0o644)
        assert helper.main(['--preflight-sddm-configuration']) == 0
        assert capsys.readouterr().out == ''
        override.unlink()
    assert helper.main(['--kiosk-account']) == 0


def test_sddm_installer_respects_vendor_theme_and_custom_directory(sddm_route, capsys):
    helper, dropin, _main = sddm_route
    helper.SDDM_VENDOR_CONFIG.mkdir()
    vendor = helper.SDDM_VENDOR_CONFIG / 'defaults.conf'
    vendor.write_text('[Theme]\nCurrent=custom\n')
    vendor.chmod(0o644)
    assert helper.main(['--preflight-sddm-configuration']) == 0
    assert capsys.readouterr().out == ''
    local = dropin.with_name('20-desktop.conf')
    local.write_text('[Theme]\nCurrent=breeze\n')
    local.chmod(0o644)
    assert helper.main(['--preflight-sddm-configuration']) == 0
    assert capsys.readouterr().out.strip() == 'breeze'
    vendor.write_text('[Theme]\nThemeDir=/other\n')
    assert helper.main(['--preflight-sddm-configuration']) == 0
    assert capsys.readouterr().out == ''
    assert helper.main(['--kiosk-account']) == 0


@pytest.fixture(scope='module')
def compiled(tmp_path_factory):
    directory = tmp_path_factory.mktemp('onpc-prepared-pam')
    module, runtime = directory / 'product.so', directory / 'runtime.so'
    helper = directory / 'helper'
    identities = directory / 'station.c'
    identities.write_text('''#include <pwd.h>
#include <stdlib.h>
#include <string.h>
int __real_getpwnam_r(const char *, struct passwd *, char *, size_t, struct passwd **);
int __wrap_getpwnam_r(const char *name, struct passwd *entry, char *buffer, size_t size,
                    struct passwd **result) {
    if (strcmp(name, "kiosk-canary") != 0)
        return __real_getpwnam_r(name, entry, buffer, size, result);
    entry->pw_name = (char *) name;
    entry->pw_uid = getenv("TEST_STATION_CHANGED_UID") == NULL ? 12345 : 23456;
    *result = entry;
    return 0;
}
''')
    common = ['cc', '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror']
    subprocess.run([*common, f'-DLOGIN_CHECK_PATH="{helper}"', f'-DSESSION_LIMIT_CHECK_PATH="{helper}"',
                    '-DKIOSK_ACCOUNT_NAME="kiosk-canary"',
                    f'-DKIOSK_ADMISSION_LOCK="{directory / "admission"}"',
                    f'-DKIOSK_ADMISSION_DISABLED="{directory / "removing"}"',
                    f'-DKIOSK_UID_MARKER="{directory / "marker"}"',
                    f'-DKIOSK_ADMISSION_LOCK_OWNER={os.getuid()}', '-DKIOSK_LOGIN_TIMEOUT_SECONDS=1',
                    '-DKIOSK_ADMISSION_TIMEOUT_SECONDS=1',
                    '-Wl,--wrap=getpwnam_r',
                    '-o', str(module), str(PAM_MODULE), str(identities), '-lpam'],
                   check=True, capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors())
    subprocess.run([*common, '-o', str(runtime), str(ROOT / 'tests/support/pam_runtime_fixture.c'), '-lpam'],
                   check=True, capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors())
    helper.write_text('''#!/usr/bin/python3 -I
import json, os, pathlib, sys, time
directory = pathlib.Path(__file__).parent
with (directory / 'calls').open('a') as stream:
    stream.write(json.dumps([sys.argv[1:], dict(os.environ)]) + '\\n')
status = int((directory / 'status').read_text())
if status == 99:
    time.sleep(10)
sys.exit(status)
''')
    helper.chmod(0o700)
    return directory, module, runtime


@pytest.fixture
def native(compiled, tmp_path):
    directory, module, runtime = compiled
    (directory / 'calls').write_text('')
    (directory / 'status').write_text('0')
    for name in ('admission', 'removing'):
        (directory / name).unlink(missing_ok=True)
    marker = directory / 'marker'
    marker.write_text('12345\n')
    marker.chmod(0o600)
    pam = load_private_pam(directory)

    class Conversation(ctypes.Structure):
        _fields_ = [('conv', ctypes.c_void_p), ('data', ctypes.c_void_p)]

    pam.pam_start_confdir.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(Conversation),
                                    ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
    for name in ('pam_authenticate', 'pam_setcred', 'pam_acct_mgmt', 'pam_open_session', 'pam_close_session', 'pam_end'):
        getattr(pam, name).argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_putenv.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    pam.pam_getenv.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    pam.pam_getenv.restype = ctypes.c_char_p
    pam.pam_set_item.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p]

    @contextmanager
    def transaction(user='kiosk-canary', service='gdm-password', transport='wayland', stack=None,
                    session_class='user'):
        (tmp_path / service).write_text(stack if stack is not None else
            f'account required {module} kiosk\nsession required {module} kiosk\n')
        handle, conversation = ctypes.c_void_p(), Conversation()
        assert pam.pam_start_confdir(service.encode(), user.encode(), ctypes.byref(conversation),
                                    str(tmp_path).encode(), ctypes.byref(handle)) == 0
        try:
            if transport is not None:
                assert pam.pam_putenv(handle, f'XDG_SESSION_TYPE={transport}'.encode()) == 0
            if session_class is not None:
                assert pam.pam_putenv(handle, f'XDG_SESSION_CLASS={session_class}'.encode()) == 0
            yield handle
        finally:
            assert pam.pam_end(handle, 0) == 0

    return SimpleNamespace(directory=directory, module=module, runtime=runtime, pam=pam, transaction=transaction,
                           calls=lambda: [json.loads(line) for line in (directory / 'calls').read_text().splitlines()])


def test_native_account_session_binding_and_exact_environment(native, monkeypatch):
    monkeypatch.setenv('XDG_SESSION_TYPE', 'process-poison')
    monkeypatch.setenv('PYTHONPATH', 'process-poison')
    with native.transaction(transport=None) as handle:
        assert native.pam.pam_open_session(handle, 0) != 0
        assert native.pam.pam_acct_mgmt(handle, 0) == 0
        assert native.pam.pam_open_session(handle, 0) == 0
    calls = native.calls()
    assert [call[0] for call in calls] == [['--kiosk-account'], ['--kiosk-session']]
    # Python may inject locale coercion state, so check the privileged inputs
    # and absence of caller injection separately from that runtime detail.
    for _arguments, environment in calls:
        assert environment['PAM_USER'] == 'kiosk-canary'
        assert environment['PAM_SERVICE'] == 'gdm-password'
        assert 'XDG_SESSION_TYPE' not in environment
        assert environment['PATH'] == '/usr/sbin:/usr/bin:/sbin:/bin'
        assert 'PYTHONPATH' not in environment


def test_plasma_native_factor_stack_supports_an_absolute_vendor_path(native, tmp_path):
    vendor = tmp_path / 'native-password'
    vendor.write_text('auth sufficient pam_permit.so\naccount required pam_deny.so\n')
    template = (PROFILES / 'oh-no-parent-control-plasma-locker').read_text()
    stack = template.replace('@NATIVE_SERVICE@', str(vendor))
    # The real libpam checks the absolute substack and includes. Stand in for
    # the outer locker process's exemption while preserving each next callback.
    stack = stack.replace('pam_oh_no_parent_control.so locker\n', 'pam_permit.so\n').replace(
        'success=done ignore=ignore default=die', 'success=ok')
    stack = stack.replace('pam_oh_no_parent_control.so locker-finish', 'pam_deny.so')
    with native.transaction(service='kde', stack=stack) as handle:
        assert native.pam.pam_authenticate(handle, 0) != 0
        assert native.pam.pam_acct_mgmt(handle, 0) != 0
    stack = stack.replace('default=die] pam_deny.so', 'default=ok] pam_permit.so')
    with native.transaction(service='kde', stack=stack) as handle:
        assert native.pam.pam_authenticate(handle, 0) == 0


def plasma_station_stack(native, *, auth='pam_permit.so'):
    # Supply the native PAM result independently of the product's hooks.
    return (f'auth requisite {auth}\n'
            f'account requisite {native.module} reset\n'
            f'account requisite {native.runtime} unix\n'
            f'account required {native.module} kiosk\n'
            f'session requisite {native.module} kiosk\n'
            f'session required {native.runtime} register\n')


@pytest.mark.parametrize('service', ['sddm', 'plasmalogin'])
def test_plasma_station_passwordless_entry_registers_confined_wayland_identity(native, service):
    with native.transaction(service=service, stack=plasma_station_stack(native)) as handle:
        for setting in (b'DESKTOP_SESSION=plasma', b'XDG_SESSION_DESKTOP=KDE', b'XDG_CURRENT_DESKTOP=KDE'):
            assert native.pam.pam_putenv(handle, setting) == 0
        assert native.pam.pam_authenticate(handle, 0) == 0
        assert native.pam.pam_acct_mgmt(handle, 0) == 0
        assert native.pam.pam_setcred(handle, 2) == 0  # PAM_ESTABLISH_CRED
        assert native.pam.pam_open_session(handle, 0) == 0
        assert native.pam.pam_getenv(handle, b'XDG_SESSION_TYPE') == b'wayland'
        assert native.pam.pam_getenv(handle, b'DESKTOP_SESSION') == b'oh-no-parent-control'
        assert native.pam.pam_getenv(handle, b'XDG_SESSION_DESKTOP') == b'oh-no-parent-control'
        assert native.pam.pam_getenv(handle, b'XDG_CURRENT_DESKTOP') == b'GNOME-Kiosk:GNOME'
        assert native.pam.pam_getenv(handle, b'ONPC_TEST_REGISTERED') == b'yes'
        with (native.directory / 'admission').open('rb') as lifecycle:
            with pytest.raises(BlockingIOError):
                fcntl.flock(lifecycle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert [arguments for arguments, _env in native.calls()] == [
        ['--kiosk-account'], ['--kiosk-session']]
    assert all(env['ONPC_PAM_UID'] == '12345' for _arguments, env in native.calls())
    assert 'DESKTOP_SESSION' not in native.calls()[0][1]
    assert native.calls()[1][1]['DESKTOP_SESSION'] == 'plasma'


@pytest.mark.parametrize('transport,session_class', [('x11', 'user'), (None, 'user'), ('wayland', 'greeter')])
def test_plasma_station_cannot_open_another_transport_or_class(native, transport, session_class):
    with native.transaction(service='sddm', stack=plasma_station_stack(native),
                            transport=transport, session_class=session_class) as handle:
        assert native.pam.pam_authenticate(handle, 0) == native.pam.pam_acct_mgmt(handle, 0) == 0
        assert native.pam.pam_setcred(handle, 2) == 0
        assert native.pam.pam_open_session(handle, 0) != 0
        assert native.pam.pam_getenv(handle, b'ONPC_TEST_REGISTERED') is None
    assert [arguments for arguments, _env in native.calls()] == [['--kiosk-account']]


def test_plasma_station_rejects_missing_or_changed_handle_binding(native, monkeypatch):
    stack = plasma_station_stack(native)
    # Changing PAM_SERVICE reloads the stack. Give both services the same
    # real hooks and keep the module's cleanup callbacks loaded until pam_end.
    with (native.transaction(service='plasmalogin', stack=stack) as other,
          native.transaction(service='sddm', stack=stack) as handle):
        assert native.pam.pam_authenticate(other, 0) == 0
        assert native.pam.pam_authenticate(handle, 0) == 0
        assert native.pam.pam_open_session(handle, 0) != 0
        assert native.pam.pam_acct_mgmt(handle, 0) == 0
        monkeypatch.setenv('TEST_STATION_CHANGED_UID', 'true')
        assert native.pam.pam_open_session(handle, 0) != 0
        monkeypatch.delenv('TEST_STATION_CHANGED_UID')
        assert native.pam.pam_acct_mgmt(handle, 0) == 0
        assert native.pam.pam_set_item(handle, 1, b'plasmalogin') == 0  # PAM_SERVICE
        assert native.pam.pam_open_session(handle, 0) == 14  # PAM_SESSION_ERR
        assert native.pam.pam_getenv(handle, b'ONPC_TEST_REGISTERED') is None


def test_native_station_respects_denials_and_revokes_proof_on_reset(native):
    with native.transaction(service='sddm', stack=plasma_station_stack(native, auth='pam_deny.so')) as handle:
        assert native.pam.pam_authenticate(handle, 0) != 0
    stack = plasma_station_stack(native)
    with native.transaction(service='sddm', stack=stack) as handle:
        assert native.pam.pam_authenticate(handle, 0) == native.pam.pam_acct_mgmt(handle, 0) == 0
        assert native.pam.pam_putenv(handle, b'ONPC_TEST_FAILURE=unix') == 0
        assert native.pam.pam_acct_mgmt(handle, 0) != 0
        assert native.pam.pam_open_session(handle, 0) != 0
    with native.transaction(service='sddm', user='ordinary', stack=stack) as handle:
        assert native.pam.pam_authenticate(handle, 0) == native.pam.pam_acct_mgmt(handle, 0) == 0


def test_plasma_station_serializes_admission_with_its_existing_uid_marker(native):
    stack = plasma_station_stack(native)
    marker = native.directory / 'marker'
    marker.unlink()
    with native.transaction(service='sddm', stack=stack) as handle:
        assert native.pam.pam_acct_mgmt(handle, 0) != 0
    marker.write_text('12345\n')
    marker.chmod(0o600)
    with native.transaction(service='sddm', stack=stack) as first:
        assert native.pam.pam_acct_mgmt(first, 0) == 0
        with native.transaction(service='plasmalogin', stack=stack) as second:
            assert native.pam.pam_acct_mgmt(second, 0) != 0
    with native.transaction(service='plasmalogin', stack=stack) as second:
        assert native.pam.pam_acct_mgmt(second, 0) == 0


def test_station_session_cannot_recreate_a_missing_admission_lease(native):
    with native.transaction(service='plasmalogin', stack=plasma_station_stack(native)) as handle:
        assert native.pam.pam_acct_mgmt(handle, 0) == 0
        lease = native.directory / 'admission'
        lease.unlink()
        assert native.pam.pam_open_session(handle, 0) != 0
        assert native.pam.pam_getenv(handle, b'ONPC_TEST_REGISTERED') is None
        assert not lease.exists()


@pytest.mark.parametrize('status,expected', [(1, 6), (2, 4), (99, 4)])
def test_native_denial_operational_error_timeout_and_fresh_retry(native, status, expected):
    (native.directory / 'status').write_text(str(status))
    with native.transaction() as handle:
        assert native.pam.pam_acct_mgmt(handle, 0) == expected
        assert native.pam.pam_open_session(handle, 0) != 0
    (native.directory / 'status').write_text('0')
    with native.transaction() as handle:
        assert native.pam.pam_acct_mgmt(handle, 0) == native.pam.pam_open_session(handle, 0) == 0


def test_later_failed_account_check_revokes_handle_session_binding(native):
    with native.transaction() as handle:
        assert native.pam.pam_acct_mgmt(handle, 0) == 0
        (native.directory / 'status').write_text('1')
        assert native.pam.pam_acct_mgmt(handle, 0) != 0
        assert native.pam.pam_open_session(handle, 0) != 0


@pytest.mark.parametrize('user,service,allowed', [
    ('kiosk-canary', 'systemd-user', True), ('kiosk-canary', 'su-l', False),
    ('kiosk-canary', 'gdm-autologin', True), ('kiosk-canary', 'adjacent-graphical', True),
    ('kiosk-canary', 'sddm-autologin', False), ('kiosk-canary', 'plasmalogin-autologin', False),
    ('ordinary', 'su-l', True), ('ordinary', 'sshd', True),
    ('ordinary', 'polkit-1', True), ('root', 'sudo', True),
])
def test_native_service_scope_and_ordinary_user_control(native, user, service, allowed):
    with native.transaction(user=user, service=service) as handle:
        assert (native.pam.pam_acct_mgmt(handle, 0) == 0) is allowed
        assert (native.pam.pam_open_session(handle, 0) == 0) is allowed
    calls = native.calls()
    if user == 'kiosk-canary' and allowed and service != 'systemd-user':
        assert [call[0] for call in calls] == [['--kiosk-account'], ['--kiosk-session']]
        assert all(environment['PAM_SERVICE'] == service for _arguments, environment in calls)
    else:
        assert calls == []
    assert (native.directory / 'admission').exists() is (user == 'kiosk-canary' and allowed)


@pytest.mark.parametrize('service', ['gdm-password', 'systemd-user'])
@pytest.mark.parametrize('existing', [False, True])
def test_removal_exclusion_spans_close_until_pam_end_and_releases(native, service, existing):
    path = native.directory / 'admission'
    if existing:
        path.touch(mode=0o600)
    with native.transaction(service=service) as handle:
        assert native.pam.pam_acct_mgmt(handle, 0) == native.pam.pam_open_session(handle, 0) == 0
        assert native.pam.pam_close_session(handle, 0) == 0
        identity = path.stat()
        leases = []
        # Observe only this process's real held inode, before opening the
        # lifecycle competitor. Both acquisition paths must avoid requesting
        # SELinux write authority while retaining the removal exclusion.
        for name in os.listdir('/proc/self/fd'):
            try:
                opened = os.fstat(int(name))
            except OSError:
                continue
            if (opened.st_dev, opened.st_ino) == (identity.st_dev, identity.st_ino):
                leases.append(int(name))
        assert len(leases) == 1
        assert fcntl.fcntl(leases[0], fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY
        with path.open('rb') as owner:
            with pytest.raises(BlockingIOError):
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with path.open('rb') as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with native.transaction(service=service) as handle:
            start = time.monotonic()
            assert native.pam.pam_acct_mgmt(handle, 0) != 0
            assert 0.9 <= time.monotonic() - start < 2
            start = time.monotonic()
            assert native.pam.pam_open_session(handle, 0) != 0
            assert 0.9 <= time.monotonic() - start < 2
        # A busy kiosk lifecycle must not delay or deny ordinary account PAM.
        calls = native.calls()
        with native.transaction(user='ordinary') as handle:
            assert native.pam.pam_acct_mgmt(handle, 0) == native.pam.pam_open_session(handle, 0) == 0
        assert native.calls() == calls
        assert (path.stat().st_dev, path.stat().st_ino) == (identity.st_dev, identity.st_ino)


@pytest.mark.parametrize('change', [None, 'replace', 'mode', 'marker'])
def test_native_waits_for_transient_writer_then_checks_same_lease(native, change):
    path = native.directory / 'admission'
    path.touch(mode=0o600)
    before = path.stat()
    original = native.directory / 'original'
    marker = native.directory / 'removing'
    with path.open('rb') as owner, native.transaction() as handle:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def release_writer():
            try:
                time.sleep(0.15)
                if change == 'replace':
                    path.rename(original)
                    path.touch(mode=0o600)
                elif change == 'mode':
                    path.chmod(0o640)
                elif change == 'marker':
                    marker.write_text('removing\n')
            finally:
                fcntl.flock(owner, fcntl.LOCK_UN)

        # The private writer thread is joined before touching its descriptor,
        # ending PAM or leaving this test's private module fixture.
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(release_writer)
            start = time.monotonic()
            result = native.pam.pam_acct_mgmt(handle, 0)
            elapsed = time.monotonic() - start
            future.result(timeout=5)
        assert 0.1 <= elapsed < 1
        assert (result == 0) is (change is None)
        if change is None:
            assert native.pam.pam_open_session(handle, 0) == 0
            assert [call[0] for call in native.calls()] == [['--kiosk-account'], ['--kiosk-session']]
            # The recovered login retains its shared lease through PAM end.
            with path.open('rb') as competitor:
                with pytest.raises(BlockingIOError):
                    fcntl.flock(competitor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            assert native.calls() == []
    if change == 'replace':
        assert (original.stat().st_dev, original.stat().st_ino) == (before.st_dev, before.st_ino)
        original.unlink()
    else:
        after = path.stat()
        assert (after.st_dev, after.st_ino) == (before.st_dev, before.st_ino)
        assert after.st_mode & 0o7777 == (0o640 if change == 'mode' else 0o600)
        assert marker.exists() is (change == 'marker')


@pytest.mark.parametrize('change', ['replace', 'symlink', 'hardlink', 'mode', 'marker'])
def test_retained_lease_refuses_changed_identity_without_repair(native, change):
    path = native.directory / 'admission'
    with native.transaction(service='systemd-user') as handle:
        assert native.pam.pam_acct_mgmt(handle, 0) == 0
        if change in ('replace', 'symlink'):
            path.rename(native.directory / 'original')
            if change == 'replace':
                path.touch(mode=0o600)
            else:
                path.symlink_to(native.directory / 'original')
        elif change == 'hardlink':
            os.link(path, native.directory / 'sibling')
        elif change == 'mode':
            path.chmod(0o640)
        else:
            (native.directory / 'removing').write_text('removing\n')
        assert native.pam.pam_open_session(handle, 0) != 0
    # No child or handle survives cleanup; fixture deletes only its own files.
    for name in ('original', 'sibling'):
        (native.directory / name).unlink(missing_ok=True)


@pytest.mark.parametrize('mask', [0o077, 0o777])
def test_new_native_lease_mode_ignores_umask_without_changing_it(native, mask):
    # Prepare the private readable PAM configuration before exercising the
    # module under an inherited restrictive mask.
    with native.transaction(service='systemd-user') as handle:
        previous = os.umask(mask)
        try:
            assert native.pam.pam_open_session(handle, 0) == 0
            assert (native.directory / 'admission').stat().st_mode & 0o7777 == 0o600
            assert os.umask(mask) == mask
        finally:
            os.umask(previous)


def test_existing_native_lease_is_not_repaired_or_unlinked(native):
    path = native.directory / 'admission'
    path.touch(mode=0o644)
    before = path.stat()
    with native.transaction(service='systemd-user') as handle:
        assert native.pam.pam_acct_mgmt(handle, 0) != 0
        assert native.pam.pam_open_session(handle, 0) != 0
    after = path.stat()
    assert (before.st_dev, before.st_ino, before.st_mode) == (after.st_dev, after.st_ino, after.st_mode)


# A limited child signs in only through GDM; polkit is the one other service it passes.
@pytest.mark.parametrize('service,expected', [('gdm-password', 'infinity'), ('polkit-1', '1')])
@pytest.mark.parametrize('denied', [False, True])
def test_ordinary_runtime_cap_preserves_other_resources_and_account_denial(native, service, expected, denied):
    stack = (f'account required {native.runtime} memory seed=1{" expired" if denied else ""}\n'
             f'account required {native.module}\nsession required {native.runtime} {expected}\n')
    with native.transaction(user='ordinary', service=service, stack=stack) as handle:
        assert (native.pam.pam_acct_mgmt(handle, 0) == 0) is (not denied)
        if not denied:
            assert native.pam.pam_open_session(handle, 0) == 0
    # A sign-in through GDM runs the account check. Other services do not.
    assert [arguments for arguments, _environment in native.calls()] == (
        [['--account']] if service == 'gdm-password' else [])


@pytest.mark.parametrize('service', ['gdm-password', 'sshd', 'sudo', 'polkit-1'])
# Only confirmed exhaustion (6) is account expiry. A startup error (1)
# fails the check. The account step decides an unpaired route (3).
@pytest.mark.parametrize('status,expected', [(0, 0), (6, 13), (1, 4), (2, 4), (3, 0)])
def test_ordinary_authentication_time_status_and_vendor_denial(native, service, status, expected):
    (native.directory / 'status').write_text(str(status))
    stack = f'auth required {native.module}\nauth required pam_permit.so\n'
    with native.transaction(user='ordinary', service=service, stack=stack) as handle:
        assert native.pam.pam_authenticate(handle, 0) == expected
    with native.transaction(user='ordinary', service=service,
                            stack=f'auth required {native.module}\nauth required pam_deny.so\n') as handle:
        assert native.pam.pam_authenticate(handle, 0) != 0
    assert all(call[0] == ['--authenticate'] for call in native.calls())


@pytest.mark.parametrize('kind', ['auth', 'account'])
def test_administrator_denial_prefix_keeps_native_status_and_ordinary_positive(native, kind):
    # Use real existing identities with private PAM configuration only. The
    # installed history substitutes its reserved kiosk name for this root input.
    prefix = (f'{kind} [success=1 default=ignore] pam_succeed_if.so quiet user != root\n'
              f'{kind} requisite pam_deny.so\n')
    stack = prefix + f'{kind} required pam_permit.so\n'
    operation = native.pam.pam_authenticate if kind == 'auth' else native.pam.pam_acct_mgmt
    with native.transaction(user='root', stack=stack) as handle:
        assert operation(handle, 0) == 7  # pam_deny's PAM_AUTH_ERR, including account.
    with native.transaction(user='nobody', stack=stack) as handle:
        assert operation(handle, 0) == 0


@pytest.fixture
def ubuntu(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('prepared_distro', DISTRO_PAM)
    helper = importlib.util.module_from_spec(spec)
    exec(compile(DISTRO_PAM.read_bytes(), str(DISTRO_PAM), 'exec'), helper.__dict__)
    monkeypatch.setattr(helper, 'PAM', tmp_path / 'pam')
    monkeypatch.setattr(helper, 'VENDOR_PAM', tmp_path / 'usr/lib/pam.d')
    monkeypatch.setattr(helper, 'BASELINE', tmp_path / 'state/baseline')
    helper.PAM.mkdir()
    helper.BASELINE.parent.mkdir(mode=0o700)
    original = '# administrator comment\naccount required pam_unix.so\n'
    generated = prepared_pam_output(tmp_path, 'ubuntu')
    state = SimpleNamespace(commands=[], original=original, malcontent='enabled', no_write=False)
    for name in helper.FILES['ubuntu']:
        (helper.PAM / name).write_text(original)
    # Stand in only for privileged ownership. Keep actual type/mode validation.
    real_lstat = helper.Path.lstat

    def info(path):
        observed = real_lstat(path)
        return SimpleNamespace(st_mode=observed.st_mode, st_uid=0)

    monkeypatch.setattr(helper.Path, 'lstat', info)

    def run(arguments, *, input=None):
        state.commands.append((arguments, input))
        if 'debconf-communicate' in arguments[0]:
            return SimpleNamespace(stdout='0 unix, malcontent, systemd\n' if state.malcontent == 'enabled' else '0 unix, systemd\n')
        assert arguments[:2] == ['/usr/sbin/pam-auth-update', '--package']
        assert '--force' not in arguments and input == ''
        if not state.no_write:
            installing = '--remove' not in arguments
            for name in helper.FILES['ubuntu']:
                entry = generated[name] if installing else ''
                (helper.PAM / name).write_text(entry + original)
        return SimpleNamespace(stdout='')

    monkeypatch.setattr(helper, 'run', run)
    return helper, state


@pytest.mark.parametrize('choice', ['enabled', 'disabled'])
def test_ubuntu_install_restore_remove_preserves_baseline_and_vendor_content(ubuntu, choice):
    helper, state = ubuntu
    state.malcontent = choice
    helper.configure('ubuntu', 'install')
    assert helper.BASELINE.read_text() == choice + '\n'
    state.malcontent = 'disabled' if choice == 'enabled' else 'enabled'
    helper.configure('ubuntu', 'restore')
    assert len([command for command, _ in state.commands if 'debconf-communicate' in command[0]]) == 1
    helper.configure('ubuntu', 'remove')
    assert state.commands[-1][0][-2:] == ['--enable' if choice == 'enabled' else '--disable', 'malcontent']
    assert all((helper.PAM / name).read_text() == state.original for name in helper.FILES['ubuntu'])
    helper.configure('ubuntu', 'remove')


def test_native_pam_update_installs_sddm_hooks_in_the_effective_stack(tmp_path, monkeypatch):
    pam_update = Path('/usr/sbin/pam-auth-update')
    if not pam_update.is_file():
        pytest.skip('Ubuntu pam-auth-update is required')
    assert "'--root'" in pam_update.read_text(), 'pam-auth-update must support private fixture paths'
    system_profiles = Path('/usr/share/pam-configs')
    pam = tmp_path / 'etc/pam.d'
    installed = tmp_path / 'usr/share/pam-configs'
    pam.mkdir(parents=True)
    installed.mkdir(parents=True)
    (tmp_path / 'var/lib/pam').mkdir(parents=True)
    for name in ('unix', 'systemd'):
        (installed / name).write_bytes((system_profiles / name).read_bytes())
    for name in ('auth', 'account', 'session', 'session-noninteractive', 'password'):
        path = 'common-' + name
        (pam / path).write_bytes((Path('/usr/share/pam') / path).read_bytes())
    config = tmp_path / 'debconf.conf'
    config.write_text(f'Config: config\nTemplates: templates\n\nName: config\nDriver: File\n'
                      f'Filename: {tmp_path}/debconf-config\n\nName: templates\nDriver: File\n'
                      f'Filename: {tmp_path}/debconf-templates\n')

    def update(*arguments):
        result = subprocess.run([str(pam_update), '--root', str(tmp_path), '--package', *arguments],
                                env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C',
                                     'DEBIAN_FRONTEND': 'noninteractive', 'DEBCONF_SYSTEMRC': str(config)},
                                capture_output=True, text=True, timeout=30, pass_fds=scratch_descriptors())
        assert result.returncode == 0 and 'not updating' not in result.stderr, result.stderr

    limits = 'oh-no-parent-control-session-limits'
    kiosk = 'oh-no-parent-control-kiosk-only'
    for name in (limits, kiosk):
        (installed / name).write_bytes((PROFILES / name).read_bytes())
    (installed / limits).write_text(''.join(line for line in (installed / limits).read_text().splitlines(True)
                                           if 'locker-inner' not in line))
    # Bootstrap the distro's previous selection only inside the private root.
    # The actual product upgrade and removal below never force local changes.
    update('--force', '--enable', limits, kiosk)
    assert 'sddm-station' not in (pam / 'common-auth').read_text()
    sddm, greeter = 'oh-no-parent-control-sddm', 'oh-no-parent-control-sddm-greeter'
    fallback = 'oh-no-parent-control-sddm-fallback'
    for name in (limits, sddm, greeter, fallback):
        (installed / name).write_bytes((PROFILES / name).read_bytes())
    update('--enable', limits, kiosk, sddm, greeter, fallback)
    assert 'sddm-station' not in (pam / 'common-auth').read_text()
    native = ('@include common-account\n'
              'session required pam_loginuid.so\n@include common-session\n')
    (pam / 'sddm').write_text('auth requisite pam_nologin.so\n@include common-auth\n' +
                             native + '@include common-password\nsession required pam_env.so\n')
    (pam / 'sddm-autologin').write_text('auth required pam_permit.so\n' + native)
    (pam / 'sddm-greeter').write_text('auth required pam_permit.so\n' + native)

    def load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
        return module

    distro = load('distro_pam', DISTRO_PAM)
    monkeypatch.setattr(distro, 'PAM', pam)
    monkeypatch.setattr(distro, 'VENDOR_PAM', tmp_path / 'usr/lib/pam.d')
    load('lifecycle_migration', ROOT / 'packaging/lifecycle_migration.py')
    load('plasma', ROOT / 'packaging/plasma.py')
    desktop = load('ubuntu_plasma', ROOT / 'packaging/ubuntu_plasma.py')
    monkeypatch.setattr(desktop, 'read', lambda path: (path.stat(), path.read_bytes()))
    distro.verify('ubuntu', installed=True)
    desktop.verify_pam()
    auth = pam / 'common-auth'
    original = auth.read_text()
    restricted = original.replace('nullok', '')
    auth.write_text(restricted)
    with pytest.raises(ValueError, match='native SDDM common-auth policy'):
        desktop.verify_pam()
    assert auth.read_text() == restricted
    auth.write_text(original)
    for name, rule in (('common-auth', 'session optional pam_systemd.so'),
                       ('common-password', 'account required pam_access.so'),
                       ('common-auth', '@include vendor-stack'),
                       ('sddm-autologin', 'account [default=reset] pam_permit.so\naccount required pam_permit.so')):
        path = pam / name
        before = path.read_text()
        changed = before + '\n' + rule + '\n'
        path.write_text(changed)
        with pytest.raises(ValueError, match=name):
            desktop.verify_pam()
        assert path.read_text() == changed
        path.write_text(before)
    session = desktop.pam_entries('common-session', 'session')
    skip = session.index(distro.SESSION_CHECK) + 1
    for name, rule in (('common-session', f'session [success={skip} default=ignore] pam_succeed_if.so quiet user = test'),
                       ('common-session-noninteractive', 'session required pam_env.so'),
                       ('common-session', 'session requisite pam_oh_no_parent_control.so desktop'),
                       ('sddm', 'session optional pam_systemd.so')):
        path = pam / name
        before = path.read_text()
        path.write_text(rule + '\n' + before)
        with pytest.raises(ValueError):
            desktop.verify_pam()
        assert path.read_text() == rule + '\n' + before
        path.write_text(before)
    account = pam / 'common-account'
    original = account.read_text()
    for control in ('required', '[success=ok]', '[success=ok default=bad]', '[success=1 default=ignore]'):
        account.write_text(original.replace('pam_oh_no_parent_control.so reset',
                                            'pam_oh_no_parent_control.so reset\n'
                                            f'account {control} pam_access.so'))
        with pytest.raises(ValueError, match='unverified native|skip the product'):
            desktop.verify_pam()
    for path in (account, pam / 'sddm'):
        before = original if path == account else path.read_text()
        changed = before + '\nAccount REQUIRED pam_access.so\n'
        path.write_text(changed)
        with pytest.raises(ValueError, match='SDDM account'):
            desktop.verify_pam()
        assert path.read_text() == changed
        path.write_text(before)
    account.write_text(original + '\naccount sufficient pam_localuser.so\n')
    desktop.verify_pam()
    sss = 'account [default=bad success=ok user_unknown=ignore] pam_sss.so\n'
    account.write_text(original + '\n' + sss)
    with pytest.raises(ValueError, match='after the SDDM account decision'):
        desktop.verify_pam()
    for control in ('optional', 'sufficient'):
        account.write_text(original + f'\naccount {control} pam_unix.so\n')
        with pytest.raises(ValueError, match='after the SDDM account decision'):
            desktop.verify_pam()
    account.write_text(original)
    with (pam / 'sddm').open('r+') as stack:
        text = stack.read()
        stack.seek(0)
        stack.write('account sufficient pam_localuser.so\n' + text)
    with pytest.raises(ValueError, match='can skip the product check'):
        desktop.verify_pam()
    (pam / 'sddm').write_text('auth requisite pam_nologin.so\n@include common-auth\n' +
                             native + '@include common-password\n')
    # Exercise Ubuntu's SSS profile with the same native jump calculation
    # even on hosts where directory authentication isn't installed.
    (installed / 'sss').write_text(
        'Name: SSS authentication\nDefault: yes\nPriority: 128\n'
        'Account-Type: Additional\nAccount:\n sufficient pam_localuser.so\n'
        ' [default=bad success=ok user_unknown=ignore] pam_sss.so\n'
        'Password-Type: Primary\nPassword:\n sufficient pam_sss.so use_authtok\n')
    update('--enable', 'sss')
    desktop.verify_pam()
    password = pam / 'common-password'
    original = password.read_text()
    assert 'pam_sss.so use_authtok' in original
    for damaged in (original.replace('success=6 ', 'success=1 ', 1),
                    original.replace('pam_oh_no_parent_control.so renew', 'pam_permit.so', 1)):
        password.write_text(damaged)
        with pytest.raises(ValueError, match='password renewal'):
            desktop.verify_pam()
    password.write_text(original)
    update('--remove', limits, kiosk, sddm, greeter, fallback)
    distro.verify('ubuntu', installed=False)


def test_ubuntu_local_edit_and_failed_removal_preserve_owned_retry(ubuntu):
    helper, state = ubuntu
    helper.configure('ubuntu', 'install')
    before = {name: (helper.PAM / name).read_bytes() for name in helper.FILES['ubuntu']}
    state.no_write = True
    with pytest.raises(ValueError, match='references remain'):
        helper.configure('ubuntu', 'remove')
    assert before == {name: (helper.PAM / name).read_bytes() for name in helper.FILES['ubuntu']}
    assert helper.BASELINE.read_text() == 'enabled\n'
    state.no_write = False
    helper.configure('ubuntu', 'remove')
    state.no_write = True
    with pytest.raises(ValueError, match='not activated'):
        helper.configure('ubuntu', 'restore')
    assert all((helper.PAM / name).read_text() == state.original for name in helper.FILES['ubuntu'])


def test_ubuntu_failed_first_configuration_keeps_original_choice_for_retry(ubuntu, monkeypatch):
    helper, state = ubuntu
    command = helper.run

    def fail(arguments, *, input=None):
        if arguments[0].endswith('pam-auth-update'):
            raise subprocess.CalledProcessError(1, arguments)
        return command(arguments, input=input)

    monkeypatch.setattr(helper, 'run', fail)
    with pytest.raises(subprocess.CalledProcessError):
        helper.configure('ubuntu', 'install')
    assert helper.BASELINE.read_text() == 'enabled\n'
    assert all((helper.PAM / name).read_text() == state.original for name in helper.FILES['ubuntu'])
    monkeypatch.setattr(helper, 'run', command)
    helper.configure('ubuntu', 'install')
    helper.configure('ubuntu', 'remove')


def test_ubuntu_failed_baseline_write_leaves_no_partial_authority_or_temporary(ubuntu, monkeypatch):
    helper, state = ubuntu
    fsync = helper.os.fsync

    def failed_sync(descriptor):
        raise OSError('owned baseline write failed')

    monkeypatch.setattr(helper.os, 'fsync', failed_sync)
    with pytest.raises(OSError, match='baseline write failed'):
        helper.configure('ubuntu', 'install')
    assert not helper.BASELINE.exists()
    assert list(helper.BASELINE.parent.iterdir()) == []
    assert len(state.commands) == 1
    monkeypatch.setattr(helper.os, 'fsync', fsync)
    helper.configure('ubuntu', 'install')
    assert helper.BASELINE.read_text() == 'enabled\n'


def test_ubuntu_no_baseline_removal_does_not_invent_dependency_choice(ubuntu):
    helper, state = ubuntu
    helper.configure('ubuntu', 'remove')
    assert 'malcontent' not in state.commands[-1][0]
    assert not helper.BASELINE.exists()


@pytest.mark.parametrize('kind', ['symlink', 'directory', 'mode', 'invalid'])
def test_ubuntu_foreign_baseline_is_preserved_before_any_command(ubuntu, kind):
    helper, state = ubuntu
    if kind == 'symlink':
        helper.BASELINE.symlink_to(helper.PAM / 'common-account')
    elif kind == 'directory':
        helper.BASELINE.mkdir()
    else:
        helper.BASELINE.write_text('invalid\n' if kind == 'invalid' else 'enabled\n')
        helper.BASELINE.chmod(0o644 if kind == 'mode' else 0o600)
    with pytest.raises(ValueError, match='original PAM selection'):
        helper.configure('ubuntu', 'install')
    assert state.commands == []


def test_readiness_reads_effective_pam_and_required_installed_payload_without_writes(ubuntu, tmp_path, monkeypatch):
    helper, _state = ubuntu
    helper.configure('ubuntu', 'install')
    payload = []
    for name, mode in [('module', 0o644), ('login', 0o755), ('time', 0o755)]:
        path = tmp_path / name
        path.write_text('installed fixture')
        path.chmod(mode)
        payload.append(path)
    monkeypatch.setattr(helper, 'MODULES', {'ubuntu': payload[0]})
    monkeypatch.setattr(helper, 'LOGIN_CHECK', payload[1])
    monkeypatch.setattr(helper, 'TIME_CHECK', payload[2])
    real_stat = helper.Path.stat
    monkeypatch.setattr(helper.Path, 'stat', lambda path, **kwargs:
                        SimpleNamespace(st_mode=real_stat(path, **kwargs).st_mode, st_uid=0))
    # Arbitrary native optional callbacks are accepted without inventory.
    with (helper.PAM / 'common-session').open('a') as stream:
        stream.write('session optional pam_example.so reviewed-option\n')
    before = {path: path.read_bytes() for path in [*payload, *(helper.PAM / n for n in helper.FILES['ubuntu'])]}
    assert helper.runtime_ready('ubuntu') is None
    assert before == {path: path.read_bytes() for path in before}
    payload[1].chmod(0o644)
    with pytest.raises(ValueError, match='payload unavailable'):
        helper.runtime_ready('ubuntu')
    payload[1].chmod(0o755)
    (helper.PAM / 'common-account').write_text('account required pam_unix.so\n')
    with pytest.raises(ValueError, match='not activated'):
        helper.runtime_ready('ubuntu')


def test_selected_profiles_preserve_current_ordinary_policy_and_supported_distro_translation(tmp_path):
    spec = importlib.util.spec_from_file_location('pam_stage', ROOT / 'packaging/stage_distribution.py')
    stage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stage)
    directory = tmp_path / 'data/pam-configs'
    directory.mkdir(parents=True)
    for name in ('oh-no-parent-control-kiosk-only', 'oh-no-parent-control-session-limits'):
        contents = (PROFILES / name).read_text()
        (directory / name).write_text(contents)
    stack = stage.pam_stack(tmp_path)
    assert stack == stage.pam_stack(ROOT)
    assert 'ingroup wheel' in stack and 'ingroup sudo' not in stack
    assert stack.index('account required pam_oh_no_parent_control.so kiosk') < stack.index('service = systemd-user')
    assert 'pam_malcontent.so' in stack


@pytest.fixture
def distro_profile_machine(tmp_path, monkeypatch, distribution):
    source = DISTRO_PAM
    spec = importlib.util.spec_from_file_location('prepared_policy_verification', source)
    helper = importlib.util.module_from_spec(spec)
    exec(compile(source.read_bytes(), str(source), 'exec'), helper.__dict__)
    monkeypatch.setattr(helper, 'PAM', tmp_path / 'pam')
    monkeypatch.setattr(helper, 'VENDOR_PAM', tmp_path / 'usr/lib/pam.d')
    helper.PAM.mkdir()
    for name, contents in prepared_pam_output(tmp_path, distribution).items():
        (helper.PAM / name).write_text(contents)
    return helper


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
@pytest.mark.parametrize('kind,index', [('auth', index) for index in range(3)] +
                         [('account', index) for index in range(6)])
def test_distro_policy_omission_cannot_pass_configuration_readiness(distro_profile_machine, distribution, kind, index):
    helper = distro_profile_machine
    path = helper.PAM / (f'common-{kind}' if distribution == 'ubuntu' else 'password-auth')
    before = path.read_text()
    removed = helper.time_policy(distribution)[kind][index]
    assert before.count(removed + '\n') == 1
    path.write_text(before.replace(removed + '\n', ''))
    with pytest.raises(ValueError, match='not activated'):
        helper.verify(distribution, installed=True)
    assert path.read_text() == before.replace(removed + '\n', '')
    path.write_text(before)
    assert helper.verify(distribution, installed=True) is None


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
@pytest.mark.parametrize('kind,left,right', [('auth', 0, 1), ('account', 0, 1),
                                          ('account', 3, 4), ('account', 4, 5)])
def test_distro_owned_skip_and_time_order_is_required(distro_profile_machine, distribution, kind, left, right):
    helper = distro_profile_machine
    path = helper.PAM / (f'common-{kind}' if distribution == 'ubuntu' else 'smartcard-auth')
    rows = path.read_text().splitlines()
    expected = helper.time_policy(distribution)[kind]
    first, second = rows.index(expected[left]), rows.index(expected[right])
    rows[first], rows[second] = rows[second], rows[first]
    path.write_text('\n'.join(rows) + '\n')
    with pytest.raises(ValueError, match='time policy was not activated'):
        helper.verify(distribution, installed=True)


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
@pytest.mark.parametrize('kind', ['auth', 'account'])
@pytest.mark.parametrize('callback', ['native', 'quiet-native', 'include'])
def test_vendor_callback_cannot_change_owned_relative_jump_targets(distro_profile_machine, distribution, kind, callback):
    helper = distro_profile_machine
    path = helper.PAM / (f'common-{kind}' if distribution == 'ubuntu' else 'system-auth')
    before = path.read_text()
    first = helper.time_policy(distribution)[kind][0]
    inserted = '@include vendor-stack' if callback == 'include' else (
        f'{"-" if callback == "quiet-native" else ""}{kind} optional pam_vendor.so')
    path.write_text(before.replace(first + '\n', first + '\n' + inserted + '\n'))
    with pytest.raises(ValueError, match='time policy was not activated'):
        helper.verify(distribution, installed=True)


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
def test_product_policy_accepts_whitespace_comments_and_opaque_vendor_callbacks(distro_profile_machine, distribution):
    helper = distro_profile_machine
    for name in helper.FILES[distribution]:
        path = helper.PAM / name
        rows = path.read_text().splitlines()
        # Ubuntu may place its separate kiosk profile before or after the
        # time-policy block. It must not fall inside an integer skip sequence.
        gate = 'account required pam_oh_no_parent_control.so kiosk'
        if gate in rows:
            rows.remove(gate)
            rows.append(gate)
        changed = '\n# generated comment\n'.join('\t' + '\t  '.join(row.split()) + '  ' for row in rows)
        path.write_text('@include vendor-before\n-auth optional pam_unfamiliar.so native-option\n'
                        '-account optional pam_vendor.so unrelated\n' + changed +
                        '\nauth optional pam_more_vendor.so\nsession optional pam_vendor_session.so\n'
                        '@include vendor-after\n')
    # The time blocks tolerate opaque callbacks outside their relative
    # jumps. A session include before the entry gate could register a user.
    files = {name: helper.logical_lines((helper.PAM / name).read_text()) for name in helper.FILES[distribution]}
    helper.verify_time_policy(distribution, files)
    with pytest.raises(ValueError, match='skip the product check'):
        helper.verify(distribution, installed=True)
    for name, stack in files.items():
        if helper.SESSION_CHECK in stack:
            path = helper.PAM / name
            path.write_text(path.read_text().removeprefix('@include vendor-before\n'))
    assert helper.verify(distribution, installed=True) is None


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
def test_other_management_types_do_not_change_owned_jump_targets(distro_profile_machine, distribution):
    helper = distro_profile_machine
    for kind, other in [('auth', 'session'), ('account', 'auth')]:
        path = helper.PAM / (f'common-{kind}' if distribution == 'ubuntu' else 'system-auth')
        first = helper.time_policy(distribution)[kind][0]
        path.write_text(path.read_text().replace(first + '\n', first + f'\n{other} optional pam_vendor.so\n'))
    assert helper.verify(distribution, installed=True) is None


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
@pytest.mark.parametrize('formatting', ['continuation', 'inline-comment', 'both'])
def test_distro_checks_share_pam_logical_line_formatting(distro_profile_machine, distribution, formatting):
    helper = distro_profile_machine
    for name in helper.FILES[distribution]:
        path = helper.PAM / name
        rows = []
        for row in path.read_text().splitlines():
            if formatting in ('continuation', 'both'):
                kind, _separator, rest = row.partition(' ')
                row = kind + ' \\\n\t' + rest.replace(' pam_', ' \\\n  pam_', 1)
            if formatting in ('inline-comment', 'both'):
                row += ' # local formatting; /usr/libexec/oh-no-parent-control-login-check'
            rows.append(row)
        path.write_text('\n'.join(rows) + '\n')
    assert helper.verify(distribution, installed=True) is None


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
@pytest.mark.parametrize('kind', ['auth', 'session'])
@pytest.mark.parametrize('wrong', ['pam_wrong#pam_oh_no_parent_control.so', 'pam_oh_no_parent_control#wrong.so'])
def test_hash_in_wrong_module_name_cannot_satisfy_required_entry(distro_profile_machine, distribution, kind, wrong):
    helper = distro_profile_machine
    path = helper.PAM / (f'common-{kind}' if distribution == 'ubuntu' else 'system-auth')
    control = 'required' if kind == 'auth' else 'requisite'
    path.write_text(path.read_text().replace(f'{kind} {control} pam_oh_no_parent_control.so',
                                            f'{kind} {control} {wrong}'))
    with pytest.raises(ValueError, match='not activated'):
        helper.verify(distribution, installed=True)


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
@pytest.mark.parametrize('contents,active', [
    ('# pam_oh_no_parent_control.so\n', False),
    ('auth optional pam_unix.so # pam_oh_no_parent_control.so\n', False),
    ('account required pam_wrong#pam_oh_no_parent_control.so\n', False),
    ('# comment ends here \\\naccount required pam_oh_no_parent_control.so\n', True),
    ('account \\\n required pam_oh_no_parent_control.so\n', True),
    ('account required pam_oh_no_parent_control.so # active reference\n', True),
])
def test_removal_uses_logical_active_references_only(distro_profile_machine, distribution, contents, active):
    helper = distro_profile_machine
    for name in helper.FILES[distribution]:
        (helper.PAM / name).write_text(contents)
    if active:
        with pytest.raises(ValueError, match='references remain'):
            helper.verify(distribution, installed=False)
    else:
        assert helper.verify(distribution, installed=False) is None


@pytest.mark.parametrize('distribution,stack', [
    ('ubuntu', 'vendor-locker'), ('ubuntu', 'local-other'), ('ubuntu', 'vendor-other'),
    ('fedora', 'local-greeter'), ('fedora', 'vendor-auto'), ('fedora', 'local-locker'),
    ('fedora', 'vendor-common'), ('fedora', 'local-factor'),
])
def test_removal_preserves_pam_module_for_a_locker_reference(distro_profile_machine, distribution, stack):
    helper = distro_profile_machine
    for name in helper.FILES[distribution]:
        (helper.PAM / name).write_text('account required pam_unix.so\n')
    helper.VENDOR_PAM.mkdir(parents=True)
    path = {'local-greeter': helper.PAM / 'plasmalogin-greeter',
            'vendor-common': helper.VENDOR_PAM / 'system-auth',
            'local-factor': helper.PAM / 'gdm-fingerprint',
            'vendor-auto': helper.VENDOR_PAM / 'plasmalogin-autologin',
            'local-locker': helper.PAM / 'kde-u2f',
            'vendor-locker': helper.VENDOR_PAM / 'kde-smartcard',
            'local-other': helper.PAM / 'other',
            'vendor-other': helper.VENDOR_PAM / 'other'}[stack]
    path.write_text('auth required pam_oh_no_parent_control.so\n')
    with pytest.raises(ValueError, match='PAM references remain'):
        helper.verify(distribution, installed=False)
    assert path.read_text() == 'auth required pam_oh_no_parent_control.so\n'
    path.write_text('auth required pam_sss.so\n')
    helper.verify(distribution, installed=False)


def test_pam_comment_terminates_continuation_and_preserves_wrong_prefix(ubuntu):
    helper, _state = ubuntu
    # Linux-PAM trims the first '#', rather than treating it as a shell quote
    # or joining through a commented physical line's trailing backslash.
    assert helper.logical_lines(
        'auth required pam_permit.so#comment\n'
        'account required \\\n # comment \\\n'
        'session required pam_wrong#pam_oh_no_parent_control.so\n') == [
            'auth required pam_permit.so', 'account required', 'session required pam_wrong']
    with pytest.raises(ValueError, match='unterminated PAM continuation'):
        helper.logical_lines('auth required pam_permit.so \\')
