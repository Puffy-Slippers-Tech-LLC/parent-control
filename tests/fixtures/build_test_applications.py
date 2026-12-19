#!/usr/bin/env python3
"""Build deterministic native, Flatpak, Snap and game fixture payloads.

The output is an *image payload*, never an installation.  Its layout is copied
only into a marked disposable VM by later installed-system tests.  The local
smoke uses a private Flatpak user installation rooted below its supplied
temporary directory, never the developer's real user or system installation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
from typing import Mapping


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tests.fixtures.native_assets import (ASSETS as NATIVE_ASSETS, LAUNCHERS, TRUSTED_NATIVE, GUI_DIRECTORIES,
    LEGACY_S, NEXT_VERSION, VERSION_NONMATCH, desktop_id, desktop_entry, executable_path, version_pattern)
from tests.fixtures import snap_assets, flatpak_assets
SOURCE = Path(__file__).with_name("onpc_test_application.c")
GUI_SOURCE = Path(__file__).with_name("gui_application.py")
GTK_AUTOMATION_SOURCE = ROOT / "common/oh_no_parent_control_ui/gtk_automation.py"
APP_ID = "com.puffyslippers.ONPCTestApplication"
PLATFORM_ID = "com.puffyslippers.ONPCTestPlatform"
SDK_ID = "com.puffyslippers.ONPCTestSdk"
BRANCH = "stable"
INSTALL_PREFIX = Path("opt/onpc-test-fixtures")
READY_MARKER = "ONPC_TEST_APPLICATION_READY"
NATIVE_NAMES = (
    "Exact Fixture.AppImage",
    "Whitespace/Path With Spaces.AppImage",
    "Lunar Client-3.7.17.AppImage",
    NEXT_VERSION,
    "PrismLauncher.AppImage",
)
VOLATILE_FILES = frozenset({
    "flatpak-repository/summary",
    "flatpak-repository/summary.idx",
    *flatpak_assets.declarations().values(),
})


class FixtureError(RuntimeError):
    """A fixture command cannot safely continue."""


def _log(stage: str, outcome: str) -> None:
    print(f"test-fixtures: stage={stage} outcome={outcome}", file=sys.stderr)


def _run(command: list[str], *, environment: Mapping[str, str] | None = None) -> None:
    from tools.test_storage import scratch_descriptors
    try:
        subprocess.run(command, check=True, env=environment, pass_fds=scratch_descriptors())
    except (OSError, subprocess.CalledProcessError) as error:
        raise FixtureError(f"fixture command failed during {command[0]!r}") from error


def _require_empty_output(output: Path) -> Path:
    resolved = output.resolve(strict=False)
    temporary_root = Path(tempfile.gettempdir()).resolve()
    from tools.test_storage import storage_root
    managed = resolved.is_relative_to(storage_root(ROOT) / 'output/test-runs')
    if not managed and (resolved == ROOT or ROOT in resolved.parents or temporary_root not in resolved.parents):
        raise FixtureError("fixture output must be below the system temporary directory")
    if resolved.exists():
        if not resolved.is_dir() or any(resolved.iterdir()):
            raise FixtureError("fixture output directory must be empty")
    else:
        resolved.mkdir(parents=True, mode=0o700)
    return resolved


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _set_reproducible_times(root: Path) -> None:
    for item in sorted(root.rglob("*"), reverse=True):
        if not item.is_symlink():
            os.utime(item, (0, 0), follow_symlinks=False)
    os.utime(root, (0, 0), follow_symlinks=False)


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _copy_gui_runtime(destination: Path, *, source_root: Path | None = None) -> None:
    """Copy the complete standalone GTK fixture runtime into one payload."""
    gui = GUI_SOURCE if source_root is None else source_root / 'tests/fixtures/gui_application.py'
    automation = (GTK_AUTOMATION_SOURCE if source_root is None else
                  source_root / 'common/oh_no_parent_control_ui/gtk_automation.py')
    shutil.copyfile(gui, destination / "onpc-test-gui.py")
    shutil.copyfile(automation, destination / "gtk_automation.py")
    root = ROOT if source_root is None else source_root
    shutil.copyfile(root / 'tests/fixtures/work_document.py', destination / 'work_document.py')
    shutil.copyfile(root / 'tests/e2e/guest_files.py', destination / 'guest_files.py')
    for filename in ("onpc-test-gui.py", "gtk_automation.py", "work_document.py", "guest_files.py"):
        (destination / filename).chmod(0o644)


def _write_manifest(output: Path) -> None:
    files = {}
    manifest_path = output / "SHA256SUMS.json"
    for item in sorted(output.rglob("*")):
        relative = item.relative_to(output).as_posix()
        # Flatpak's public export API writes a wall-clock timestamp into these
        # delivery indexes. They do not alter the application/runtime commits.
        # The bundle is made from that index, so it has the same container-only
        # variation. Verify its presence, while hashing the stable payload.
        volatile = relative in VOLATILE_FILES
        if item.is_file() and item != manifest_path and not volatile:
            files[item.relative_to(output).as_posix()] = _digest(item)
    _write_text(
        manifest_path,
        json.dumps({"algorithm": "sha256", "files": files}, indent=2, sort_keys=True) + "\n",
    )


def verify(output: Path) -> None:
    output = Path(output).resolve(strict=True)
    manifest_path = output / "SHA256SUMS.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise FixtureError("fixture digest manifest is invalid") from error
    if manifest.get("algorithm") != "sha256" or not isinstance(files, dict):
        raise FixtureError("fixture digest manifest has an unsupported format")
    actual_files = {
        item.relative_to(output).as_posix()
        for item in output.rglob("*")
        if item.is_file() and item != manifest_path
    }
    if actual_files != set(files) | VOLATILE_FILES:
        raise FixtureError("fixture digest manifest does not describe the complete payload")
    for relative in VOLATILE_FILES:
        candidate = (output / relative).resolve(strict=False)
        if output not in candidate.parents or not candidate.is_file():
            raise FixtureError("fixture volatile container escapes its output directory")
    for relative, expected in files.items():
        if (not isinstance(relative, str) or not isinstance(expected, str)
                or re.fullmatch(r'[0-9a-f]{64}', expected) is None):
            raise FixtureError("fixture digest manifest has invalid entries")
        candidate = (output / relative).resolve(strict=False)
        if output not in candidate.parents or not candidate.is_file():
            raise FixtureError("fixture digest manifest escapes its output directory")
        if _digest(candidate) != expected:
            raise FixtureError("fixture digest verification failed")
    _log("verify-digests", "passed")


def _compile_native(output: Path, *, kind="native", headless=False, identity="default",
                    source_root: Path | None = None, linker_flags=("-static",), run=None) -> Path:
    compiler = os.environ.get("CC", "cc")
    native = output / ("mechanical" if headless else kind) / (
        "onpc-test-application" if identity == 'default' else 'identity-' + identity)
    native.parent.mkdir(parents=True, exist_ok=True)
    source = SOURCE if source_root is None else source_root / 'tests/fixtures/onpc_test_application.c'
    execute = _run if run is None else run
    execute([compiler, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", *linker_flags,
          f'-DFIXTURE_KIND="{kind}"', f'-DFIXTURE_GUI_DEFAULT={0 if headless else 1}',
          f'-DFIXTURE_IDENTITY="{identity}"',
          "-o", str(native), str(source)])
    native.chmod(0o755)
    if not headless:
        _copy_gui_runtime(native.parent, source_root=source_root)
    return native


def _desktop_entry(name: str, executable: Path) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={name}\n"
        "Icon=applications-system\n"
        f'Exec="/{executable.as_posix()}"\n'
        "Terminal=false\n"
    )


def _build_native_layout(output: Path, native: Path) -> None:
    image = output / "image-root"
    applications = image / INSTALL_PREFIX / "Applications"
    applications.mkdir(parents=True, exist_ok=True)
    for directory in GUI_DIRECTORIES:
        adjacent = applications / directory
        adjacent.mkdir(exist_ok=True)
        adjacent.chmod(0o755)
        _copy_gui_runtime(adjacent)
    identities = {asset[1]: asset[0] for asset in NATIVE_ASSETS}
    identities[LEGACY_S] = 'S'
    identities[NATIVE_NAMES[3]] = 'S-update'
    identities[VERSION_NONMATCH] = 'N'
    for name in dict.fromkeys((*NATIVE_NAMES, *(asset[1] for asset in NATIVE_ASSETS), VERSION_NONMATCH)):
        target = applications / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_compile_native(output, identity=identities[name]), target)
        target.chmod(0o755)
    for asset in LAUNCHERS:
        _write_text(output / 'native-launchers' / desktop_id(asset[0]), desktop_entry(asset))
    exact = INSTALL_PREFIX / "Applications" / NATIVE_NAMES[0]
    versioned = Path(executable_path('S').lstrip('/'))
    _write_text(
        image / "usr/share/applications/com.puffyslippers.ONPCTest.System.desktop",
        _desktop_entry("ONPC System Test Application", exact),
    )
    _write_text(
        image / "home/onpc-child/.local/share/applications/com.puffyslippers.ONPCTest.Child.desktop",
        _desktop_entry("ONPC Child Test Application", versioned),
    )
    _write_text(
        output / "fixture-targets.json",
        json.dumps(
            {
                "native": {
                    "exact": f"/{exact.as_posix()}",
                    "spaces": f"/{(INSTALL_PREFIX / 'Applications' / NATIVE_NAMES[1]).as_posix()}",
                    "version_pattern": version_pattern(),
                    "nonmatching": f"/{(INSTALL_PREFIX / 'Applications' / NATIVE_NAMES[-1]).as_posix()}",
                },
                "flatpak": {"app_id": APP_ID, "branch": BRANCH,
                            "roles": {role: name for role, name, _ in flatpak_assets.ASSETS}},
                "snap": {"name": "onpc-test-application", "package": "onpc-test-application.snap"},
                "gui": {"kinds": ["native", "flatpak", "snap", "game"],
                        "instances": ["primary", "secondary", "hard", "soft"], "installed_qualified": False},
            },
            indent=2,
            sort_keys=True,
        ) + "\n",
    )


def _flatpak_environment(output: Path) -> dict[str, str]:
    isolated_home = output / "flatpak-home"
    isolated_home.mkdir(mode=0o700, exist_ok=True)
    environment = {
        "HOME": str(isolated_home),
        "LANG": "C.UTF-8",
        "PATH": os.defpath,
        "SOURCE_DATE_EPOCH": "0",
        "XDG_CACHE_HOME": str(isolated_home / ".cache"),
        "XDG_CONFIG_HOME": str(isolated_home / ".config"),
        "XDG_DATA_HOME": str(isolated_home / ".local/share"),
        "XDG_RUNTIME_DIR": str(isolated_home / ".runtime"),
    }
    for name in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR"):
        Path(environment[name]).mkdir(mode=0o700, parents=True, exist_ok=True)
    return environment


def _build_flatpak(output: Path, native: Path) -> None:
    if shutil.which("flatpak") is None:
        raise FixtureError("flatpak is required to build the deterministic test fixture")
    repository = output / "flatpak-repository"
    runtime = output / "flatpak-runtime-build"
    app = output / "flatpak-app-build"
    environment = _flatpak_environment(output)
    architecture = os.uname().machine
    # Do not use ``flatpak build-init`` here: it insists that an SDK is already
    # installed, which would make a clean offline fixture build depend on the
    # developer's Flatpak state.  build-export's public artifact contract is a
    # finalized metadata file plus files/export trees, so make the minimal
    # platform and app artifacts directly from that documented format.
    # build-export requires the standard ``files`` marker for every initialized
    # build tree; runtime payloads themselves are exported from ``usr``.
    (runtime / "files").mkdir(parents=True)
    from tests.fixtures.gui_runtime import build_runtime
    triplet, loader = build_runtime(runtime / "usr")
    _build_snap(output, runtime / "usr", triplet, loader)
    if architecture != flatpak_assets.ARCH:
        raise FixtureError('Flatpak fixture architecture is not declared')
    _write_text(runtime / 'metadata', flatpak_assets.metadata(PLATFORM_ID))
    _set_reproducible_times(runtime)
    _run(["flatpak", "build-export", "--runtime", f"--arch={architecture}", "--timestamp=0", str(repository), str(runtime), BRANCH], environment=environment)
    for role, name, title in flatpak_assets.ASSETS:
        if app.exists():
            shutil.rmtree(app)
        app_binary = app / 'files/bin/onpc-test-application'
        app_binary.parent.mkdir(parents=True)
        binary = native if role == 'A' else _compile_native(output, kind='flatpak', identity=role)
        shutil.copyfile(binary, app_binary)
        app_binary.chmod(0o755)
        _copy_gui_runtime(app_binary.parent)
        _write_text(app / 'metadata', flatpak_assets.metadata(name))
        _write_text(app / f'export/share/applications/{name}.desktop',
                    flatpak_assets.desktop_entry(name, title))
        _set_reproducible_times(app)
        # This option affects build-time icon validation only. Installed apps
        # retain Flatpak's ordinary confinement and no filesystem permissions.
        _run(['flatpak', 'build-export', '--disable-sandbox', f'--arch={architecture}',
              '--timestamp=0', str(repository), str(app), BRANCH], environment=environment)
    manifest = {}
    for ref, bundle in flatpak_assets.declarations().items():
        kind, name, arch, branch = ref.split('/')
        command = ['flatpak', 'build-bundle', f'--arch={arch}']
        if kind == 'runtime':
            command.append('--runtime')
        _run([*command, str(repository), str(output / bundle), name, branch], environment=environment)
        commit = (repository / 'refs/heads' / ref).read_text().strip()
        if re.fullmatch('[0-9a-f]{64}', commit) is None:
            raise FixtureError('invalid Flatpak commit')
        manifest[ref] = {'bundle': bundle, 'commit': commit,
                         'metadata': hashlib.sha256(flatpak_assets.metadata(name).encode()).hexdigest()}
    _write_text(output / flatpak_assets.MANIFEST, json.dumps(manifest, sort_keys=True) + '\n')


def _build_snap(output: Path, runtime: Path, triplet: str, loader: Path) -> None:
    if shutil.which('mksquashfs') is None:
        raise FixtureError('squashfs-tools is required to package the GUI fixture')
    stage = output / 'snap-build'
    shutil.copytree(runtime, stage / 'usr')
    _copy_gui_runtime(stage)
    architecture = {'x86_64': 'amd64', 'aarch64': 'arm64'}.get(os.uname().machine)
    if architecture is None:
        raise FixtureError('Snap GUI fixture architecture is unsupported')
    _write_text(stage / 'meta/snap.yaml',
        'name: onpc-test-application\nversion: "1"\nsummary: Deterministic ONPC GUI fixture\n'
        'description: Offline public accessibility application and game fixture.\n'
        f'architectures: [{architecture}]\nbase: core26\ngrade: devel\nconfinement: strict\n'
        'apps:\n  onpc-test-application:\n    command: bin/gui\n'
        '    plugs: [desktop, desktop-legacy, wayland, x11]\n')
    _write_text(stage / 'bin/gui',
        '#!/bin/sh\nset -eu\n'
        'export PYTHONHOME="$SNAP/usr"\n'
        'export PYTHONPATH="$SNAP/usr/lib/python3/dist-packages"\n'
        f'export LD_LIBRARY_PATH="$SNAP/usr/lib/{triplet}:$SNAP/usr/lib"\n'
        f'export GI_TYPELIB_PATH="$SNAP/usr/lib/{triplet}/girepository-1.0"\n'
        'export FONTCONFIG_PATH="$SNAP/usr/etc/fonts"\n'
        'export XKB_CONFIG_ROOT="$SNAP/usr/share/X11/xkb"\n'
        'export NO_AT_BRIDGE=0 GTK_A11Y=atspi GSK_RENDERER=cairo\n'
        f'exec "$SNAP/usr/{loader.as_posix()}" --library-path "$LD_LIBRARY_PATH" '
        '"$SNAP/usr/bin/python3" -B "$SNAP/onpc-test-gui.py" --kind snap "$@"\n')
    (stage / 'bin/gui').chmod(0o755)
    _write_text(stage / 'meta/gui/onpc-test-application.desktop',
        '[Desktop Entry]\nType=Application\nName=ONPC Snap Test Application\n'
        'Exec=onpc-test-application\nTerminal=false\nSingleMainWindow=false\n')
    _run(['snap', 'pack', '--check-skeleton', str(stage)])
    _set_reproducible_times(stage)
    # The package builder supplies SOURCE_DATE_EPOCH, but squashfs-tools rejects
    # it together with explicit timestamp options. Those fixed zero timestamps
    # own fixture reproducibility independently of the product's source date.
    squashfs_environment = {key: value for key, value in os.environ.items()
                            if key != 'SOURCE_DATE_EPOCH'}
    _run(['mksquashfs', str(stage), str(output / 'onpc-test-application.snap'),
          '-noappend', '-all-root', '-no-xattrs', '-no-progress', '-processors', '1',
          '-mkfs-time', '0', '-all-time', '0'], environment=squashfs_environment)
    # Reuse the exact runtime without a second packaging implementation. Each
    # role has its own real Snap package/app/desktop identity and payload digest.
    for role, name, title in snap_assets.ASSETS:
        _write_text(stage / 'meta/snap.yaml', snap_assets.metadata(name, architecture))
        (stage / 'meta/gui/onpc-test-application.desktop').unlink(missing_ok=True)
        for previous in stage.glob('meta/gui/onpc-fixture-*.desktop'):
            previous.unlink()
        _write_text(stage / f'meta/gui/{name}.desktop',
            f'[Desktop Entry]\nType=Application\nName={title}\n'
            f'Exec={name}\nTerminal=false\nSingleMainWindow=false\n')
        _write_text(stage / 'fixture-role', role + '\n')
        _run(['snap', 'pack', '--check-skeleton', str(stage)])
        _set_reproducible_times(stage)
        _run(['mksquashfs', str(stage), str(output / (name + '.snap')),
              '-noappend', '-all-root', '-no-xattrs', '-no-progress', '-processors', '1',
              '-mkfs-time', '0', '-all-time', '0'], environment=squashfs_environment)


def _build_catalogue_packages(output: Path) -> None:
    """Native package pairs for a real catalogue change during an open draft."""
    packages = output / 'catalogue-packages'
    packages.mkdir()
    tree = output / 'catalogue-package-build'
    for label, version in (('old', '1.0'), ('new', '2.0')):
        root = tree / label
        runtime = root / INSTALL_PREFIX / 'Applications/Catalogue'
        runtime.mkdir(parents=True)
        binary = _compile_native(output, identity='catalogue-' + label)
        shutil.copyfile(binary, runtime / ('Catalogue-' + label + '.AppImage'))
        (runtime / ('Catalogue-' + label + '.AppImage')).chmod(0o755)
        _copy_gui_runtime(runtime)
        _write_text(root / 'usr/share/applications/com.puffyslippers.ONPCTest.Update.desktop',
            _desktop_entry('ONPC Catalogue Fixture ' + version,
                INSTALL_PREFIX / ('Applications/Catalogue/Catalogue-' + label + '.AppImage')))
        top = tree / ('rpm-' + label)
        top.mkdir()
        spec = top / 'catalogue.spec'
        _write_text(spec,
            'Name: onpc-catalogue-fixture\nVersion: ' + version + '\nRelease: 1\n'
            'Summary: Disposable catalogue update fixture\nLicense: MIT\n'
            'BuildArch: x86_64\nAutoReqProv: no\n'
            '%global __os_install_post %{nil}\n%global _build_id_links none\n'
            '%description\nDisposable catalogue update fixture.\n'
            '%install\nmkdir -p "%{buildroot}"\n'
            'cp -a "%{_sourcedir}/." "%{buildroot}/"\n'
            '%files\n/opt/onpc-test-fixtures/Applications/Catalogue\n'
            '/usr/share/applications/com.puffyslippers.ONPCTest.Update.desktop\n')
        _set_reproducible_times(root)
        _run(['rpmbuild', '-bb', '--define', '_topdir ' + str(top),
              '--define', '_sourcedir ' + str(root),
              '--define', '_buildhost onpc-fixtures',
              '--define', 'use_source_date_epoch_as_buildtime 1',
              '--define', 'clamp_mtime_to_source_date_epoch 1', str(spec)],
             environment=dict(os.environ, SOURCE_DATE_EPOCH='0'))
        shutil.copyfile(top / ('RPMS/x86_64/onpc-catalogue-fixture-' + version + '-1.x86_64.rpm'),
                        packages / (label + '.rpm'))
        _write_text(root / 'DEBIAN/control',
            'Package: onpc-catalogue-fixture\nVersion: ' + version + '\nArchitecture: amd64\n'
            'Maintainer: ONPC Tests <dev@tech.puffyslippers.com>\n'
            'Description: Disposable catalogue update fixture\n')
        _set_reproducible_times(root)
        _run(['dpkg-deb', '--build', '--root-owner-group', str(root),
              str(packages / (label + '.deb'))],
             environment=dict(os.environ, SOURCE_DATE_EPOCH='0'))
    shutil.rmtree(tree)


def build(output: Path) -> None:
    required = ('cc', 'flatpak', 'snap', 'mksquashfs', 'ldd', 'dpkg-deb', 'rpmbuild')
    missing = [name for name in required if shutil.which(name) is None]
    if missing:
        raise FixtureError('missing GUI fixture prerequisites: ' + ', '.join(missing)
                           + '; run ./setup.sh')
    output = _require_empty_output(output)
    _log("build", "started")
    native = _compile_native(output)
    _compile_native(output, headless=True)
    for identity in TRUSTED_NATIVE:
        _compile_native(output, headless=True, identity=identity)
    _compile_native(output, identity='trusted-activity')
    _build_native_layout(output, native)
    _build_catalogue_packages(output)
    game = _compile_native(output, kind='game')
    target = output / 'image-root' / INSTALL_PREFIX / 'Applications/onpc-test-game'
    shutil.copyfile(game, target)
    target.chmod(0o755)
    _write_text(output / 'image-root/usr/share/applications/com.puffyslippers.ONPCTest.Game.desktop',
                _desktop_entry('ONPC Test Game', INSTALL_PREFIX / 'Applications/onpc-test-game'))
    try:
        _build_flatpak(output, _compile_native(output, kind='flatpak'))
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise FixtureError(f'GUI fixture runtime build failed: {error}; '
                           'missing prerequisites are provided by ./setup.sh') from error
    # Build-only trees are not runtime inputs. The exported repository and Snap
    # contain the attested runtime; never duplicate unpacked copies per attempt.
    for name in ('flatpak-runtime-build', 'flatpak-app-build', 'snap-build', 'flatpak-home'):
        shutil.rmtree(output / name)
    _set_reproducible_times(output)
    _write_manifest(output)
    verify(output)
    _log("build", "passed")


def unpack_snap(output: Path, destination: Path) -> Path:
    """Exercise packaged bytes in caller-owned scratch without installing Snap."""
    if destination.exists():
        raise FixtureError('Snap extraction destination must be new')
    _run(['unsquashfs', '-no-progress', '-d', str(destination),
          str(output / 'onpc-test-application.snap')])
    return destination


def _preexec_for_uid(uid: int):
    if uid == os.geteuid():
        return None
    if os.geteuid() != 0:
        raise FixtureError("launching a different UID requires an explicitly privileged disposable environment")
    account = pwd.getpwuid(uid)

    def apply_uid() -> None:
        os.setgroups(())
        os.setgid(account.pw_gid)
        os.setuid(uid)

    return apply_uid


def launch_native(binary: Path, uid: int) -> subprocess.Popen[str]:
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise FixtureError("native fixture executable is unavailable")
    process = subprocess.Popen(
        [str(binary), "--stay-alive"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        preexec_fn=_preexec_for_uid(uid),
    )
    marker = _read_readiness(process)
    if marker.strip() != READY_MARKER:
        terminate(process)
        raise FixtureError("native fixture did not report readiness")
    _log("launch-native", "ready")
    return process


def _read_readiness(process: subprocess.Popen[str]) -> str:
    if process.stdout is None:
        raise FixtureError("fixture process has no readiness stream")
    ready, _, _ = select.select([process.stdout], [], [], 5)
    if not ready:
        terminate(process)
        raise FixtureError("fixture did not report readiness before its deadline")
    return process.stdout.readline()


def prepare_flatpak(output: Path, uid: int, *, system_bus_address: str) -> dict[str, str]:
    """Install only into the payload's isolated user root, with a private bus."""

    if uid != os.geteuid():
        raise FixtureError("Flatpak smoke launch requires the fixture owner UID")
    environment = _flatpak_environment(output)
    # Flatpak queries parental-control services even for a --user install.
    # Fixture smoke tests must not depend on the host's system bus or policy.
    environment["DBUS_SYSTEM_BUS_ADDRESS"] = system_bus_address
    repository = output / "flatpak-repository"
    if not repository.is_dir():
        raise FixtureError("Flatpak fixture repository is unavailable")
    remote = "onpc-test-fixture"
    _run(
        ["flatpak", "--user", "remote-add", "--no-gpg-verify", "--no-enumerate",
         "--no-use-for-deps", remote, repository.as_uri()],
        environment=environment,
    )
    _run(
        ["flatpak", "--user", "install", "--noninteractive", "--assumeyes", "--runtime", remote, PLATFORM_ID],
        environment=environment,
    )
    _run(
        ["flatpak", "--user", "install", "--no-deps", "--noninteractive", "--assumeyes", remote, APP_ID],
        environment=environment,
    )
    return environment


