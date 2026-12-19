"""Kiosk routing policy and real PAM transactions, without a live login or bus."""

import configparser
import json
import os
import shlex
import subprocess

import pytest

from tests.support.paths import ROOT
from tools.test_storage import scratch_descriptors


SELECTED_RUNTIME = ROOT / 'data'


def _selected_config(relative):
    settings = configparser.ConfigParser(interpolation=None)
    settings.read(SELECTED_RUNTIME / relative)
    return settings


def test_selected_session_preserves_release_identity_and_kiosk_selection():
    desktop = _selected_config('wayland-sessions/oh-no-parent-control.desktop')['Desktop Entry']
    assert desktop['Exec'] == '/usr/libexec/oh-no-parent-control-kiosk-entry'
    assert desktop['TryExec'] == 'gnome-session'
    assert not desktop.getboolean('NoDisplay', fallback=False)
    assert desktop['DesktopNames'] == 'GNOME-Kiosk;GNOME;'
    assert desktop['X-GDM-SessionRegisters'] == 'false'
    assert desktop['X-GDM-CanRunHeadless'] == 'true'
    session = _selected_config('gnome-session/sessions/oh-no-parent-control.session')
    assert dict(session['GNOME Session']) == {
        'name': 'Oh No! Parent Control Kiosk', 'kiosk': 'true'}


def test_selected_target_owns_only_the_dedicated_session_composition():
    target = SELECTED_RUNTIME / (
        'systemd/user/gnome-session@oh-no-parent-control.target.d/session.conf')
    settings = {}
    for line in target.read_text().splitlines():
        key, separator, value = line.partition('=')
        if separator:
            settings.setdefault(key, set()).update(value.split())
    # Crash notifier and GNOME's welcome wizard, on every release.
    excluded = {'update-notifier-crash.path', 'update-notifier-crash.service',
                'gnome-initial-setup-first-login.service',
                'gnome-initial-setup-upgrade-login.service'}
    assert settings == {
        'Requires': {'org.gnome.Kiosk.target', 'oh-no-parent-control-app.service'},
        'Wants': {'oh-no-parent-control-notifications.service',
                  'oh-no-parent-control-polkit-agent.service'},
        'After': {'oh-no-parent-control-polkit-agent.service', *excluded},
        'Conflicts': excluded,
    }


def test_selected_app_keeps_current_form_and_session_shutdown_ownership():
    source = SELECTED_RUNTIME / 'systemd/user/oh-no-parent-control-app.service'
    app = configparser.ConfigParser(strict=False, interpolation=None)
    app.read(source)
    assert app['Unit']['BindsTo'] == 'gnome-session.target'
    ordered_after = {unit for line in source.read_text().splitlines()
                     if line.startswith('After=') for unit in line.partition('=')[2].split()}
    assert ordered_after == {'gnome-session.target', 'org.gnome.Kiosk@wayland.service',
                             'oh-no-parent-control-notifications.service'}
    assert app['Unit']['OnSuccess'] == 'gnome-session-shutdown.target'
    assert app['Unit']['OnFailure'] == 'gnome-session-shutdown.target'
    assert app['Unit']['OnFailureJobMode'] == 'replace-irreversibly'
    assert app['Service']['Type'] == 'simple'
    assert app['Service']['Restart'] == 'no'
    assert shlex.split(app['Service']['ExecStart']) == ['/usr/bin/oh-no-parent-control']
    # This is the current shared form's isolated entry, including KioskLogout;
    # no release frontend or native confinement launcher is substituted.
    assert (ROOT / 'kiosk/oh-no-parent-control').read_text().splitlines()[0] == (
        '#!/usr/bin/python3 -I')


def test_selected_agent_preserves_main_vendor_and_locale_restart_interface():
    relative = 'systemd/user/oh-no-parent-control-polkit-agent.service'
    agent = _selected_config(relative)
    assert agent['Service']['EnvironmentFile'] == '-%t/oh-no-parent-control/polkit-agent.env'
    assert agent['Service']['Type'] == 'simple'
    assert shlex.split(agent['Service']['ExecStart']) == [
        '/usr/libexec/polkit-mate-authentication-agent-1']
    assert agent['Service']['Restart'] == 'on-failure'


