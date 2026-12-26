"""Exercise the production install map without a checkout on the import path."""

import configparser
import gettext
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
from types import ModuleType

import pytest

from tests.support.paths import ROOT
from tools.test_storage import scratch_descriptors


@pytest.fixture(scope="module")
def production_payload(tmp_path_factory):
    destination = tmp_path_factory.mktemp("production-payload")
    result = subprocess.run(
        ["make", "--no-print-directory", "_install-product-files",
         f"DESTDIR={destination}"],
        cwd=ROOT, capture_output=True, text=True,
        pass_fds=scratch_descriptors(),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return destination


def test_payload_excludes_development_files_and_keeps_runtime_assets(production_payload):
    paths = {
        path.relative_to(production_payload).as_posix()
        for path in production_payload.rglob("*") if path.is_file()
    }
    for path in paths:
        parts = Path(path).parts
        assert not {"docs", "tests", "test_user_icons", "__pycache__"}.intersection(parts), path
        assert not Path(path).name.startswith(("preview", "test_", "README")), path
        assert not path.endswith((".pyc", "thunderbird-default128.png", "THUNDERBIRD-BRANDING-LICENSE")), path
    for path in (
        "usr/share/doc/oh-no-parent-control/LICENSE",
        "usr/share/doc/oh-no-parent-control/COPYRIGHT",
        "usr/share/doc/oh-no-parent-control/NOTICE",
        "usr/share/oh-no-parent-control/package-activation.json",
        "usr/share/oh-no-parent-control/company_icon_32.png",
        "usr/lib/oh-no-parent-control/broker/oh_no_parent_control/data_migration.py",
        "usr/lib/oh-no-parent-control/broker/oh_no_parent_control/grant_store.py",
        "usr/lib/oh-no-parent-control/broker/oh_no_parent_control/snap_identity.py",
        "usr/lib/oh-no-parent-control/broker/oh_no_parent_control/snap_policy.py",
        "usr/lib/oh-no-parent-control/snap_policy.bpf.o",
        "usr/libexec/oh-no-parent-control-snap-policy",
        "usr/libexec/oh-no-parent-control-migrate-state",
        "usr/lib/oh-no-parent-control/common/oh_no_parent_control_ui/rich_editor/quill.js",
        "usr/lib/oh-no-parent-control/common/oh_no_parent_control_ui/rich_editor/LICENSE",
        "usr/lib/oh-no-parent-control/kiosk/oh_no_parent_control_kiosk/fonts/Monocraft.ttf",
        "usr/lib/oh-no-parent-control/kiosk/oh_no_parent_control_kiosk/fonts/OFL.txt",
    ):
        assert path in paths
    font_dir = "usr/lib/oh-no-parent-control/kiosk/oh_no_parent_control_kiosk/fonts/fusion-pixel"
    for variant in ("zh_hans", "zh_hant", "ja", "ko"):
        assert f"{font_dir}/fusion-pixel-10px-proportional-{variant}.otf" in paths
    for license_name in ("OFL.txt", "OFL-Ark-Pixel.txt", "OFL-Boutique-Bitmap.txt", "OFL-Galmuri.txt"):
        assert f"{font_dir}/{license_name}" in paths


def test_selected_kiosk_runtime_replaces_private_framework_payload(production_payload):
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
        assert (production_payload / installed).read_bytes() == (ROOT / 'data' / source).read_bytes()
    assert not any('kiosk-runtime-unselected' in path.parts
                   for path in production_payload.rglob('*'))
    assert not (production_payload / 'usr/share/wayland-sessions/oh-no-parent-control.desktop').exists()
    desktop = (production_payload / 'usr/share/gdm/greeter/wayland-sessions/oh-no-parent-control.desktop').read_text()
    app = (production_payload / 'usr/lib/systemd/user/oh-no-parent-control-app.service').read_text()
    assert 'Exec=/usr/libexec/oh-no-parent-control-session-gate\n' in desktop
    assert (production_payload / 'usr/libexec/oh-no-parent-control-session-gate').stat().st_mode & 0o111
    assert not (production_payload / 'usr/libexec/oh-no-parent-control-kiosk-entry').exists()
    assert 'ExecStart=/usr/bin/oh-no-parent-control\n' in app
    assert (production_payload / 'usr/libexec/oh-no-parent-control-kiosk-lifecycle').read_bytes() == (
        ROOT / 'tools/oh-no-parent-control-kiosk-lifecycle').read_bytes()
    for name in ('distro_pam.py', 'lifecycle_migration.py'):
        assert (production_payload / 'usr/lib/oh-no-parent-control/lifecycle' / name).read_bytes() == (
            ROOT / 'packaging' / name).read_bytes()
    for name in ('session', 'app', 'notifications', 'notification-client', 'cleanup', 'audio',
                 'dbus', 'confinement', 'confinement-integration', 'support'):
        assert not (production_payload / f'usr/libexec/oh-no-parent-control-kiosk-{name}').exists()
    for path in (
        'usr/share/oh-no-parent-control/confinement',
        'usr/share/oh-no-parent-control/gdm-presession',
        'usr/lib/systemd/system/oh-no-parent-control-kiosk-confinement.service',
        'usr/lib/systemd/user/org.gnome.Kiosk@wayland.service.d',
        'usr/lib/systemd/user/wireplumber.service.d',
    ):
        assert not (production_payload / path).exists()


@pytest.mark.parametrize("command, arguments, expected", [
    ("oh-no-parent-control", [], []),
    ("oh-no-parent-control", ["--child-overlay"], ["--child-overlay"]),
    ("oh-no-parent-control-child", [], ["--child-overlay"]),
    ("oh-no-parent-control-child", ["--help"], ["--child-overlay", "--help"]),
    ("oh-no-parent-control-child", ["--error-report-stdin"],
     ["--child-overlay", "--error-report-stdin"]),
])
def test_packaged_request_launchers_select_mode_and_preserve_arguments(
        production_payload, monkeypatch, command, arguments, expected):
    launcher = production_payload / "usr/bin" / command
    assert launcher.stat().st_mode & 0o7777 == 0o755
    calls = []
    entrypoint = ModuleType("oh_no_parent_control_kiosk.main")

    def main():
        calls.append(sys.argv[1:])
        return 17

    entrypoint.main = main
    diagnostics = ModuleType("common.oh_no_parent_control_ui.diagnostic_events")
    diagnostics.configure_console = lambda: None

    def unexpected_failure(component, category):
        pytest.fail(f"Unexpected product failure: {component}/{category}")

    diagnostics.emit_failure = unexpected_failure
    diagnostics.run_cli = lambda callback, *, failure_component: callback()
    monkeypatch.setitem(sys.modules, entrypoint.__name__, entrypoint)
    monkeypatch.setitem(sys.modules, diagnostics.__name__, diagnostics)
    monkeypatch.setattr(sys, "argv", [str(launcher), *arguments])
    monkeypatch.setattr(sys, "path", sys.path.copy())
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(launcher), run_name="__main__")
    assert result.value.code == 17
    assert calls == [expected]


