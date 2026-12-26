"""Shared RPM source/payload contracts; no package install, VM or publication."""
import configparser
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tarfile

import pytest

from tests.support.paths import ROOT
from tests.support.package_scripts import Machine, machine, package_machine, rpm_script_source
from tests.support.shell import relocate_system_paths
from tools import build_rpm, package_inputs, rpm_builder
from tools.publishing.rpm import SCM_INPUTS
from tools.test_storage import scratch_descriptors


@pytest.fixture(scope='module')
def fedora_payload(tmp_path_factory):
    destination = tmp_path_factory.mktemp('fedora-payload')
    result = subprocess.run([
        'make', '--no-print-directory', '_install-product-files',
        f'DESTDIR={destination}', 'PACKAGE_DISTRIBUTION=fedora',
        'PAM_MODULE_DIR=/usr/lib64/security',
    ], cwd=ROOT, capture_output=True, text=True, timeout=120,
       pass_fds=scratch_descriptors())
    assert result.returncode == 0, result.stdout + result.stderr
    return destination


def test_selected_kiosk_runtime_replaces_private_framework_fedora_payload(fedora_payload):
    for source, installed in (
        ('wayland-sessions/oh-no-parent-control.desktop',
         'usr/share/gdm/greeter/wayland-sessions/oh-no-parent-control.desktop'),
        ('gnome-session/sessions/oh-no-parent-control.session',
         'usr/share/gnome-session/sessions/oh-no-parent-control.session'),
        ('systemd/user/gnome-session@oh-no-parent-control.target.d/session.conf',
         'usr/lib/systemd/user/gnome-session@oh-no-parent-control.target.d/session.conf'),
        ('systemd/user/oh-no-parent-control-app.service',
         'usr/lib/systemd/user/oh-no-parent-control-app.service'),
        ('systemd/user/oh-no-parent-control-polkit-agent.service',
         'usr/lib/systemd/user/oh-no-parent-control-polkit-agent.service'),
        ('systemd/user/oh-no-parent-control-notifications.service',
         'usr/lib/systemd/user/oh-no-parent-control-notifications.service'),
    ):
        assert (fedora_payload / installed).read_bytes() == (ROOT / 'data' / source).read_bytes()
    assert not any('kiosk-runtime-unselected' in path.parts
                   for path in fedora_payload.rglob('*'))
    assert not (fedora_payload / 'usr/share/wayland-sessions/oh-no-parent-control.desktop').exists()
    desktop = (fedora_payload / 'usr/share/gdm/greeter/wayland-sessions/oh-no-parent-control.desktop').read_text()
    app = (fedora_payload / 'usr/lib/systemd/user/oh-no-parent-control-app.service').read_text()
    assert 'Exec=/usr/libexec/oh-no-parent-control-session-gate\n' in desktop
    assert (fedora_payload / 'usr/libexec/oh-no-parent-control-session-gate').stat().st_mode & 0o111
    assert not (fedora_payload / 'usr/libexec/oh-no-parent-control-kiosk-entry').exists()
    assert 'ExecStart=/usr/bin/oh-no-parent-control\n' in app
    for name in ('session', 'app', 'notifications', 'notification-client', 'cleanup', 'audio',
                 'dbus', 'confinement', 'confinement-integration', 'support'):
        assert not (fedora_payload / f'usr/libexec/oh-no-parent-control-kiosk-{name}').exists()
    assert not (fedora_payload / 'usr/share/oh-no-parent-control/confinement').exists()
    assert not (fedora_payload / 'usr/share/oh-no-parent-control/gdm-presession').exists()