def test_selected_notifications_keep_tagged_current_provider_without_native_wrappers():
    notifications = _selected_config('systemd/user/oh-no-parent-control-notifications.service')
    assert notifications['Unit']['BindsTo'] == 'org.gnome.Kiosk@wayland.service'
    assert notifications['Unit']['PartOf'] == 'gnome-session@oh-no-parent-control.target'
    assert notifications['Unit']['After'] == 'org.gnome.Kiosk@wayland.service'
    assert notifications['Service']['Type'] == 'dbus'
    assert notifications['Service']['BusName'] == 'org.freedesktop.Notifications'
    assert shlex.split(notifications['Service']['ExecStart']) == [
        '/usr/bin/python3', '-I', '/usr/bin/gnome-service-client',
        '--tag=gnome-kiosk-notification', '--', '/usr/bin/python3', '-I',
        '/usr/lib/oh-no-parent-control/kiosk/oh_no_parent_control_kiosk/notifications.py',
    ]
    assert notifications['Service']['Restart'] == 'on-failure'


def test_selected_runtime_has_complete_production_package_source_selection():
    result = subprocess.run(
        ['make', '--no-print-directory', 'package-source-files'], cwd=ROOT,
        check=True, capture_output=True, text=True, timeout=30)
    selected = set(result.stdout.splitlines())
    assert not any(path.is_file() for path in (ROOT / 'data/kiosk-runtime-unselected').rglob('*'))
    assert not any(path.startswith('data/kiosk-runtime-unselected/') for path in selected)
    assert {
        'data/wayland-sessions/oh-no-parent-control.desktop',
        'data/gnome-session/sessions/oh-no-parent-control.session',
        'data/systemd/user/gnome-session@oh-no-parent-control.target.d/session.conf',
        'data/systemd/user/oh-no-parent-control-app.service',
        'data/systemd/user/oh-no-parent-control-polkit-agent.service',
        'data/systemd/user/oh-no-parent-control-notifications.service',
        'kiosk/oh-no-parent-control',
        'kiosk/oh_no_parent_control_kiosk/notifications.py',
        'kiosk/oh_no_parent_control_kiosk/session_logout.py',
        'tools/kiosk_entry.c',
        'tools/provision.py',
        'tools/pam_oh_no_parent_control.c',
        'tools/oh-no-parent-control-login-check',
        'tools/oh-no-parent-control-kiosk-lifecycle',
        'packaging/lifecycle_migration.py',
        'packaging/distro_pam.py',
    } <= selected



@pytest.fixture(scope="module")
def native_entries(tmp_path_factory):
    directory = tmp_path_factory.mktemp("onpc-native-entries")
    identity = directory / "identity.c"
    wellbeing = directory / "wellbeing"
    kiosk = directory / "kiosk"
    sddm = directory / "sddm-session"
    # Observe the fixed exec boundary without host accounts or a graphical session.
    identity.write_text('''#define _GNU_SOURCE
#include <pwd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
extern char **environ;
uid_t __wrap_getuid(void) {
    return 23001;
}
struct passwd *__wrap_getpwnam(const char *name) {
    static struct passwd account;
    if (strcmp(name, "oh-no-parent-control") != 0)
        _exit(2);
    const char *identity = getenv("TEST_IDENTITY");
    if (strcmp(identity, "missing") == 0 || strcmp(identity, "unprovisioned") == 0)
        return NULL;
    account.pw_uid = __wrap_getuid() + (strcmp(identity, "ordinary") == 0);
    return &account;
}
struct passwd *__wrap_getpwuid(uid_t uid) {
    static struct passwd account;
    if (uid != __wrap_getuid() || strcmp(getenv("TEST_IDENTITY"), "unprovisioned") != 0)
        return NULL;
    account.pw_name = "ordinary";
    account.pw_uid = uid;
    return &account;
}
int __wrap_execv(const char *path, char *const argv[]) {
    puts(path);
    for (size_t i = 0; argv[i] != NULL; i++)
        puts(argv[i]);
    puts("");
    for (size_t i = 0; environ[i] != NULL; i++)
        puts(environ[i]);
    exit(0);
}
''')
    compiler = ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                "-Wl,--wrap=getuid", "-Wl,--wrap=getpwnam", "-Wl,--wrap=getpwuid",
                "-Wl,--wrap=execv", str(identity)]
    for output, source, options in (
        (wellbeing, "tools/kiosk_session.c", ['-DKIOSK_LAUNCH_ROLE="wellbeing"']),
        (kiosk, "tools/kiosk_entry.c", []),
        (sddm, "tools/sddm_session.c", []),
    ):
        subprocess.run([*compiler, *options, "-o", str(output), str(ROOT / source)],
                       check=True, capture_output=True, text=True, timeout=30,
                       pass_fds=scratch_descriptors())
    return wellbeing, kiosk, sddm