def test_packaged_extension_has_all_local_imports(production_payload):
    extension = production_payload / (
        "usr/share/gnome-shell/extensions/oh-no-parent-control@tech.puffyslippers.com"
    )
    for unused in ("request-options.json", "app.json", "company_icon_32.png", "app_logo.png"):
        assert not (extension / unused).exists()
    for source in extension.iterdir():
        if source.suffix not in {".js", ".mjs"}:
            continue
        for target in re.findall(r"from ['\"](\./[^'\"]+)['\"]", source.read_text()):
            assert (source.parent / target).is_file(), (source.name, target)


def test_ubuntu_ships_both_desktops_but_stages_sddm_until_pam_is_ready(production_payload):
    root = production_payload
    assert not (root / 'usr/libexec/oh-no-parent-control-sddm-session').exists()
    assert not (root / 'usr/lib/oh-no-parent-control/lifecycle/sddm-session').exists()
    assert not (root / 'etc/sddm.conf.d/90-oh-no-parent-control.conf').exists()
    assert not (root / 'etc/xdg/plasma-workspace/env').exists()
    assert not os.path.lexists(root / 'etc/xdg/kscreenlockerrc')
    manifest = json.loads((root / 'usr/share/oh-no-parent-control/package-activation.json').read_text())
    entries = {entry['path']: entry for entry in manifest['files']}
    for path, impact in {
        'usr/libexec/oh-no-parent-control-session-gate': 'none',
        'usr/lib/oh-no-parent-control/broker/oh_no_parent_control/sddm_gate.py': 'none',
        'usr/lib/oh-no-parent-control/lifecycle/plasma.py': 'none',
        'usr/lib/oh-no-parent-control/lifecycle/ubuntu_plasma.py': 'none',
        'usr/share/oh-no-parent-control/90-oh-no-parent-control.conf': 'reboot',
        'usr/share/oh-no-parent-control/plasma-env/00-oh-no-parent-control.sh': 'session-renewal',
        'usr/share/oh-no-parent-control/plasma-env/zz-oh-no-parent-control.sh': 'session-renewal',
        'usr/share/sddm/themes/.oh-no-parent-control/Login.qml': 'reboot',
        'usr/share/sddm/themes/.oh-no-parent-control/qmldir': 'reboot',
        'usr/share/pam-configs/oh-no-parent-control-sddm': 'reboot',
        'usr/share/pam-configs/oh-no-parent-control-sddm-fallback': 'reboot',
        'usr/share/pam-configs/oh-no-parent-control-sddm-greeter': 'reboot',
        'usr/share/oh-no-parent-control/pam/oh-no-parent-control-plasma-locker': 'reboot',
        'usr/lib/systemd/system/oh-no-parent-control-plasma-locker.socket': 'reboot',
        'usr/lib/systemd/system/oh-no-parent-control-plasma-locker@.service': 'none',
        'usr/libexec/oh-no-parent-control-plasma-locker-auth': 'none',
        'usr/libexec/oh-no-parent-control-plasma-locker-check': 'none',
        'usr/share/dbus-1/system.d/oh-no-parent-control-plasma.conf': 'process-restart',
        'usr/lib/tmpfiles.d/oh-no-parent-control-plasma.conf': 'process-restart',
        'usr/lib/systemd/system/oh-no-parent-control-broker.service.d/plasma.conf': 'process-restart',
        'usr/lib/systemd/system/oh-no-parent-control-plasma-expiry.service': 'process-restart',
        # Plasma reloads the user manager at each sign-in, which loads this setting.
        'usr/lib/systemd/user/plasma-workspace.target.d/oh-no-parent-control.conf': 'session-renewal',
        'usr/share/dbus-1/services/com.puffyslippers.OhNoParentControl.Plasma.service': 'session-renewal',
        'usr/share/gnome-shell/extensions/oh-no-parent-control@tech.puffyslippers.com/extension.js': 'session-renewal',
        'usr/share/plasma/plasmoids/com.puffyslippers.ohnoParentControl/contents/ui/main.qml': 'session-renewal',
        'usr/share/plasma/plasmoids/com.puffyslippers.ohnoParentControl/contents/ui/Reminder.qml': 'session-renewal',
        'usr/share/applications/com.puffyslippers.OhNoParentControl.ChildPreferences.desktop': 'none',
    }.items():
        assert entries[path]['activation'] == impact
        assert entries[path]['sha256'] == hashlib.sha256((root / path).read_bytes()).hexdigest()
    expiry = (root / 'usr/lib/systemd/system/oh-no-parent-control-plasma-expiry.service').read_text()
    assert {line for line in expiry.splitlines() if line.startswith('ConditionPathExists=') and '=!' not in line} == {
        f'ConditionPathExists=|/etc/xdg/plasma-workspace/env/zz-oh-no-parent-control-{manager}.sh'
        for manager in ('sddm', 'plasmalogin')
    }
    config = configparser.ConfigParser(interpolation=None)
    config.read(root / 'usr/share/oh-no-parent-control/90-oh-no-parent-control.conf')
    assert config['General']['DisplayServer'] == 'x11'
    assert not config.has_option('Wayland', 'SessionCommand')
    assert 'sddm-station' not in (root / 'usr/share/pam-configs/oh-no-parent-control-sddm').read_text()
    themes = root / 'usr/share/sddm/themes'
    for name in ('breeze', 'kubuntu', 'kubuntu-light'):
        theme = themes / '.oh-no-parent-control' / name
        assert (theme / 'Login.qml').read_bytes() == (ROOT / 'data/plasma/Login.qml').read_bytes()
        assert (theme / 'base/Login.qml').resolve() == themes / name / 'Login.qml'
        components = dict(line.split() for line in (theme / 'qmldir').read_text().splitlines())
        assert components['Login'] == 'Login.qml'
        for component in ('Background', 'SessionButton', 'KeyboardButton'):
            assert (theme / components[component]).resolve() == themes / name / (component + '.qml')
        for file in ('Main.qml', 'theme.conf', 'theme.conf.user', 'faces', 'metadata.desktop'):
            assert (theme / file).resolve() == themes / name / file
    for command in ('auth', 'check'):
        assert os.access(root / f'usr/libexec/oh-no-parent-control-plasma-locker-{command}', os.X_OK)