def test_fedora_payload_shares_runtime_and_has_native_integrations(fedora_payload):
    payload = fedora_payload
    assert not (payload / 'etc/apt').exists()
    assert not (payload / 'usr/share/pam-configs').exists()
    assert not (payload / 'usr/lib/oh-no-parent-control/lifecycle/sddm-session').exists()
    assert not (payload / 'usr/share/sddm').exists()
    assert not (payload / 'usr/lib/oh-no-parent-control/lifecycle/ubuntu_plasma.py').exists()
    assert not (payload / 'etc/xdg/plasma-workspace/env').exists()
    assert (payload / 'usr/lib64/security/pam_oh_no_parent_control.so').is_file()
    assert (payload / 'usr/libexec/oh-no-parent-control-fedora-pam').is_file()
    assert (payload / 'usr/libexec/oh-no-parent-control-fedora-execution-policy').read_bytes() == (
        ROOT / 'packaging/fedora_execution_policy.py').read_bytes()
    assert (payload / 'usr/bin/oh-no-parent-control-purge').read_text() == (
        ROOT / 'packaging/purge.py').read_text().replace("PACKAGE_FORMAT = 'deb'", "PACKAGE_FORMAT = 'rpm'")
    assert (payload / 'usr/share/oh-no-parent-control/lifecycle/postrm').read_text() == (
        runpy.run_path(str(ROOT / 'packaging/render_lifecycle.py'))['render'](ROOT, 'fedora', 'postrm').replace('#DEBHELPER#', ''))
    assert (payload / 'usr/lib/oh-no-parent-control/parent/oh_no_parent_control_parent/main.py').is_file()
    broker = (payload / 'usr/lib/systemd/system/oh-no-parent-control-broker.service').read_text()
    assert 'Group=wheel\n' in broker and 'Group=sudo' not in broker
    unit = configparser.ConfigParser(strict=False, interpolation=None)
    unit.read_string(broker)
    assert set(unit['Service']['RestrictAddressFamilies'].split()) == {'AF_UNIX', 'AF_NETLINK'}
    agent = (payload / 'usr/lib/systemd/user/oh-no-parent-control-polkit-agent.service').read_text()
    assert 'Type=simple\n' in agent
    assert 'ExecStart=/usr/libexec/polkit-mate-authentication-agent-1\n' in agent
    stack = (payload / 'usr/share/oh-no-parent-control/pam/managed-stack').read_text()
    assert 'ingroup wheel' in stack and 'ingroup sudo' not in stack
    assert stack.index('pam_malcontent.so') < stack.rindex('pam_oh_no_parent_control.so')
    assert 'oh-no-parent-control-login-check' not in stack
    assert stack.index('account required pam_oh_no_parent_control.so kiosk') < stack.index('pam_malcontent.so')
    assert 'account required pam_oh_no_parent_control.so kiosk\n' in stack
    assert 'session requisite pam_oh_no_parent_control.so kiosk\n' in stack
    manifest = json.loads((payload / 'usr/share/oh-no-parent-control/package-activation.json').read_text())
    files = {entry['path']: entry for entry in manifest['files']}
    greeter = 'usr/lib/systemd/user/plasma-login.service.d/oh-no-parent-control.conf'
    imports = 'usr/share/oh-no-parent-control/plasmalogin'
    components = f'{imports}/org/kde/breeze/components'
    assert (payload / greeter).read_text().splitlines() == ['[Service]', f'Environment=QML_IMPORT_PATH=/{imports}']
    assert (payload / components / 'Login.qml').read_bytes() == (ROOT / 'data/plasma/Login.qml').read_bytes()
    assert (payload / components / 'base/Login.qml').read_bytes() == (
        ROOT / 'data/plasmalogin/base/Login.qml').read_bytes()
    assert (payload / components / 'native').readlink() == Path('/usr/lib64/qt6/qml/org/kde/breeze/components')
    for path in (greeter, f'{components}/Login.qml', f'{components}/qmldir', f'{components}/base/qmldir',
                 f'{components}/base/Login.qml'):
        assert files[path]['activation'] == 'reboot'
    broker_path = 'usr/lib/oh-no-parent-control/broker/oh_no_parent_control'
    for name in ('data_migration.py', 'grant_store.py'):
        assert files[f'{broker_path}/{name}']['activation'] == 'process-restart'
    assert files['usr/libexec/oh-no-parent-control-migrate-state']['activation'] == 'none'
    assert files['usr/lib64/security/pam_oh_no_parent_control.so']['activation'] == 'session-renewal'
    assert files['usr/libexec/oh-no-parent-control-kiosk-lifecycle']['activation'] == 'none'
    ssh_policy = 'usr/share/oh-no-parent-control/pam/onpc-ssh-accounts.cil'
    assert (payload / ssh_policy).read_bytes() == (ROOT / 'data/pam-configs/onpc-ssh-accounts.cil').read_bytes()
    assert files[ssh_policy]['activation'] == 'none'
    policy_adapter = 'usr/lib/oh-no-parent-control/lifecycle/fedora_selinux.py'
    assert (payload / policy_adapter).read_bytes() == (ROOT / 'packaging/fedora_selinux.py').read_bytes()
    assert files[policy_adapter]['activation'] == 'none'
    accounts_dropin = 'usr/lib/systemd/system/accounts-daemon.service.d/oh-no-parent-control.conf'
    accounts = (payload / accounts_dropin).read_bytes()
    assert accounts == (
        ROOT / 'data/systemd/accounts-daemon.service.d/oh-no-parent-control.conf').read_bytes().replace(
            b'--distribution ubuntu', b'--distribution fedora')
    assert b'ExecStartPre=-/usr/libexec/oh-no-parent-control-kiosk-lifecycle --distribution fedora visibility\n' in accounts
    assert files[accounts_dropin]['activation'] == 'none'
    assert files['usr/share/oh-no-parent-control/pam/managed-stack']['activation'] == 'none'
    assert files['usr/lib/oh-no-parent-control/lifecycle/plasma.py']['activation'] == 'none'
    assert files['usr/share/oh-no-parent-control/pam/oh-no-parent-control-plasma-locker']['activation'] == 'reboot'
    assert files['usr/libexec/oh-no-parent-control-fedora-pam']['activation'] == 'none'
    for command in ('auth', 'check'):
        path = f'usr/libexec/oh-no-parent-control-plasma-locker-{command}'
        assert files[path]['activation'] == 'none'
        assert (payload / path).stat().st_mode & 0o7777 == 0o755
    system = 'usr/lib/systemd/system'
    assert files[f'{system}/oh-no-parent-control-plasma-locker.socket']['activation'] == 'reboot'
    assert files[f'{system}/oh-no-parent-control-plasma-locker@.service']['activation'] == 'none'
    for path in (
            f'{system}/oh-no-parent-control-broker.service.d/plasma.conf',
            f'{system}/oh-no-parent-control-plasma-expiry.service',
            'usr/lib/tmpfiles.d/oh-no-parent-control-plasma.conf',
            'usr/share/dbus-1/system.d/oh-no-parent-control-plasma.conf'):
        assert files[path]['activation'] == 'process-restart'
    for path in (
            'usr/share/oh-no-parent-control/plasma-env/00-oh-no-parent-control.sh',
            'usr/share/oh-no-parent-control/plasma-env/zz-oh-no-parent-control.sh',
            'usr/share/dbus-1/services/com.puffyslippers.OhNoParentControl.Plasma.service',
            'usr/share/plasma/plasmoids/com.puffyslippers.ohnoParentControl/contents/ui/main.qml'):
        assert files[path]['activation'] == 'session-renewal'
    for relative, entry in files.items():
        assert entry['sha256'] == hashlib.sha256((payload / relative).read_bytes()).hexdigest()
    extension = payload / 'usr/share/gnome-shell/extensions/oh-no-parent-control@tech.puffyslippers.com'
    trust_path = 'usr/share/oh-no-parent-control/child-extension.trust'
    trust_lines = (payload / trust_path).read_text().splitlines()[1:]
    assert trust_lines == [f'/{path.relative_to(payload)} {path.stat().st_size} '
                           f'{hashlib.sha256(path.read_bytes()).hexdigest()}'
                           for path in sorted(extension.glob('*.mjs'))]
    assert {path.name for path in extension.glob('*.mjs')} == {
        'diagnosticEvents.mjs', 'indicatorLogic.mjs', 'gettext.mjs', 'languages.mjs',
        'notificationLogic.mjs', 'wellbeingLogic.mjs',
    }
    for relative in (
            'usr/lib/systemd/user/oh-no-parent-control-wellbeing.service',
            'usr/lib/systemd/user/default.target.wants/oh-no-parent-control-wellbeing.service',
            'usr/share/dbus-1/services/com.puffyslippers.OhNoParentControl.Wellbeing.service',
            f'{extension.relative_to(payload)}/wellbeingService.js',
            f'{extension.relative_to(payload)}/wellbeingLogic.mjs',
            f'{extension.relative_to(payload)}/schemas/gschemas.compiled'):
        assert files[relative]['activation'] == 'reboot'
    assert files[f'{extension.relative_to(payload)}/wellbeingSuppression.js']['activation'] == 'session-renewal'
    recovery = payload / 'usr/lib/systemd/user/default.target.wants/oh-no-parent-control-wellbeing.service'
    assert recovery.is_symlink()
    assert recovery.readlink() == Path('../oh-no-parent-control-wellbeing.service')
    assert recovery.resolve().is_relative_to(payload)
    assert files[trust_path]['activation'] == 'none'
    manuals = payload / 'usr/share/man/man1'
    for name in ('oh-no-parent-control.1', 'oh-no-parent-control-parent.1'):
        assert (manuals / name).read_bytes() == (ROOT / 'packaging/man' / name).read_bytes()
    assert (manuals / 'oh-no-parent-control-child.1').is_symlink()
    assert (manuals / 'oh-no-parent-control-child.1').readlink() == Path('oh-no-parent-control.1')


def test_fedora_pam_policy_tracks_both_shared_profiles(tmp_path):
    stage = runpy.run_path(str(ROOT / 'packaging/stage_distribution.py'))
    profiles = tmp_path / 'data/pam-configs'
    profiles.mkdir(parents=True)
    for name in ('oh-no-parent-control-kiosk-only', 'oh-no-parent-control-session-limits'):
        shutil.copy2(ROOT / 'data/pam-configs' / name, profiles / name)
    gate = profiles / 'oh-no-parent-control-kiosk-only'
    gate.write_text(gate.read_text().replace(' required ', ' requisite '))
    stack = stage['pam_stack'](tmp_path)
    assert stack.startswith('account requisite pam_oh_no_parent_control.so kiosk\n')
    assert stack.index('account requisite pam_oh_no_parent_control.so kiosk') < stack.index('success=5')
    assert 'session requisite pam_oh_no_parent_control.so kiosk\n' in stack
    assert 'ingroup wheel' in stack and 'ingroup sudo' not in stack
    gate.write_text('Name: empty profile\nAccount:\n')
    with pytest.raises(ValueError, match='empty managed PAM profile'):
        stage['pam_stack'](tmp_path)