def launch_flatpak(output: Path, uid: int, *, system_bus_address: str) -> subprocess.Popen[str]:
    """Headless mechanical runtime smoke; not a customer GUI assertion."""
    environment = prepare_flatpak(output, uid, system_bus_address=system_bus_address)
    process = subprocess.Popen(
        ["flatpak", "--user", "run", "--die-with-parent", "--no-documents-portal", APP_ID, "--stay-alive"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=environment,
        preexec_fn=_preexec_for_uid(uid),
    )
    marker = _read_readiness(process)
    if marker.strip() != READY_MARKER:
        terminate(process)
        raise FixtureError("Flatpak fixture did not report readiness")
    _log("launch-flatpak", "ready")
    return process


def report_process_identity(process: subprocess.Popen[str]) -> dict[str, int]:
    if process.poll() is not None:
        raise FixtureError("fixture process exited before identity inspection")
    try:
        uid = os.stat(f"/proc/{process.pid}").st_uid
    except OSError as error:
        raise FixtureError("fixture process identity is unavailable") from error
    return {"pid": process.pid, "uid": uid}


def terminate(process: subprocess.Popen[str]) -> None:
    if process.poll() is None:
        process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired as error:
        raise FixtureError("identity-recorded fixture process did not terminate") from error
    if process.stdout is not None:
        process.stdout.close()
    if process.stderr is not None:
        process.stderr.close()
    _log("terminate", "passed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="empty directory for the disposable fixture payload")
    parser.add_argument("--verify", action="store_true", help="verify an existing fixture payload instead of building")
    arguments = parser.parse_args()
    try:
        if arguments.verify:
            verify(arguments.output.resolve(strict=True))
        else:
            build(arguments.output)
    except FixtureError as error:
        print(f"test-fixtures: outcome=failed category={error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    os.umask(0o022)  # Packed directory modes must not depend on the caller's umask.
    raise SystemExit(main())