def test_plasma_startup_preserves_distribution_and_custom_paths_before_locker_policy(production_payload, tmp_path):
    scripts = list((production_payload / 'usr/share/oh-no-parent-control/plasma-env').glob('*.sh'))
    defaults = '/etc/xdg:/usr/share/kubuntu-default-settings/kf5-settings'
    kubuntu = tmp_path / 'env.sh'
    kubuntu.write_text(f'if [ -z "$XDG_CONFIG_DIRS" ]; then export XDG_CONFIG_DIRS="{defaults}"; fi\n')

    def startup(initial, *extra):
        # Plasma sources all scripts in one shell in filename order.
        return subprocess.check_output(
            ['/bin/sh', '-ec', 'for script do . "$script"; done; printenv XDG_CONFIG_DIRS', 'plasma',
             *sorted([*scripts, *extra], key=lambda path: path.name)],
            env={'DESKTOP_SESSION': 'plasma', 'XDG_CONFIG_DIRS': initial},
            pass_fds=scratch_descriptors(), text=True,
        ).strip()

    profile = '/etc/xdg/xdg-plasma:/etc/xdg'
    policy = ':/run/oh-no-parent-control-plasma'
    assert startup(profile, kubuntu) == defaults + policy
    assert startup(profile) == '/etc/xdg' + policy
    assert startup('', kubuntu) == defaults + policy
    custom = '/opt/site:' + profile
    assert startup(custom, kubuntu) == custom + policy
    inherited = '/opt/site' + policy + '/.:' + profile + policy
    assert startup(inherited, kubuntu) == custom + policy