def test_fedora_readiness_is_a_separate_required_boot_gate(fedora_payload):
    system = fedora_payload / 'usr/lib/systemd/system'
    # No additional process may inherit the daemon's SELinux-labelled runtime
    # directory. This is the integration that previously broke Fedora boot.
    assert not (system / 'fapolicyd.service.d/oh-no-parent-control-readiness.conf').exists()
    recovery = 'fapolicyd.service.d/oh-no-parent-control-recovery.conf'
    assert (system / recovery).read_bytes() == (ROOT / 'data/systemd' / recovery).read_bytes()
    assert (system / recovery).stat().st_mode & 0o7777 == 0o644
    gate = configparser.ConfigParser(interpolation=None)
    gate.read(system / 'oh-no-parent-control-execution-policy-ready.service')
    assert gate['Unit']['Requires'] == 'fapolicyd.service'
    assert gate['Unit']['After'] == 'fapolicyd.service'
    assert gate['Unit']['PartOf'] == 'fapolicyd.service'
    assert gate['Service']['Type'] == 'oneshot'
    assert gate['Service']['ExecStart'] == '/usr/libexec/oh-no-parent-control-execution-policy-ready'
    assert gate['Service']['RemainAfterExit'] == 'yes'
    assert gate['Service']['TimeoutStartSec'] == '90s'
    assert 'RuntimeDirectory' not in gate['Service']
    assert 'ExecStartPost' not in gate['Service']
    display = configparser.ConfigParser(interpolation=None)
    display.read(system / 'display-manager.service.d/oh-no-parent-control.conf')
    assert display['Unit']['Requires'] == 'oh-no-parent-control-execution-policy-ready.service'
    assert set(display['Unit']['After'].split()) == {
        'oh-no-parent-control-execution-policy-ready.service',
    }
    assert (fedora_payload / 'usr/libexec/oh-no-parent-control-execution-policy-ready').read_bytes() == (
        ROOT / 'tools/execution_policy_ready.py').read_bytes()
    manifest = json.loads((fedora_payload / 'usr/share/oh-no-parent-control/package-activation.json').read_text())
    entries = {entry['path']: entry for entry in manifest['files']}
    assert entries['usr/lib/systemd/system/' + recovery]['activation'] == 'reboot'
    assert entries['usr/lib/systemd/system/oh-no-parent-control-execution-policy-ready.service']['activation'] == 'reboot'
    canary = '00-oh-no-parent-control-canary.rules'
    rule = fedora_payload / 'usr/share/oh-no-parent-control' / canary
    assert rule.read_bytes() == (ROOT / 'data/fapolicyd' / canary).read_bytes()
    assert entries['usr/share/oh-no-parent-control/' + canary]['activation'] == 'reboot'
    # Fedora's known-libs default installs 42-trusted-elf.rules, whose execute
    # allow also matches trusted RPM-owned scripts. The canary must precede it.
    assert canary < '42-trusted-elf.rules'
    assert [line for line in rule.read_text().splitlines() if line and not line.startswith('#')] == [
        'deny perm=execute uid=0 : path=/usr/libexec/oh-no-parent-control-execution-policy-probe',
    ]
    spec = (ROOT / 'rpm/oh-no-parent-control.spec.in').read_text()
    assert '%{_unitdir}/oh-no-parent-control-execution-policy-ready.service\n' in spec
    assert '%{_unitdir}/' + recovery + '\n' in spec
    assert '%{_unitdir}/fapolicyd.service.d/oh-no-parent-control-readiness.conf' not in spec


@pytest.mark.parametrize('distribution', ['ubuntu', 'fedora'])
def test_shared_source_check_rejects_broken_lifecycle_adapters(tmp_path, monkeypatch, distribution):
    monkeypatch.syspath_prepend(str(ROOT / 'packaging'))
    check = runpy.run_path(str(ROOT / 'packaging/check_package.py'))['check_lifecycle']
    shutil.copytree(ROOT / 'packaging', tmp_path / 'packaging')
    check(tmp_path)
    adapter = tmp_path / 'packaging' / f'{distribution}.inc'
    adapter.write_text(adapter.read_text().replace('# @create_account@\n', '# @create_account@\nif then\n'))
    with pytest.raises(ValueError, match=f'{distribution} postinst:'):
        check(tmp_path)


def test_reproducible_rpm_sources_use_the_same_allowlist_as_ppa(tmp_path):
    outputs = []
    for name, mask in (('first', 0o002), ('second', 0o077)):
        workspace = tmp_path / name
        workspace.mkdir()
        previous = os.umask(mask)
        try:
            top, spec, archive, identity = build_rpm.sources(ROOT, workspace, '0.1.dev')
        finally:
            os.umask(previous)
        assert all(path.stat().st_mode & 0o7777 == 0o644 for path in (spec, archive, identity))
        outputs.append((spec.read_bytes(), archive.read_bytes(), identity.read_bytes()))
        with tarfile.open(archive) as contents:
            selected = {Path(*Path(member.name).parts[1:]) for member in contents if member.isfile()}
            assert selected == set(package_inputs.paths(ROOT))
            assert all(member.uid == member.gid == 0 for member in contents)
        assert 'Release:        0.1.dev%{?dist}' in spec.read_text()
        assert not any(top.glob('RPMS/*/*.rpm'))
    assert outputs[0] == outputs[1]


def test_rpm_refreshes_only_for_exact_pam_services_after_the_transaction(tmp_path):
    spec = tmp_path / 'product.spec'
    spec.write_text((ROOT / 'rpm/oh-no-parent-control.spec.in').read_text()
                    .replace('@VERSION@', '1.0').replace('@RELEASE@', '1'))
    parsed = subprocess.run(['rpmspec', '--parse', str(spec)], capture_output=True, text=True,
                            check=True, timeout=30, pass_fds=scratch_descriptors()).stdout
    helper = tmp_path / 'usr/libexec/oh-no-parent-control-fedora-pam'
    helper.parent.mkdir(parents=True)
    helper.write_text('#!/bin/sh\ntest "$ONPC_RPM_SCRIPTLET" = 1 || exit 1\necho "$@"\n')
    helper.chmod(0o755)
    pending = tmp_path / 'run'
    pending.mkdir()

    def trigger(phase, files=''):
        watched, section = parsed.split(f'%transfiletrigger{phase} -- ')[1].split('\n%', 1)[0].split('\n', 1)
        assert watched == '/etc/pam.d /usr/lib/pam.d' + (' /usr/share/wayland-sessions' if phase == 'in' else '')
        script = relocate_system_paths(section, tmp_path)
        return subprocess.run(['/bin/sh', '-c', script], input=files, env={'PATH': '/usr/bin:/bin'},
                              capture_output=True, text=True, check=True, timeout=10,
                              pass_fds=scratch_descriptors()).stdout

    unrelated = '/etc/pam.d/kde.rpmnew\n/usr/lib/pam.d/plasmalogin-test\n/etc/pam.d/kde-face/local\n'
    assert trigger('un', unrelated) == trigger('in', unrelated) == trigger('postun') == ''
    assert trigger('in', unrelated + '/usr/lib/pam.d/plasmalogin-autologin\n') == 'refresh\n'
    assert trigger('un', '/etc/pam.d/kde-fingerprint\n') == ''
    assert trigger('postun') == 'refresh\n'
    assert trigger('un', '/etc/pam.d/kde\n') == ''
    assert trigger('in', '/etc/pam.d/kde\n/usr/lib/pam.d/plasmalogin-greeter\n') == 'refresh\n'
    assert trigger('postun') == ''
    assert not list(pending.iterdir())

    # A Plasma pair that arrived after the product is configured once, by the
    # same configuration as an update. An unanswered question only refreshes.
    lifecycle = tmp_path / 'usr/share/oh-no-parent-control/lifecycle/postinst'
    lifecycle.parent.mkdir(parents=True)
    lifecycle.write_text('echo "lifecycle $@"\n')
    session = f'{tmp_path}/usr/share/wayland-sessions/plasma.desktop\n'
    assert trigger('in', session) == trigger('in', '/usr/lib/pam.d/plasmalogin\n') == 'refresh\n'
    assert trigger('in', session.strip() + '.rpmnew\n') == ''
    for answer, expected in (('echo yes', 'lifecycle configure\n'), ('echo no', 'refresh\n'),
                             ('echo yes; exit 1', 'refresh\n')):
        helper.write_text(f'#!/bin/sh\nif [ "$1" = desktop-setup-needed ]; then {answer}; exit; fi\necho "$@"\n')
        assert trigger('in', session) == trigger('in', '/usr/lib/pam.d/plasmalogin\n') == expected