@pytest.mark.parametrize("identity", ["ordinary", "missing", "kiosk"])
def test_station_entry_launches_gnome_kiosk_only_for_station_uid(native_entries, identity):
    _, kiosk, _ = native_entries
    environment = dict(os.environ, TEST_IDENTITY=identity, USER="oh-no-parent-control")
    result = subprocess.run([str(kiosk)], env=environment, capture_output=True, text=True, timeout=5,
                            pass_fds=scratch_descriptors())
    if identity == "kiosk":
        assert result.returncode == 0
        command, _ = result.stdout.split("\n\n", 1)
        assert command.splitlines() == [
            "/usr/bin/gnome-session", "/usr/bin/gnome-session", "--session", "oh-no-parent-control"]
    else:
        assert result.returncode != 0
        assert result.stdout == ""
        assert result.stderr == "onpc.kiosk entry outcome=denied reason=station-identity\n"


@pytest.mark.parametrize("identity", ["ordinary", "kiosk"])
def test_wellbeing_entry_preserves_ordinary_settings_environment(native_entries, tmp_path, identity):
    wellbeing, _, _ = native_entries
    settings = {
        "DCONF_PROFILE": str(tmp_path / "profile"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "GSETTINGS_BACKEND": "dconf",
        "GJS_PATH": str(tmp_path / "modules"),
    }
    environment = dict(os.environ, TEST_IDENTITY=identity, **settings)
    result = subprocess.run([str(wellbeing)], env=environment,
                            check=True, capture_output=True, text=True, timeout=5,
                            pass_fds=scratch_descriptors())
    command, inherited = result.stdout.split("\n\n", 1)
    assert command.splitlines() == [
        "/usr/bin/gjs", "/usr/bin/gjs", "-m",
        "/usr/share/gnome-shell/extensions/oh-no-parent-control@tech.puffyslippers.com/wellbeingService.js",
    ]
    observed = dict(line.split("=", 1) for line in inherited.splitlines())
    for name, value in settings.items():
        if identity == "ordinary":
            assert observed[name] == value
        else:
            assert name not in observed


@pytest.mark.parametrize("identity,expected", [
    ("ordinary", "/etc/sddm/wayland-session"),
    ("unprovisioned", "/etc/sddm/wayland-session"),
    ("kiosk", "/usr/libexec/oh-no-parent-control-kiosk-entry"),
    ("missing", None),
])
def test_sddm_routes_actual_station_uid_before_the_selected_command(native_entries, identity, expected):
    _, _, sddm = native_entries
    selected = '/usr/bin/startplasma-wayland --some-argument "two words"; $UNEXPANDED'
    environment = dict(os.environ, TEST_IDENTITY=identity,
                       USER="ordinary" if identity == "kiosk" else "oh-no-parent-control")
    result = subprocess.run([str(sddm), selected], env=environment, capture_output=True,
                            text=True, timeout=5, pass_fds=scratch_descriptors())
    if expected is None:
        assert result.returncode != 0
        assert result.stdout == ""
        assert result.stderr.endswith("reason=identity-lookup\n")
    else:
        assert result.returncode == 0
        command, _ = result.stdout.split("\n\n", 1)
        assert command.splitlines() == ([expected, expected, selected]
                                         if expected == "/etc/sddm/wayland-session"
                                         else [expected, expected])


def test_sddm_station_refuses_helpers_that_may_hold_old_configuration(tmp_path, monkeypatch):
    from oh_no_parent_control import greeter_return

    root = tmp_path / 'runtime'
    root.mkdir(mode=0o755)
    fence = root / 'sddm-session-ready'
    monkeypatch.setattr(greeter_return, 'STATION_FENCE', fence)
    monkeypatch.setattr(greeter_return, 'STATION_OWNER', os.getuid())
    monkeypatch.setattr(greeter_return, 'launch_command', lambda _process, _username: b'session')
    monkeypatch.setattr(greeter_return, '_helper_origin', lambda _manager: (None, 50, 250))
    assert greeter_return.sddm_requested_launch('station')
    fence.write_text('pending\n')
    fence.chmod(0o600)
    assert not greeter_return.sddm_requested_launch('station')
    fence.write_text('250\n')
    assert not greeter_return.sddm_requested_launch('station')
    fence.write_text('249\n')
    assert greeter_return.sddm_requested_launch('station')


def test_selected_pam_entry_ignores_python_startup_environment(tmp_path):
    entry = tmp_path / "login-check"
    entry.write_bytes((ROOT / "tools/oh-no-parent-control-login-check").read_bytes())
    # Package staging installs this source as an executable; the checkout
    # source itself deliberately has no executable mode bit.
    entry.chmod(0o700)
    marker = tmp_path / "startup-executed"
    (tmp_path / "sitecustomize.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    environment = dict(os.environ, PYTHONPATH=str(tmp_path),
                       PAM_USER="ordinary-private-account", PAM_SERVICE="sshd")
    result = subprocess.run(
        [str(entry)],
        cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=5,
        pass_fds=scratch_descriptors())
    assert result.returncode == 0
    assert not marker.exists()