def test_wellbeing_recovery_payload_activates_across_lingering_user_managers(production_payload):
    manifest = json.loads((production_payload / (
        'usr/share/oh-no-parent-control/package-activation.json')).read_text())
    entries = {entry['path']: entry for entry in manifest['files']}
    extension = 'usr/share/gnome-shell/extensions/oh-no-parent-control@tech.puffyslippers.com'
    for path in (
        'usr/lib/systemd/user/oh-no-parent-control-wellbeing.service',
        'usr/lib/systemd/user/default.target.wants/oh-no-parent-control-wellbeing.service',
        'usr/share/dbus-1/services/com.puffyslippers.OhNoParentControl.Wellbeing.service',
        f'{extension}/wellbeingService.js', f'{extension}/wellbeingLogic.mjs',
        f'{extension}/schemas/com.puffyslippers.oh-no-parent-control.child.gschema.xml',
        f'{extension}/schemas/gschemas.compiled',
    ):
        assert entries[path]['activation'] == 'reboot'
        assert entries[path]['sha256'] == hashlib.sha256((production_payload / path).read_bytes()).hexdigest()
    link = production_payload / 'usr/lib/systemd/user/default.target.wants/oh-no-parent-control-wellbeing.service'
    assert link.is_symlink()
    assert link.readlink() == Path('../oh-no-parent-control-wellbeing.service')
    assert link.resolve().is_relative_to(production_payload)
    assert entries[f'{extension}/wellbeingSuppression.js']['activation'] == 'session-renewal'