@pytest.fixture
def rpm_dependencies(tmp_path):
    """Exercise RPM's real dependency checks without installing any package."""
    if not all(shutil.which(tool) for tool in ('rpm', 'rpmbuild', 'rpmspec')):
        pytest.skip('RPM dependency checks require rpm, rpmbuild and rpmspec')

    def run(arguments):
        return subprocess.run(arguments, capture_output=True, text=True,
                              timeout=120, pass_fds=scratch_descriptors())

    spec = tmp_path / 'product.spec'
    spec.write_text((ROOT / 'rpm/oh-no-parent-control.spec.in').read_text()
                    .replace('@VERSION@', '1.0').replace('@RELEASE@', '1'))
    # Our maintained builder targets Fedora 44; that artifact must still enforce
    # the minimum when installed on Fedora 45 or during a distribution upgrade.
    parsed = run(['rpmspec', '--define', 'fedora 44', '--parse', str(spec)])
    assert parsed.returncode == 0, parsed.stdout + parsed.stderr
    requirements = [line for line in parsed.stdout.splitlines() if line.startswith('Requires:')]

    def build(name, dependencies):
        directory = tmp_path / name
        directory.mkdir()
        source = directory / 'fixture.spec'
        source.write_text(f'Name: {name}\nVersion: 1\nRelease: 1\n'
                          'Summary: Dependency fixture\nLicense: MIT\nBuildArch: noarch\n'
                          f'{dependencies}\n%description\nDependency fixture\n%files\n')
        result = run(['rpmbuild', '--define', f'_topdir {directory}',
                      '--define', f'_tmppath {directory}', '-bb', str(source)])
        assert result.returncode == 0, result.stdout + result.stderr
        package, = directory.glob('RPMS/noarch/*.rpm')
        return str(package)

    def check(names, environments):
        selected = '\n'.join(line for line in requirements if any(name in line for name in names))
        assert selected
        product = build('dependency-product', selected)
        for index, (packages, failure) in enumerate(environments):
            provides = '\n'.join(f'Provides: {package}' for package in packages)
            environment = build(f'dependency-environment-{index}', provides)
            database = tmp_path / f'database-{index}'
            database.mkdir()
            result = run(['rpm', '--dbpath', str(database), '--test', '-U', product, environment])
            assert (result.returncode == 0) == (failure is None), result.stdout + result.stderr
            if failure:
                assert failure in result.stderr

    return check


def test_rpm_needs_a_complete_desktop_pair_and_reminders_on_plasma(rpm_dependencies):
    gnome = ('gdm', 'gnome-shell')
    plasma = ('plasma-login-manager', 'plasma-workspace', 'layer-shell-qt')
    rpm_dependencies(gnome + plasma, [
        (gnome, None), (plasma, None), (gnome + plasma, None),
        (('gdm', 'plasma-workspace', 'layer-shell-qt'), 'gnome-shell'),
        (('plasma-login-manager', 'gnome-shell'), 'plasma-workspace'),
        (plasma[:-1], 'layer-shell-qt'),
    ])


def test_fapolicyd_minimum_follows_installing_fedora_release(rpm_dependencies):
    environments = []
    for fedora, fapolicyd, accepted in (
            ('44', '2.0.1', True), ('45', '2.0.1', False),
            ('45', '2.0.2', True), ('46', '2.1', True),
            (None, '2.0.1', True), ('44', None, False)):
        provides = []
        if fedora:
            provides.append(f'fedora-release-common = {fedora}')
        if fapolicyd:
            provides.append(f'fapolicyd = {fapolicyd}')
        environments.append((provides, None if accepted else 'fapolicyd'))
    rpm_dependencies(('fapolicyd',), environments)


@pytest.mark.parametrize('release', ['../bad', '1;touch bad', '1%{evil}', '1-2', '', 'dev'])
def test_invalid_rpm_release_is_refused(release):
    with pytest.raises(ValueError, match='RPM release'):
        build_rpm.metadata(ROOT, release)


def test_missing_rpm_builder_preserves_sources_and_reports_failure(tmp_path, monkeypatch):
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    output = tmp_path / 'output/rpm'
    monkeypatch.setattr(build_rpm, 'scratch_directory', lambda: scratch)
    monkeypatch.setattr(build_rpm, 'native_fedora44', lambda: False)
    monkeypatch.setattr(build_rpm.shutil, 'which', lambda name: None)
    with pytest.raises(ValueError, match='builder is missing'):
        build_rpm.build(ROOT, output)
    assert (output / 'oh-no-parent-control.spec').is_file()
    assert len(list(output.glob('*.tar.xz'))) == 1
    assert not list(output.glob('*.rpm'))
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize('failed', [False, True])
def test_rpm_binary_build_uses_fedora_mock_and_retains_failure_evidence(tmp_path, monkeypatch, failed):
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    output = tmp_path / 'output/rpm'
    monkeypatch.setattr(build_rpm, 'scratch_directory', lambda: scratch)
    monkeypatch.setattr(build_rpm, 'native_fedora44', lambda: False)
    monkeypatch.setattr(build_rpm, 'scratch_descriptors', lambda: ())
    monkeypatch.setattr(build_rpm.shutil, 'which', lambda name: '/fixture/' + name)
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1')
    commands = []
    original_run = subprocess.run

    def run(arguments, **kwargs):
        if arguments[0] not in ('mock', 'rpmbuild'):
            return original_run(arguments, **kwargs)
        commands.append(arguments)
        assert kwargs['env']['SOURCE_DATE_EPOCH'] == str(build_rpm.metadata(ROOT, '0.1.dev')[1])
        if arguments[0] == 'rpmbuild':
            assert '-bs' in arguments and '-ba' not in arguments
            (kwargs['cwd'] / 'SRPMS/package.src.rpm').write_bytes(b'fixture srpm')
        else:
            assert arguments[1:3] == ['--root', 'fedora-44-x86_64']
            result = Path(arguments[-1])
            result.mkdir()
            (result / 'build.log').write_text('retained mock log')
            if failed:
                raise subprocess.CalledProcessError(7, arguments)
            (result / 'oh-no-parent-control-1.2-0.1.dev.fc44.x86_64.rpm').write_bytes(b'fixture fedora rpm')
        return subprocess.CompletedProcess(arguments, 0)

    monkeypatch.setattr(build_rpm.subprocess, 'run', run)
    if failed:
        with pytest.raises(subprocess.CalledProcessError):
            build_rpm.build(ROOT, output)
    else:
        build_rpm.build(ROOT, output)
    assert [command[0] for command in commands] == ['rpmbuild', 'mock']
    assert (output / 'package.src.rpm').read_bytes() == b'fixture srpm'
    assert (output / 'build.log').read_text() == 'retained mock log'
    assert (output / 'oh-no-parent-control-1.2-0.1.dev.fc44.x86_64.rpm').exists() != failed
    assert list(scratch.iterdir()) == []


def test_rpm_export_preserves_substituted_artifact(tmp_path):
    source = tmp_path / 'source/package.rpm'
    source.parent.mkdir()
    source.write_bytes(b'new')
    output = tmp_path / 'output'
    output.mkdir()
    foreign = tmp_path / 'foreign'
    foreign.write_bytes(b'preserved')
    (output / 'package.rpm').symlink_to(foreign)
    with pytest.raises(ValueError, match='substituted RPM artifact'):
        build_rpm.export(source, output)
    assert foreign.read_bytes() == b'preserved'


def test_rpm_scriptlets_are_standalone_and_upgrade_removal_is_inert(tmp_path):
    renderer = runpy.run_path(str(ROOT / 'packaging/render_lifecycle.py'))
    renderer['rpm_scripts'](ROOT, tmp_path)
    for script in tmp_path.iterdir():
        result = subprocess.run(['/bin/sh', '-n', str(script)], capture_output=True, text=True, timeout=10,
                                pass_fds=scratch_descriptors())
        assert result.returncode == 0, (script.name, result.stderr)
        assert '#ONPC-LIFECYCLE' not in script.read_text()
    for name in ('rpm-preun', 'rpm-postun'):
        result = subprocess.run(['/bin/sh', str(tmp_path / name), '1'],
                                capture_output=True, text=True, timeout=10, env={},
                                pass_fds=scratch_descriptors())
        assert result.returncode == 0
        assert result.stdout == result.stderr == ''


