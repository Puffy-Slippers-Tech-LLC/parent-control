"""Package admission depends on native prerequisites, not release identity."""

import pytest

from tests.support.paths import ROOT
from tests.support.package_scripts import Machine


def test_gnome_dependencies_do_not_restrict_versions():
    spec = (ROOT / 'rpm/oh-no-parent-control.spec.in').read_text()
    requirements = [line.split(':', 1)[1].strip() for line in spec.splitlines()
                    if line.startswith('Requires:')]
    for name in ('acl', 'gjs', 'gnome-kiosk', 'gnome-session', 'mate-polkit'):
        assert [value for value in requirements if value.split()[0] == name] == [name]
    assert [value for value in requirements if any(package in value for package in (
        'gdm', 'gnome-shell', 'plasma-login-manager', 'plasma-workspace', 'layer-shell-qt',
    ))] == ['((gdm and gnome-shell) or (plasma-login-manager and plasma-workspace))',
            '(layer-shell-qt if plasma-workspace)']
    control = (ROOT / 'debian/control').read_text()
    dependencies = next(line.removeprefix('Depends: ') for line in control.splitlines()
                        if line.startswith('Depends: ')).split(', ')
    # The full gnome-session package would pull in Shell on stock Kubuntu.
    assert {'gnome-kiosk', 'gnome-session-bin', 'gnome-session-common',
            'malcontent', 'libpam-malcontent', 'fapolicyd'} <= set(dependencies)
    assert [item for item in dependencies if item.split()[0] in {
        'gdm3', 'sddm', 'gnome-session', 'gnome-shell', 'plasma-session-wayland',
        'qml6-module-org-kde-layershell',
    }] == ['gdm3 | sddm', 'gnome-shell | plasma-session-wayland',
           'qml6-module-org-kde-layershell | gnome-shell']


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
@pytest.mark.parametrize('action', ['install', 'upgrade'])
@pytest.mark.parametrize('release', [
    'ID=ubuntu\nVERSION_ID="24.04"\n',
    'ID=debian\nVERSION_ID="13"\n',
    'ID=linuxmint\nID_LIKE=ubuntu\n',
    'ID=fedora\nVERSION_ID=45\nVARIANT_ID=server\n',
    'ID=opensuse-tumbleweed\nVERSION_ID=rolling\n',
    None,
])
def test_package_proceeds_without_distro_or_version_gate(tmp_path, distribution, action, release):
    machine = Machine(tmp_path, distribution)
    if release is None:
        (machine.root / "etc/os-release").unlink()
    else:
        machine.write("etc/os-release", release)
    machine.write('usr/lib/os-release', 'ID=unknown\nVERSION_ID=invalid\n')
    if action == "upgrade":
        machine.baseline()
    result = machine.run("preinst", action)
    assert result.returncode == 0, result.stderr
    assert (machine.root / "var/lib/oh-no-parent-control/migration-in-progress").exists()


def test_rpm_preflight_preserves_existing_pam_restrictions(tmp_path):
    machine = Machine(tmp_path, 'fedora')
    machine.write('etc/os-release', 'ID=fedora\nVERSION_ID=45\n')
    machine.write('test-bin/authselect', '#!/bin/sh\necho "local without-nullok"\n').chmod(0o755)
    result = machine.run('preinst', 'install')
    assert result.returncode != 0
    assert 'current PAM profile disallows the passwordless kiosk; preserving it' in result.stderr
    assert machine.commands == ''
    assert list((machine.root / 'var/lib/oh-no-parent-control').iterdir()) == []


def test_abort_upgrade_is_available_without_os_identity(tmp_path):
    machine = Machine(tmp_path)
    (machine.root / 'etc/os-release').unlink()
    result = machine.run("preinst", "abort-upgrade")
    assert result.returncode == 0, result.stderr
    assert machine.commands == ""