def test_packaged_localization_is_loadable_and_covered_by_activation(production_payload):
    relative = "usr/lib/oh-no-parent-control/common/oh_no_parent_control_ui"
    catalogue = f"{relative}/locale/en/LC_MESSAGES/oh-no-parent-control.mo"
    with (production_payload / catalogue).open("rb") as source:
        translations = gettext.GNUTranslations(source)
    assert translations.info()["language"] == "en"
    assert translations.gettext("Untranslated") == "Untranslated"
    manifest = json.loads((production_payload / (
        "usr/share/oh-no-parent-control/package-activation.json")).read_text())
    entries = {entry["path"]: entry for entry in manifest["files"]}
    # This foundation has no live consumers yet; adding it needs no restart.
    assert entries[catalogue]["activation"] == "none"
    assert entries[f"{relative}/localization.py"]["activation"] == "none"


def test_gtk_and_shell_package_catalogues_match_all_supported_languages(production_payload):
    from tools.export_messages import export
    from common.oh_no_parent_control_ui.languages import SUPPORTED_LANGUAGES
    gtk = production_payload / 'usr/lib/oh-no-parent-control/common/oh_no_parent_control_ui/locale'
    shell = production_payload / 'usr/share/gnome-shell/extensions/oh-no-parent-control@tech.puffyslippers.com'
    assert json.loads((shell / 'messages.json').read_text()) == export(
        ROOT / 'common/oh_no_parent_control_ui/messages.py')
    for language, _name in SUPPORTED_LANGUAGES:
        relative = Path(language.replace('-', '_')) / 'LC_MESSAGES/oh-no-parent-control.mo'
        assert (gtk / relative).read_bytes() == (shell / 'locale' / relative).read_bytes()
        assert (gtk / relative).stat().st_mode & 0o777 == 0o644
        with (gtk / relative).open('rb') as source:
            translations = gettext.GNUTranslations(source)
        assert translations.info()['language'] == language.replace('-', '_')