def test_rpm_native_macro_expansion_preserves_runtime_package_queries(tmp_path):
    renderer = runpy.run_path(str(ROOT / 'packaging/render_lifecycle.py'))
    renderer['rpm_scripts'](ROOT, tmp_path)
    for path in sorted(tmp_path.glob('rpm-*')):
        # Standalone recovery scriptlets exceed Linux's per-argument limit.
        # Read their exact bytes inside RPM and use its native macro expander.
        expression = ('%{lua:local f=assert(io.open(' + json.dumps(str(path)) +
                      ', "rb")); local source=f:read("*a"); f:close(); '
                      'io.write(rpm.expand(source))}')
        result = subprocess.run([
            'rpm', '--define', 'name oh-no-parent-control',
            '--define', 'NAME oh-no-parent-control', '--eval', expression,
        ], capture_output=True, text=True, timeout=10, pass_fds=scratch_descriptors())
        assert result.returncode == 0, result.stderr
        assert result.stdout.rstrip('\n') == rpm_script_source(path).rstrip('\n'), path.name
        if path.name in ('rpm-pretrans', 'rpm-pre', 'rpm-postun'):
            assert "'--queryformat', '%{NAME}', 'fapolicyd'" in result.stdout
            assert "'--queryformat', '%{name}|%{reason}'" in result.stdout
        if path.name == 'rpm-postun':
            assert "'--queryformat', '%{NAME}\\n'" in result.stdout
    # The installed helper is executed directly and must not keep RPM escapes.
    assert "'--queryformat', '%{NAME}'" in (tmp_path / 'preinst').read_text()
    assert "'--queryformat', '%%{NAME}'" not in (tmp_path / 'postrm').read_text()


@pytest.mark.parametrize('state', ['active', 'activating', 'failed', 'inactive'])
def test_fedora_removal_clears_readiness_after_detaching_display_manager(machine, state):
    machine.baseline(active=True, enabled=True, rules='administrator policy\n')
    pending = machine.root / 'run/oh-no-parent-control-pam-refresh'
    pending.mkdir(parents=True)
    rule = machine.integration('fapolicyd-canary', 'etc/fapolicyd/rules.d/00-oh-no-parent-control-canary.rules')
    result = machine.run('postrm', 'remove', distribution='fedora', READINESS_STATE=state)
    assert result.returncode == 0, result.stderr
    assert not rule.exists()
    assert not pending.exists()
    assert not (machine.root / 'var/lib/oh-no-parent-control/installed-fapolicyd-canary').exists()
    commands = machine.commands.splitlines()
    unit = 'oh-no-parent-control-execution-policy-ready.service'
    if state in ('active', 'activating'):
        cleanup = f'systemctl stop {unit}'
    elif state == 'failed':
        cleanup = f'systemctl reset-failed {unit}'
    else:
        assert f'systemctl stop {unit}' not in commands
        assert f'systemctl reset-failed {unit}' not in commands
        return
    assert commands.index('systemctl daemon-reload') < commands.index(cleanup)
    # Baseline restoration requires a verified restart, not a queued reload.
    assert commands.index(cleanup) < commands.index('systemctl restart fapolicyd.service')
    assert 'systemctl stop fapolicyd.service' not in commands
    assert not any('gdm.service' in command for command in commands)


def test_fedora_readiness_cleanup_failure_preserves_policy_baseline_for_retry(machine):
    machine.baseline(active=True, enabled=True, rules='administrator policy\n')
    result = machine.run('postrm', 'remove', distribution='fedora',
                         READINESS_STATE='active', READINESS_STOP_STATUS='9')
    assert result.returncode == 9
    assert (machine.root / 'var/lib/oh-no-parent-control/fapolicyd-before-install/complete').exists()
    assert 'fapolicyd-cli --reload-rules' not in machine.commands
    retry = machine.run('postrm', 'remove', distribution='fedora', READINESS_STATE='active')
    assert retry.returncode == 0, retry.stderr
    assert not (machine.root / 'var/lib/oh-no-parent-control/fapolicyd-before-install').exists()


def test_fedora_original_stock_rules_restore_inactive_disabled_service_and_clear_provenance(machine):
    machine.baseline(rules='stock pre-install policy\n')
    stock = machine.write('etc/fapolicyd/rules.d/90-deny-execute.rules', 'stock policy\n')
    original = machine.integration('fapolicyd-original-policy',
                                   'etc/fapolicyd/rules.d/02-oh-no-parent-control-original-allow.rules')
    receipt = machine.write('var/lib/oh-no-parent-control/fedora-execution-policy.json', 'owned provenance\n')
    result = machine.run('postrm', 'remove', distribution='fedora',
                         SERVICE_ACTIVE='1', SERVICE_ENABLED='1', ORIGINAL_STOCK_POLICY='yes')
    assert result.returncode == 0, result.stderr
    assert 'systemctl stop fapolicyd.service' in machine.commands
    assert 'systemctl disable fapolicyd.service' in machine.commands
    assert stock.read_text() == 'stock policy\n'
    assert not original.exists() and not receipt.exists()
    assert (machine.root / 'etc/fapolicyd/compiled.rules').read_text() == 'stock pre-install policy\n'


@pytest.mark.parametrize('changed', ['content', 'symlink'])
def test_fedora_modified_original_allow_refuses_removal_before_erasure(machine, changed):
    path = machine.integration('fapolicyd-original-policy',
                               'etc/fapolicyd/rules.d/02-oh-no-parent-control-original-allow.rules')
    if changed == 'content':
        path.write_text('administrator policy\n')
    else:
        path.unlink()
        path.symlink_to(machine.write('administrator-policy', 'administrator policy\n'))
    result = machine.run('prerm', 'remove', distribution='fedora')
    assert result.returncode != 0
    assert path.read_text() == 'administrator policy\n'
    assert 'uninstall --remove' not in machine.commands


@pytest.fixture
def fedora_removal_machine(tmp_path):
    return Machine(tmp_path, 'fedora')


@pytest.mark.parametrize('scriptlet', ['preun', 'postun'])
def test_rpm_upgrade_erasure_callbacks_leave_replacement_state_untouched(
    fedora_removal_machine, scriptlet,
):
    machine = fedora_removal_machine
    machine.kiosk()
    machine.baseline(rules='installed policy\n')
    hook = machine.integration('gdm-presession', machine.gdm_hook)
    prefs = machine.write('var/lib/oh-no-parent-control/preferences/1004.json', '{}')
    grant = machine.write('var/lib/oh-no-parent-control/grants/1004.json', 'saved grant\n')
    grant.parent.chmod(0o700)
    result = machine.run_rpm(scriptlet, 1, KIOSK_ACTIVE='1')
    assert result.returncode == 0, result.stderr
    assert machine.commands == ''
    assert hook.exists() and prefs.exists()
    assert grant.read_text() == 'saved grant\n'
    assert (machine.root / 'account').exists()
    assert (machine.root / 'var/lib/oh-no-parent-control/fapolicyd-before-install/complete').exists()


@pytest.mark.parametrize('failure', ['remove', 'pam'])
@pytest.mark.parametrize('restore_failure', [False, True])
def test_rpm_preun_refusal_restores_before_releasing_owned_mask(
    fedora_removal_machine, failure, restore_failure,
):
    machine = fedora_removal_machine
    result = machine.run_rpm('preun', 0,
                             REMOVE_FAILURE='7' if failure == 'remove' else '0',
                             PAM_REMOVE_FAILURE='8' if failure == 'pam' else '0',
                             RESTORE_FAILURE='9' if restore_failure else '0')
    assert result.returncode == (7 if failure == 'remove' else 8)
    mask = machine.root / 'run/systemd/system/oh-no-parent-control-broker.service'
    # The RPM wrapper must return the original refusal even when rollback fails.
    assert 'uninstall --restore' in machine.commands
    assert mask.is_symlink() == restore_failure
    assert (machine.root / 'var/lib/oh-no-parent-control/uninstall-broker-mask').exists() == restore_failure
    if not restore_failure:
        assert machine.commands.index('uninstall --restore') < machine.commands.index('systemctl unmask')
        commands = [line.rstrip() for line in machine.commands.splitlines()]
        pam = 'distro-pam --distribution fedora '
        assert (pam + 'restore' in commands) == (failure == 'pam')
        assert (pam + 'activate-desktop' in commands) == (failure == 'pam')
        assert commands.index('session-gate-sync') < commands.index(pam + 'verify')
        assert commands.index(pam + 'verify') < commands.index('kiosk-lifecycle --distribution fedora rollback')
    else:
        assert 'systemctl unmask' not in machine.commands
    retry = machine.run_rpm('preun', 0)
    assert retry.returncode == 0, retry.stderr
    assert mask.is_symlink()
    assert 'distro-pam --distribution fedora remove' in machine.commands