def test_native_probe_payload_and_activation_are_complete(production_payload):
    manifest = json.loads((production_payload / (
        "usr/share/oh-no-parent-control/package-activation.json")).read_text())
    entries = {entry["path"]: entry for entry in manifest["files"]}
    for name in ("execution_probe", "probe_channel", "probe_generation"):
        path = f"usr/lib/oh-no-parent-control/broker/oh_no_parent_control/{name}.py"
        assert (production_payload / path).is_file()
        assert entries[path]["activation"] == "process-restart"
    for kind in ("gate", "witness"):
        path = f"usr/libexec/oh-no-parent-control-execution-probe-{kind}"
        binary = production_payload / path
        assert binary.read_bytes().startswith(b"\x7fELF")
        assert binary.stat().st_mode & 0o7777 == 0o755
        assert entries[path] == {
            "path": path, "activation": "process-restart",
            "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        }
        # The actual production build must refuse an invocation without its
        # private protocol. No runtime path is relocated or accessed here.
        result = subprocess.run([str(binary)], capture_output=True, text=True,
                                timeout=5, env={}, pass_fds=scratch_descriptors())
        assert result.returncode == 70
        assert result.stdout == ""
        assert result.stderr == f"execution-probe: {kind}-refused\n"


def test_packaged_broker_preserves_private_probe_runtime(production_payload):
    path = "usr/lib/systemd/system/oh-no-parent-control-broker.service"
    unit = configparser.ConfigParser(strict=False, interpolation=None)
    unit.read(production_payload / path)
    service = unit["Service"]
    assert service["User"] == "root"
    assert service["RuntimeDirectory"] == "oh-no-parent-control/probes"
    assert service["RuntimeDirectoryMode"] == "0700"
    assert service["RuntimeDirectoryPreserve"] == "yes"
    assert service["ProtectSystem"] == "strict"
    assert set(service["RestrictAddressFamilies"].split()) == {"AF_UNIX", "AF_NETLINK"}
    # systemd provisions /run at service start; it is not a package directory
    # that dpkg could delete while a separately owned transient probe remains.
    assert not (production_payload / "run").exists()


def test_ubuntu_retains_fapolicyd_execstartpost_readiness(production_payload):
    system = production_payload / 'usr/lib/systemd/system'
    for relative in (
        'fapolicyd.service.d/oh-no-parent-control-readiness.conf',
        'fapolicyd.service.d/oh-no-parent-control-recovery.conf',
        'display-manager.service.d/oh-no-parent-control.conf',
        'systemd-user-sessions.service.d/oh-no-parent-control.conf',
    ):
        assert (system / relative).read_bytes() == (ROOT / 'data/systemd' / relative).read_bytes()
    assert not (system / 'oh-no-parent-control-execution-policy-ready.service').exists()
    assert not (production_payload / 'usr/share/oh-no-parent-control/00-oh-no-parent-control-canary.rules').exists()
    daemon = (system / 'fapolicyd.service.d/oh-no-parent-control-readiness.conf').read_text()
    # systemd executes repeated ExecStartPost entries in order; ConfigParser
    # rejects them in strict mode and otherwise keeps only the last command.
    checks = [line.partition('=')[2] for line in daemon.splitlines()
              if line.startswith('ExecStartPost=')]
    assert checks == [
        '/usr/libexec/oh-no-parent-control-execution-policy-ready',
        '/usr/libexec/oh-no-parent-control-package-activation wait-child-trust',
    ]
    display = configparser.ConfigParser(interpolation=None)
    display.read(system / 'display-manager.service.d/oh-no-parent-control.conf')
    assert display['Unit']['Requires'] == 'fapolicyd.service'
    assert set(display['Unit']['After'].split()) == {'fapolicyd.service'}
    manifest = json.loads((production_payload / 'usr/share/oh-no-parent-control/package-activation.json').read_text())
    entries = {entry['path']: entry for entry in manifest['files']}
    recovery = 'usr/lib/systemd/system/fapolicyd.service.d/oh-no-parent-control-recovery.conf'
    assert entries[recovery]['activation'] == 'reboot'
    assert entries[recovery]['sha256'] == hashlib.sha256((production_payload / recovery).read_bytes()).hexdigest()
    assert (production_payload / recovery).stat().st_mode & 0o7777 == 0o644
    assert not any(entry['path'].endswith('/oh-no-parent-control-execution-policy-ready.service')
                   for entry in manifest['files'])


def test_packaged_probe_dropin_bounds_queued_jobs(production_payload):
    path = ("usr/lib/systemd/system/onpc-execution-probe-.service.d/"
            "oh-no-parent-control-timeout.conf")
    dropin = production_payload / path
    config = configparser.ConfigParser(interpolation=None)
    config.read(dropin)
    assert config.sections() == ["Unit"]
    assert dict(config["Unit"]) == {"jobtimeoutsec": "4s"}
    assert dropin.stat().st_mode & 0o7777 == 0o644
    manifest = json.loads((production_payload / (
        "usr/share/oh-no-parent-control/package-activation.json")).read_text())
    assert next(entry for entry in manifest["files"] if entry["path"] == path) == {
        "path": path, "activation": "reboot",
        "sha256": hashlib.sha256(dropin.read_bytes()).hexdigest(),
    }


def test_final_package_hook_refreshes_stripped_binary_digests(production_payload, tmp_path):
    path = "usr/libexec/oh-no-parent-control-execution-probe-gate"
    binary = tmp_path / path
    binary.parent.mkdir(parents=True)
    shutil.copyfile(production_payload / path, binary)
    before = hashlib.sha256(binary.read_bytes()).hexdigest()
    subprocess.run(["strip", str(binary)], check=True, capture_output=True,
                   pass_fds=scratch_descriptors())
    after = hashlib.sha256(binary.read_bytes()).hexdigest()
    assert after != before
    result = subprocess.run(
        ["make", "--no-print-directory", "-f", "debian/rules",
         "execute_before_dh_md5sums", f"PACKAGE_STAGING_ROOT={tmp_path}"],
        cwd=ROOT, capture_output=True, text=True, timeout=10,
        pass_fds=scratch_descriptors(),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    manifest = json.loads((tmp_path / (
        "usr/share/oh-no-parent-control/package-activation.json")).read_text())
    assert manifest["files"] == [{
        "path": path, "sha256": after, "activation": "process-restart",
    }]
    sequence = subprocess.run(["dh", "binary", "--no-act"], cwd=ROOT,
                              capture_output=True, text=True, timeout=10,
                              pass_fds=scratch_descriptors())
    assert sequence.returncode == 0, sequence.stdout + sequence.stderr
    commands = [line.strip() for line in sequence.stdout.splitlines()]
    # The package strips through its override to keep native build IDs stable.
    assert commands.index("debian/rules override_dh_strip") < commands.index(
        "debian/rules execute_before_dh_md5sums") < commands.index("dh_md5sums")


def test_production_modules_import_without_preview_files(production_payload, tmp_path):
    # -I and the temporary cwd prevent the checkout or PYTHONPATH from hiding
    # missing installed dependencies. -B keeps the staged payload unchanged.
    script = """
import importlib
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import pkgutil
import subprocess
import sys

root = Path(sys.argv[1]) / 'usr/lib/oh-no-parent-control'
scratch_fds = tuple(map(int, sys.argv[2:]))
sys.path[:0] = [str(root), *(str(root / name) for name in ('broker', 'parent', 'kiosk'))]
# The service has its own process and imports chrome through the kiosk namespace.
# Mixing that with the request launcher's shorter package name registers GTK
# types twice. Exercise the service's real file imports in a separate interpreter.
notification_script = '''
from pathlib import Path
import runpy
import sys

root = Path(sys.argv[1])
notification_entry = runpy.run_path(str(
    root / 'kiosk/oh_no_parent_control_kiosk/notifications.py'),
    run_name='onpc_notifications_entry')
assert notification_entry['__package__'] == ''
assert 'NotificationApplication' in notification_entry
assert Path(notification_entry['__file__']).is_relative_to(root)
assert not any('preview' in name or 'test_identities' in name for name in sys.modules)
'''
notification_checked = False
for name in ('common.oh_no_parent_control_ui', 'oh_no_parent_control',
             'oh_no_parent_control_parent', 'oh_no_parent_control_kiosk'):
    package = importlib.import_module(name)
    for info in pkgutil.walk_packages(package.__path__, name + '.'):
        if info.name == 'oh_no_parent_control_kiosk.notifications':
            result = subprocess.run(
                [sys.executable, '-I', '-B', '-c', notification_script, str(root)],
                capture_output=True, text=True,
                pass_fds=scratch_fds,
            )
            assert result.returncode == 0, result.stdout + result.stderr
            notification_checked = True
        else:
            module = importlib.import_module(info.name)
            assert Path(module.__file__).is_relative_to(root), info.name
assert notification_checked
assert not any('preview' in name or 'test_identities' in name for name in sys.modules)
from common.oh_no_parent_control_ui.localization import LOCALE_DIR, load_translations
assert LOCALE_DIR.is_relative_to(root)
assert load_translations('en').info()['language'] == 'en'
assert load_translations('fr').gettext('Untranslated') == 'Untranslated'
for name in ('oh_no_parent_control_parent.main', 'oh_no_parent_control_kiosk.main'):
    module = importlib.import_module(name)
    help_output = StringIO()
    with redirect_stdout(help_output):
        try:
            module.main(['--help'])
        except SystemExit as error:
            assert error.code == 0
    assert '--preview' not in help_output.getvalue()
    try:
        module.main(['--preview'])
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError('Packaged app accepted a development-only preview')
print('All production modules imported without development files')
"""
    environment = dict(os.environ)
    environment.pop("DISPLAY", None)
    environment.pop("WAYLAND_DISPLAY", None)
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(production_payload),
         *map(str, scratch_descriptors())],
        cwd=tmp_path, env=environment, capture_output=True, text=True,
        pass_fds=scratch_descriptors(),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "All production modules imported" in result.stdout