@pytest.mark.parametrize('failure', ['trust', 'readiness', 'kiosk'])
def test_rpm_postun_erased_payload_cleanup_retains_retry_records(
    fedora_removal_machine, failure,
):
    machine = fedora_removal_machine
    machine.kiosk()
    machine.baseline(active=True, enabled=True, rules='administrator policy\n')
    machine.integration('child-extension-trust',
                        'etc/fapolicyd/trust.d/oh-no-parent-control.trust')
    prefs = machine.write('var/lib/oh-no-parent-control/preferences/1004.json', '{}')
    grant = machine.write('var/lib/oh-no-parent-control/grants/1004.json', 'saved grant\n')
    grant.parent.chmod(0o700)
    log = machine.write('var/log/oh-no-parent-control/broker/day.log', 'retained log')
    provenance = machine.write('var/lib/oh-no-parent-control/fedora-execution-policy.json', 'owned receipt')
    # RPM has erased all product helpers before postun. Its callback is embedded
    # standalone shell and must finish without reconstructing the payload.
    for relative in ('usr/libexec/oh-no-parent-control-uninstall',
                     'usr/libexec/oh-no-parent-control-fedora-pam',
                     'usr/libexec/oh-no-parent-control-distro-pam',
                     'usr/libexec/oh-no-parent-control-kiosk-lifecycle'):
        (machine.root / relative).unlink()
    result = machine.run_rpm('postun', 0, SERVICE_ACTIVE='1',
                             TRUST_UPDATE_STATUS='7' if failure == 'trust' else '0',
                             READINESS_STATE='active',
                             READINESS_STOP_STATUS='9' if failure == 'readiness' else '0',
                             HOME_UID='2000' if failure == 'kiosk' else '1006')
    assert result.returncode == {'trust': 7, 'readiness': 9, 'kiosk': 1}[failure]
    marker = machine.root / 'var/lib/oh-no-parent-control/package-created-kiosk-uid'
    assert marker.exists()
    assert provenance.exists(), 'failed post-erase must retain original-policy provenance'
    assert prefs.read_text() == '{}' and log.read_text() == 'retained log'
    assert grant.read_text() == 'saved grant\n'
    if failure != 'kiosk':
        assert (machine.root / 'var/lib/oh-no-parent-control/fapolicyd-before-install/complete').exists()
    result = machine.run_rpm('postun', 0, SERVICE_ACTIVE='1', READINESS_STATE='active')
    assert result.returncode == 0, result.stderr
    assert not marker.exists()
    assert not provenance.exists()
    assert not (machine.root / 'home/oh-no-parent-control').exists()
    assert not (machine.root / 'var/lib/oh-no-parent-control/fapolicyd-before-install').exists()
    assert prefs.exists() and log.exists()
    assert not grant.parent.exists()
    assert 'uninstall --' not in machine.commands and 'fedora-pam ' not in machine.commands
    assert 'distro-pam ' not in machine.commands and 'kiosk-lifecycle ' not in machine.commands
    assert not (machine.root / 'usr/share/oh-no-parent-control/lifecycle/postinst').exists()


@pytest.mark.parametrize('preflight_refuses', [True, False])
def test_rpm_erase_never_restores_a_prior_committed_retirement(fedora_removal_machine, preflight_refuses):
    machine = fedora_removal_machine
    machine.kiosk()
    snapshot = machine.write('var/lib/oh-no-parent-control/uninstall-enforcement.json', 'rollback\n')
    grant = machine.write('var/lib/oh-no-parent-control/grants.removed/1004.json', 'saved grant\n')
    grant.parent.chmod(0o700)
    # A late preun refusal reaches capture first. An early one enters the
    # RPM abort callback directly, as after unpack without configuration.
    machine.write('usr/libexec/oh-no-parent-control-uninstall', '''#!/bin/sh
if [ -e "$AUDIT_ROOT/var/lib/oh-no-parent-control/uninstall-enforcement.json" ]; then
    touch "$AUDIT_ROOT/stale-snapshot-used"
fi
printf 'uninstall %s\\n' "$1" >> "$AUDIT_ROOT/commands"
if [ "$1" = --remove ]; then exit 7; fi
''').chmod(0o755)
    if preflight_refuses:
        lease = machine.write('run/oh-no-parent-control-kiosk-admission.lock')
        with lease.open('rb') as held:
            fcntl.flock(held, fcntl.LOCK_SH)
            result = machine.run_rpm('preun', 0, KIOSK_ACTIVE='1')
        assert 'sign out of the kiosk session before removal' in result.stderr
        assert 'session-gate-sync' not in machine.commands
        assert 'kiosk-lifecycle' not in machine.commands
        assert [line for line in machine.commands.splitlines() if line.startswith('distro-pam ')] == [
            'distro-pam --distribution fedora verify-desktop-removal']
    else:
        result = machine.run_rpm('preun', 0)
    assert result.returncode == (1 if preflight_refuses else 7), result.stderr
    assert ('uninstall --remove' in machine.commands) == (not preflight_refuses)
    assert 'uninstall --restore' in machine.commands
    assert not (machine.root / 'stale-snapshot-used').exists()
    assert not snapshot.exists() and not grant.parent.exists()


def test_ubuntu_removal_does_not_touch_fedora_readiness(machine):
    result = machine.run('postrm', 'remove', READINESS_STATE='active', READINESS_STOP_STATUS='9')
    assert result.returncode == 0, result.stderr
    assert 'oh-no-parent-control-execution-policy-ready.service' not in machine.commands


@pytest.mark.parametrize('phase', ['prerm', 'postrm'])
@pytest.mark.parametrize('changed', ['content', 'symlink'])
def test_fedora_removal_preserves_modified_canary(machine, phase, changed):
    rule = machine.integration('fapolicyd-canary', 'etc/fapolicyd/rules.d/00-oh-no-parent-control-canary.rules')
    if changed == 'content':
        rule.write_text('administrator rule\n')
    else:
        rule.unlink()
        rule.symlink_to(machine.write('administrator-rule', 'administrator rule\n'))
    result = machine.run(phase, 'remove', distribution='fedora')
    assert result.returncode != 0
    assert rule.read_text() == 'administrator rule\n'
    assert 'systemctl stop' not in machine.commands
    assert 'fapolicyd-cli --reload-rules' not in machine.commands


def test_fedora_install_refuses_unowned_canary_before_package_effects(machine):
    machine.write('etc/os-release', 'ID=fedora\nVERSION_ID=44\nVARIANT_ID=workstation\n')
    machine.write('test-bin/authselect', '#!/bin/sh\ncase "$1" in current) echo local;; esac\n').chmod(0o755)
    rule = machine.write('etc/fapolicyd/rules.d/00-oh-no-parent-control-canary.rules', 'administrator rule\n')
    result = machine.run('preinst', 'install', distribution='fedora')
    assert result.returncode != 0
    assert 'canary path already exists' in result.stderr
    assert rule.read_text() == 'administrator rule\n'
    assert not machine.commands


@pytest.mark.parametrize('package_machine', ['fedora'], indirect=True)
@pytest.mark.parametrize('failure', [None, 'migration', 'compile', 'reload', 'readiness', 'desktop', 'broker'])
def test_fedora_rpm_scriptlet_owns_configuration_and_preserves_failures(
    package_machine, tmp_path, failure,
):
    root, state, run = package_machine
    expiry = root / 'usr/lib/systemd/system/oh-no-parent-control-plasma-expiry.service'
    expiry.parent.mkdir(parents=True, exist_ok=True)
    expiry.touch()
    renderer = runpy.run_path(str(ROOT / 'packaging/render_lifecycle.py'))
    scripts = tmp_path / 'rpm-lifecycle'
    renderer['rpm_scripts'](ROOT, scripts)
    # Execute the actual RPM transaction callback with the existing isolated
    # service/account machine, without a Make installation or repair step.
    source = rpm_script_source(scripts / 'rpm-posttrans')
    (root / 'postinst').write_text(relocate_system_paths(source, root))
    spec = (ROOT / 'rpm/oh-no-parent-control.spec.in').read_text()
    assert '%posttrans -f rpm-lifecycle/rpm-posttrans' in spec
    for dependency in ('authselect', 'fapolicyd', 'malcontent >= 0.14.0',
                       'malcontent-libs >= 0.14.0', 'malcontent-pam >= 0.14.0',
                       'policycoreutils', 'shadow-utils', 'systemd'):
        assert f'Requires:       {dependency}\n' in spec
    result = run(IMPACTS='process-restart\nreboot',
                 MIGRATION_STATUS='7' if failure == 'migration' else '0',
                 RULE_COMPILE_STATUS='10' if failure == 'compile' else '0',
                 RULE_RELOAD_STATUS='11' if failure == 'reload' else '0',
                 READINESS_STATUS='9' if failure == 'readiness' else '0',
                 CONFIGURE_FAILURE='desktop' if failure == 'desktop' else '',
                 BROKER_STATUS='8' if failure == 'broker' else '0')
    if failure:
        assert result.returncode == {'migration': 7, 'compile': 10, 'reload': 11,
                                     'readiness': 9, 'desktop': 1, 'broker': 1}[failure]
        assert (state / 'package-activation-pending').exists()
        assert (state / 'previous-package-activation.json').exists()
        # Every pre-activation failure must retain the D-Bus startup exclusion.
        assert (state / 'migration-in-progress').exists() == (failure != 'broker')
        if failure in ('compile', 'reload', 'readiness', 'desktop'):
            assert 'systemctl --system restart oh-no-parent-control-broker.service' not in (root / 'commands').read_text()
            if failure == 'desktop':
                commands = (root / 'commands').read_text().splitlines()
                assert 'oh-no-parent-control-fedora-pam activate-desktop' in commands
                assert 'oh-no-parent-control-kiosk-lifecycle --distribution fedora release' not in commands
            if failure in ('compile', 'reload'):
                assert 'systemctl start oh-no-parent-control-execution-policy-ready.service' not in (root / 'commands').read_text()
            retry = run(IMPACTS='process-restart\nreboot')
            assert retry.returncode == 0, retry.stderr
            assert not (state / 'package-activation-pending').exists()
        return
    assert result.returncode == 0, result.stderr
    commands = (root / 'commands').read_text().splitlines()
    canary = '00-oh-no-parent-control-canary.rules'
    assert (root / 'etc/fapolicyd/rules.d' / canary).read_bytes() == (ROOT / 'data/fapolicyd' / canary).read_bytes()
    assert (state / 'installed-fapolicyd-canary').read_bytes() == (ROOT / 'data/fapolicyd' / canary).read_bytes()
    pam = 'oh-no-parent-control-distro-pam --distribution fedora install'
    assert commands.index('systemctl stop oh-no-parent-control-plasma-expiry.service') < commands.index(pam)
    assert commands.index('oh-no-parent-control-migrate-state ') < commands.index(pam)
    assert 'systemd-sysusers malcontent-timer-extension-agent.conf malcontent-timerd.conf malcontent-webd.conf' in commands
    assert 'systemctl enable fapolicyd.service malcontent-timerd.service malcontent-timer-extension-agent.service' in commands
    assert 'systemctl start fapolicyd.service malcontent-timerd.service malcontent-timer-extension-agent.service' in commands
    readiness = 'systemctl start oh-no-parent-control-execution-policy-ready.service'
    assert commands.index('systemctl start fapolicyd.service malcontent-timerd.service malcontent-timer-extension-agent.service') < commands.index(readiness)
    assert commands.index('fagenrules ') < commands.index('fapolicyd-cli --reload-rules')
    assert commands.index('fapolicyd-cli --reload-rules') < commands.index(readiness)
    commit = 'oh-no-parent-control-kiosk-lifecycle --distribution fedora commit'
    release = 'oh-no-parent-control-kiosk-lifecycle --distribution fedora release'
    assert commands.count(commit) == commands.count(release) == 1
    sync = 'oh-no-parent-control-session-gate-sync '
    activate = 'oh-no-parent-control-distro-pam --distribution fedora activate-desktop'
    assert commands.index(pam) < commands.index(readiness) < commands.index(sync) < commands.index(activate)
    assert commands.index(activate) < commands.index(commit) < commands.index(release)
    assert (root / 'rpm-pam-actions').read_text().splitlines() == ['install', 'activate-desktop']
    assert commands.index(release) < commands.index('systemctl --system restart oh-no-parent-control-broker.service')
    assert not any('kiosk-confinement-integration' in command for command in commands)
    assert commands.index(readiness) < commands.index('systemctl --system restart oh-no-parent-control-broker.service')
    assert 'oh-no-parent-control-provision --kiosk-user oh-no-parent-control' in commands
    assert any(command.startswith('restorecon -R ') for command in commands)
    assert 'systemctl --system restart oh-no-parent-control-broker.service' in commands
    assert not (root / 'etc/gdm/PreSession/Default').exists()
    assert not (state / 'installed-gdm-presession').exists()
    assert not any('pam-auth-update' in command or 'deb-systemd-invoke' in command for command in commands)
    assert not (state / 'package-activation-pending').exists()
    assert (root / 'run/oh-no-parent-control-reboot-required').is_file()
    assert result.stdout.splitlines()[-1] == (
        '\033[1;32mPASS: Oh No! Parent Control package configuration completed successfully.\033[0m'
    )
    assert result.stderr.splitlines()[-1] == (
        '\033[1;31m*** REBOOT REQUIRED: reboot before using the kiosk session. ***\033[0m'
    )
    assert 'oh-no-parent-control: broker activation: restart' in result.stderr

    # Late Plasma installation uses the installed script without a new
    # pre-install step or pending activation comparison.
    (root / 'broker-active').touch()
    (root / 'postinst').write_text(relocate_system_paths((scripts / 'postinst').read_text(), root))
    result = run()
    assert (root / 'rpm-pam-actions').read_text().splitlines() == ['install', 'activate-desktop']
    assert result.returncode == 0, result.stderr
    reconfigured = (root / 'commands').read_text().splitlines()[len(commands):]
    stop = 'systemctl stop oh-no-parent-control-broker.service'
    quarantine = 'oh-no-parent-control-kiosk-lifecycle --distribution fedora prepare-install'
    start = 'systemctl --system start oh-no-parent-control-broker.service'
    assert reconfigured.index(stop) < reconfigured.index(quarantine) < reconfigured.index(pam)
    assert reconfigured.index(pam) < reconfigured.index(activate) < reconfigured.index(release) < reconfigured.index(start)
    assert not (state / 'migration-in-progress').exists()


def test_debian_wrapper_inlining_preserves_debhelper_boundary(tmp_path):
    renderer = runpy.run_path(str(ROOT / 'packaging/render_lifecycle.py'))
    staging = tmp_path / 'DEBIAN'
    staging.mkdir()
    for phase in renderer['PHASES']:
        source = (ROOT / 'debian' / phase).read_text().replace('#DEBHELPER#', 'echo debhelper-boundary')
        (staging / phase).write_text(source)
    renderer['expand_debian'](ROOT, tmp_path)
    script = (staging / 'postinst').read_text()
    assert script.index('echo debhelper-boundary') < script.index('oh-no-parent-control-package-notice --configured')
    assert '#ONPC-LIFECYCLE' not in script
    for phase in renderer['PHASES']:
        assert subprocess.run(['/bin/sh', '-n', str(staging / phase)], timeout=10,
                              pass_fds=scratch_descriptors()).returncode == 0


def test_spec_hashes_final_payload_and_copr_does_not_publish():
    spec = (ROOT / 'rpm/oh-no-parent-control.spec.in').read_text()
    assert '%global onpc_spec_install_post %{macrobody:__spec_install_post}' in spec
    assert '%define __spec_install_post %{onpc_spec_install_post}' in spec
    assert '_generate-package-activation-manifest' in spec
    assert 'GENERATE_ACTIVATION_MANIFEST=0' in spec
    assert 'Requires(postun): fapolicyd' in spec
    assert 'BuildRequires:  systemd-rpm-macros' in spec
    assert '%{_unitdir}/accounts-daemon.service.d/oh-no-parent-control.conf\n' in spec
    # Configuration touches the widget, so rpm --verify must ignore only its file times.
    assert ('\n%verify(not mtime) %{_datadir}/plasma/plasmoids/'
            'com.puffyslippers.ohnoParentControl/\n') in spec
    copr = (ROOT / '.copr/Makefile').read_text()
    assert '--srpm --output "$(outdir)"' in copr
    assert 'copr-cli' not in copr


@pytest.mark.parametrize('prerequisite_status', [0, 7])
def test_copr_make_entrypoint_exports_srpm_without_host_setup(tmp_path, prerequisite_status):
    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    package_inputs.copy(ROOT, checkout)
    # Exercise the same finite source context as local COPR validation; these
    # development helpers must remain absent from the product tarball.
    for relative in SCM_INPUTS:
        destination = checkout / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, destination)
    commands = tmp_path / 'commands'
    commands.mkdir()
    (commands / 'dnf').write_text(
        '#!/bin/sh\n[ "$*" = "-y install python3 rpm-build git-core" ] || exit 99\n'
        f'exit {prerequisite_status}\n')
    (commands / 'rpmbuild').write_text('''#!/usr/bin/python3
import pathlib, sys
args = sys.argv[1:]
assert '-bs' in args and '-ba' not in args
top = pathlib.Path(args[args.index('--define') + 1].removeprefix('_topdir '))
assert list((top / 'SOURCES').glob('*.tar.xz'))
assert (top / 'SPECS/oh-no-parent-control.spec').is_file()
(top / 'SRPMS/oh-no-parent-control.src.rpm').write_bytes(b'fixture srpm')
''')
    for command in commands.iterdir():
        command.chmod(0o755)
    output = tmp_path / 'copr output'
    result = subprocess.run(
        ['make', '-f', '.copr/Makefile', 'srpm', f'outdir={output}',
         'spec=rpm/oh-no-parent-control.spec.in'], cwd=checkout,
        env=os.environ | {'PATH': f'{commands}:/usr/bin:/bin'},
        capture_output=True, text=True, timeout=60, pass_fds=scratch_descriptors())
    if prerequisite_status:
        assert result.returncode != 0
        assert not output.exists()
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        assert (output / 'oh-no-parent-control.src.rpm').read_bytes() == b'fixture srpm'
        archive, = output.glob('*.tar.xz')
        with tarfile.open(archive) as contents:
            assert not any(member.name.endswith('/tools/test_storage.py') for member in contents)


def test_container_recipe_tracks_build_dependencies_without_freezing_runtime_edits(tmp_path):
    (tmp_path / 'rpm').mkdir()
    recipe = tmp_path / 'rpm/Containerfile'
    spec = tmp_path / 'rpm/oh-no-parent-control.spec.in'
    recipe.write_bytes((ROOT / 'rpm/Containerfile').read_bytes())
    original = (ROOT / 'rpm/oh-no-parent-control.spec.in').read_text()
    spec.write_text(original)
    first = rpm_builder.inputs(tmp_path)
    fedora46 = rpm_builder.inputs(tmp_path, target='fedora46')
    assert b'fedora:46\n' in fedora46[0]
    assert fedora46[2] != first[2]
    assert '@VERSION@' not in first[1] and '@RELEASE@' not in first[1]
    spec.write_text(original.replace('Requires:       accountsservice', 'Requires:       accountsservice >= 1'))
    assert rpm_builder.inputs(tmp_path)[2] == first[2]
    spec.write_text(original + '\nBuildRequires: extra-devel\n')
    assert rpm_builder.inputs(tmp_path)[2] != first[2]


def test_setup_prepares_a_private_container_context_and_propagates_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(rpm_builder, 'scratch_directory', lambda: tmp_path)
    monkeypatch.setattr(rpm_builder, 'scratch_descriptors', lambda: ())
    monkeypatch.setattr(rpm_builder.shutil, 'which', lambda name: '/fixture/' + name)
    commands = []

    def run(arguments, **kwargs):
        commands.append(arguments)
        if arguments[1] == 'build':
            context = Path(arguments[-1])
            assert {p.name for p in context.iterdir()} == {'Containerfile', 'oh-no-parent-control.spec'}
            assert 'dnf -y builddep' in (context / 'Containerfile').read_text()
            assert 'BuildRequires:  systemd-rpm-macros' in (context / 'oh-no-parent-control.spec').read_text()
            return subprocess.CompletedProcess(arguments, 0)
        assert arguments[1:5] == ['image', 'inspect', '--format', '{{.Id}}']
        return subprocess.CompletedProcess(arguments, 0, stdout='sha256:' + 'a' * 64 + '\n')

    monkeypatch.setattr(rpm_builder.subprocess, 'run', run)
    rpm_builder.setup(ROOT)
    assert [command[1] for command in commands] == ['build', 'image']
    assert list(tmp_path.iterdir()) == []

    def fail(arguments, **kwargs):
        raise subprocess.CalledProcessError(9, arguments)

    monkeypatch.setattr(rpm_builder.subprocess, 'run', fail)
    with pytest.raises(subprocess.CalledProcessError):
        rpm_builder.setup(ROOT)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('empty', [False, True])
def test_container_binary_build_is_offline_and_requires_a_product_rpm(tmp_path, monkeypatch, empty):
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    output = tmp_path / 'output'
    monkeypatch.setattr(build_rpm, 'scratch_directory', lambda: scratch)
    monkeypatch.setattr(build_rpm, 'scratch_descriptors', lambda: ())
    monkeypatch.setattr(build_rpm, 'native_fedora44', lambda: False)
    monkeypatch.setattr(build_rpm.shutil, 'which', lambda name: None if name == 'mock' else '/fixture/' + name)
    image_id = 'a' * 64
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1')
    original_run = subprocess.run
    commands = []
    lookups = []

    def run(arguments, **kwargs):
        if arguments[0] != 'podman':
            return original_run(arguments, **kwargs)
        if arguments[1] == 'image':
            assert empty, 'a preselected RPM build must not resolve the builder tag again'
            assert arguments[1:5] == ['image', 'inspect', '--format', '{{.Id}}']
            lookups.append(arguments[-1])
            return subprocess.CompletedProcess(arguments, 0, stdout='sha256:' + image_id + '\n')
        commands.append(arguments)
        assert arguments[arguments.index('--volume') + 2] == image_id
        assert '--network=none' in arguments and '--pull=never' in arguments
        assert '--userns=keep-id' in arguments and '--cap-drop=all' in arguments
        epoch = str(build_rpm.metadata(ROOT, '0.1.dev')[1])
        assert arguments[arguments.index('--env') + 1] == 'SOURCE_DATE_EPOCH=' + epoch
        assert kwargs['env']['SOURCE_DATE_EPOCH'] == epoch
        assert '--privileged' not in arguments
        top = kwargs['cwd']
        (top / 'SRPMS/package.src.rpm').write_bytes(b'fixture srpm')
        if not empty:
            binaries = top / 'RPMS/x86_64'
            binaries.mkdir()
            (binaries / 'oh-no-parent-control-1.2-0.1.dev.fc44.x86_64.rpm').write_bytes(b'fixture rpm')
        return subprocess.CompletedProcess(arguments, 0)

    monkeypatch.setattr(build_rpm.subprocess, 'run', run)
    if empty:
        with pytest.raises(ValueError, match='no product binary RPM'):
            build_rpm.build(ROOT, output)
        assert lookups == [rpm_builder.inputs(ROOT)[2]]
    else:
        with pytest.raises(ValueError, match='requires an exact image ID'):
            rpm_builder.command(ROOT, scratch, 'rpm', epoch=1, container_image=rpm_builder.inputs(ROOT)[2])
        build_rpm.build(ROOT, output, container_image=image_id)
        assert (output / 'oh-no-parent-control-1.2-0.1.dev.fc44.x86_64.rpm').read_bytes() == b'fixture rpm'
    assert len(commands) == 1
    assert (output / 'build.log').is_file()
    assert list(scratch.iterdir()) == []
