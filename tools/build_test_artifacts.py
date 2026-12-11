#!/usr/bin/env python3
"""Build digest-identified Debian/Fedora and application-fixture test artifacts.

The output is an input to the guarded installed-system runner. This builder
never installs the product: package construction happens in a private source
copy and application fixtures are emitted as an ordinary payload directory.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tarfile
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from artifact_inputs import BUILD_PATH, container_build
from tools import package_inputs, build_targets, upgrade_history


REPOSITORY = Path(__file__).resolve().parents[1]
FIXTURE_BUILDER = REPOSITORY / "tests/fixtures/build_test_applications.py"
MANIFEST_NAME = "artifact-manifest.json"
MATRIX_NAME = 'package-matrix.json'
SCHEMA_VERSION = 1
PACKAGE_INPUT_NAME = 'package-input.json'
PACKAGE_INPUT_SCHEMA = 'onpc-package-input-v1'
# Published annotated v1.2 tag and its peeled commit, independently matched to
# the public GitHub tag object. The published tag is unsigned. Qualification
# never substitutes the working tree or rewrites its version for this input.
RELEASE_TAG = 'f0520a6f36ad43f57357cdc9e8cd9fa1216e73ae'
RELEASE_COMMIT = '81ffa5c37abeefdc922825bc27b5933b3eff3ba6'
RELEASE_VERSION = '1.2+ppa1~ubuntu26.04.1'
PREVIOUS_RELEASES = {
    'deb': {'name': 'v1.2', 'tag': RELEASE_TAG, 'commit': RELEASE_COMMIT,
            'version': RELEASE_VERSION, 'architecture': 'amd64'},
    # Unsigned v1.3 annotated tag/commit independently matched to GitHub's
    # public git/tags API on 2026-10-17. It contains the Fedora 44 recipe.
    'rpm': {'name': 'v1.3', 'tag': '8e2423f3308893cc8a582cb2a66f60aab5f88a77',
            'commit': '188be907c46b1cd0dabae06ac898c43e75beb05e',
            'version': '0:1.3-0.1.dev.fc44', 'architecture': 'x86_64'},
}
RPM_PRIOR_TARGET = 'fedora44'
RPM_PRIOR_INSTALLER = 'fedora-workstation'
RPM_PRIOR_OS_CHECK = '[ "$ID" != fedora ] || [ "$VARIANT_ID" != workstation ]'
# Legacy no-action inputs remain readable for verification.
NO_ACTION_REVISIONS = {
    'previous': '6efaef6e8adf0288ae0aa0462f53e6f69ce959e8',
    'current': 'a0171bcd9b3d48a0fd1f409028f96316398b4009',
}
NO_ACTION_VERSIONS = {
    'deb': ('1.5+ppa1~ubuntu26.04.1', '2.0+local1~ubuntu26.04.1'),
    'rpm': ('0:1.5-0.1.dev.fc44', '0:2.0-0.1.dev.fc44'),
}
NO_ACTION_RPM_RELEASES = {'previous': '0.1.dev', 'current': '0.2.dev'}
DEB_ACTIVATION_SUFFIX = '~activation1'
# Last reviewed package source before the single-grant redesign. Both sources
# initially report product 2.1, so give its private test binary a lower revision.
SAVED_GRANT_SCHEMA1_COMMIT = '0be15fa5433d4375ee9ad522f1ced5254f1683f9'
SAVED_GRANT_SCHEMA1_RPM_RELEASE = '0.0.1.dev'
# Finite process profile: retain today's packaging and payload, with
# only the actual pre-55a2c1ea broker module in the older package. No invented
# product logic or activation manifest is written by the fixture builder.
PROCESS_BASELINE = '14fcf510b5f36424969b949b8398cd63befc62b8'
PROCESS_MODULE = Path('broker/oh_no_parent_control/extension_monitor.py')
# The actual extension before 789cb5b0's lifecycle diagnostics, with all other
# current payloads intact. This is a finite update profile, not an old release.
SESSION_BASELINE = '9dc0c5542a9b482367c0cb285568041af8da3bb0'
SESSION_MODULE = Path('child/extension.js')
# The shipped service before its switch to the packaged wellbeing launcher.
# Its user-manager lifetime requires reboot; keep all public UI APIs current.
REBOOT_BASELINE = 'c1b39531a8eaf3bf1dde543a9e6dac26bd12217b'
REBOOT_MODULE = Path('data/systemd/user/oh-no-parent-control-wellbeing.service')


class ArtifactError(RuntimeError):
    """A reproducible artifact operation cannot continue safely."""


def _log(stage: str, outcome: str, **fields: str) -> None:
    suffix = " ".join(f"{name}={value}" for name, value in sorted(fields.items()))
    print(f"test-artifacts: stage={stage} outcome={outcome}" + (f" {suffix}" if suffix else ""), file=sys.stderr)


def _run(command: list[str], *, cwd: Path | None = None, environment: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    from tools.test_storage import scratch_descriptors
    from tools import host_disk
    try:
        return subprocess.run(command, cwd=cwd, env=host_disk.environment(environment), check=True, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              pass_fds=(*scratch_descriptors(), *host_disk.descriptors()))
    except (OSError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError):
            diagnostic = ((error.stdout or "") + "\n" + (error.stderr or "")).strip().splitlines()
            category = " | ".join(diagnostic[-180:]) if diagnostic else f"exit-{error.returncode}"
            _log("tool", "failed", command=command[0], category=category)
        raise ArtifactError(f"command failed: {command[0]}") from error


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _require_empty_output(output: Path) -> Path:
    resolved = output.resolve(strict=False)
    from tools.test_storage import storage_root
    if ((resolved == REPOSITORY or REPOSITORY in resolved.parents)
            and not resolved.is_relative_to(storage_root(REPOSITORY) / 'output/test-runs')):
        raise ArtifactError("artifact output must be outside the source checkout")
    if resolved.exists():
        if not resolved.is_dir() or any(resolved.iterdir()):
            raise ArtifactError("artifact output directory must be empty")
    else:
        resolved.mkdir(parents=True, mode=0o755)
    return resolved


def _source_paths() -> list[Path]:
    result = _run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z",
                   "--", "."], cwd=REPOSITORY)
    paths = sorted({Path(name) for name in result.stdout.split("\0")
                    if name})
    if not paths or any(path.is_absolute() or ".." in path.parts for path in paths):
        raise ArtifactError("source input list is invalid")
    present = []
    for path in paths:
        try:
            # Git's index includes unstaged deletions. Hash/copy the current
            # working tree, but retain links and special files for rejection.
            (REPOSITORY / path).lstat()
        except FileNotFoundError:
            continue
        present.append(path)
    if not present:
        raise ArtifactError("source input list is empty")
    return sorted(present)


def _source_digest(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for relative in paths:
        candidate = REPOSITORY / relative
        if candidate.is_symlink() or not candidate.is_file():
            raise ArtifactError(f"source input is not a regular file: {relative}")
        digest.update(relative.as_posix().encode("utf-8") + b"\0")
        digest.update(f"{candidate.stat().st_mode & 0o7777:o}".encode("ascii") + b"\0")
        with candidate.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    return digest.hexdigest()


def _copy_source(paths: list[Path], destination: Path, *, root=None) -> None:
    root = REPOSITORY if root is None else root
    for relative in paths:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / relative, target)


def _command_version(command: list[str]) -> str:
    result = _run(command)
    line = next((line.strip() for line in result.stdout.splitlines() if line.strip()), "")
    if not line:
        line = next((line.strip() for line in result.stderr.splitlines() if line.strip()), "")
    if not line:
        raise ArtifactError(f"tool did not report a version: {command[0]}")
    return line


def _fixture_digest(payload: Path) -> str:
    manifest = payload / "SHA256SUMS.json"
    try:
        contents = json.loads(manifest.read_text(encoding="utf-8"))
        files = contents["files"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ArtifactError("fixture builder did not produce a valid digest manifest") from error
    if contents.get("algorithm") != "sha256" or not isinstance(files, dict):
        raise ArtifactError("fixture digest manifest has an unsupported format")
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _metadata(source_paths: list[Path], source_digest: str) -> dict[str, Any]:
    # Documentation-only commits must not change package timestamps or identity.
    selection = ['HEAD', '--', *(path.as_posix() for path in source_paths)]
    revision = _run(['git', 'log', '-1', '--format=%H', *selection], cwd=REPOSITORY).stdout.strip()
    epoch = _run(['git', 'log', '-1', '--format=%ct', *selection], cwd=REPOSITORY).stdout.strip()
    from tools.vm_selection import vm_config
    origin = vm_config.remote_origin()
    if origin is not None and 'package_revision' in origin:
        # Transferred repositories contain finite shallow snapshots, not the
        # controller's complete log. Preserve its package-only commit/time.
        revision, epoch = origin['package_revision'], str(origin['package_epoch'])
    architecture = _run(["dpkg-architecture", "-qDEB_HOST_ARCH"], cwd=REPOSITORY).stdout.strip()
    if not revision or not epoch.isdecimal() or not architecture:
        raise ArtifactError("source revision metadata is invalid")
    return {
        "source": {"revision": revision, "digest_sha256": source_digest, "file_count": len(source_paths),
                   "scope": "package"},
        "build_inputs": {"source_date_epoch": int(epoch), "architecture": architecture,
                         "build_target": "ubuntu26.04", "target_architecture": "x86_64",
                         "deb_build_options": "nocheck parallel=2",
                         "package_command": ["dpkg-buildpackage", "--build=binary", "--no-sign", f"-a{architecture}"]},
        "tools": {"dpkg-architecture": _command_version(["dpkg-architecture", "--version"]),
                  "dpkg-buildpackage": _command_version(["dpkg-buildpackage", "--version"]),
                  "dpkg-deb": _command_version(["dpkg-deb", "--version"]),
                  "flatpak": _command_version(["flatpak", "--version"])},
    }


def build(output: Path, *, package_format, reuse: dict[str, Path] | None = None,
          build_target=None, architecture='x86_64', container_image=None, cache_fixtures=False) -> Path:
    if package_format not in ('deb', 'rpm'):
        raise ArtifactError('unsupported package format')
    source_paths = package_inputs.paths(REPOSITORY)
    source_digest = package_inputs.digest(REPOSITORY, source_paths)
    metadata = _metadata(source_paths, source_digest)
    return _build(output, REPOSITORY, source_paths, source_digest, metadata,
                  reuse=reuse, package_format=package_format, build_target=build_target,
                  architecture=architecture, container_image=container_image, cache_fixtures=cache_fixtures)


def _target_metadata(metadata, source_root, target, rpm_release='0.1.dev'):
    metadata['build_inputs'].update(build_target=target.name, target_architecture=target.architecture)
    if target.package_format == 'rpm':
        from tools.build_rpm import metadata as rpm_metadata
        metadata['build_inputs'].update(package_format='rpm', architecture=target.architecture,
                                       source_date_epoch=rpm_metadata(source_root, rpm_release)[1],
                                       rpm_release=rpm_release,
                                       package_command=['tools/build_rpm.py'])
    return metadata


def _build(output, source_root, source_paths, source_digest, metadata, *, package_format, reuse=None,
           rpm_release='0.1.dev', build_target=None, architecture='x86_64', container_image=None,
           cache_fixtures=False, saved_grant_schema1=False, prior_deb_dbus=False):
    if package_format not in ('deb', 'rpm'):
        raise ArtifactError('unsupported package format')
    target = build_targets.get(build_target or ('fedora44' if package_format == 'rpm' else 'ubuntu26.04'),
                               architecture, package_format)
    if saved_grant_schema1 and package_format == 'rpm':
        rpm_release = SAVED_GRANT_SCHEMA1_RPM_RELEASE
    output = _require_empty_output(output)
    reuse = reuse or {}
    _target_metadata(metadata, source_root, target, rpm_release)
    _log("build", "started", revision=metadata["source"]["revision"][:12])
    from tools.test_storage import scratch_directory
    with tempfile.TemporaryDirectory(prefix="onpc-package-build-", dir=scratch_directory()) as temporary_name:
        temporary = Path(temporary_name)
        # Stable, private build settings; caller desktop/terminal/home settings
        # cannot affect either artifacts or their reuse identity.
        home = temporary / 'home'
        home.mkdir()
        environment = {"PATH": BUILD_PATH, "LANG": "C.UTF-8",
                       "HOME": str(home), "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
                       "SOURCE_DATE_EPOCH": str(metadata["build_inputs"]["source_date_epoch"]),
                                    "DEB_BUILD_OPTIONS": metadata["build_inputs"]["deb_build_options"]}
        package_output = output / "package"
        if 'package' in reuse:
            cached = reuse['package']
            if cached.is_dir():
                shutil.copytree(cached, package_output)
            else:
                package_output.mkdir()
                shutil.copy2(cached, package_output / cached.name)
            packages = sorted(package_output.glob('oh-no-parent-control_*.deb' if
                package_format == 'deb' else 'oh-no-parent-control-[0-9]*.x86_64.rpm'))
        else:
            source_copy = temporary / "source"
            source_copy.mkdir()
            _copy_source(source_paths, source_copy, root=source_root)
            if (package_inputs.paths(source_root) != source_paths
                    or package_inputs.digest(source_root, source_paths) != source_digest
                    or package_inputs.digest(source_copy, source_paths) != source_digest):
                raise ArtifactError('package source inputs changed while copying')
            package_inputs.stamp_commit(source_copy, metadata['source']['revision'])
            if package_format == 'rpm':
                if (target.name != RPM_PRIOR_TARGET and 'release_tag' in metadata['source']
                        and adapt_prior_rpm_installer(source_copy)):
                    metadata['build_inputs']['prior_installer'] = RPM_PRIOR_INSTALLER
                # Keep the caller's rootless build image/storage identity. The
                # maintained builder freezes inputs and disables networking.
                from tools.build_package import build_rpm
                build_rpm(source_copy, package_output, release=rpm_release,
                          target=target.name, architecture=target.architecture,
                          container_image=container_image)
                packages = sorted(package_output.glob('oh-no-parent-control-[0-9]*.x86_64.rpm'))
            else:
                from tools import build_package
                if saved_grant_schema1:
                    lower_debian_source_version(source_copy)
                if prior_deb_dbus:
                    adapt_prior_deb_dependencies(source_copy)
                # Historical releases predate the container recipe. Use the
                # maintained prepared environment for the build.
                build_package.build(source_copy, target.architecture, destination=package_output,
                                    target=target.name, environment=environment, builder_root=REPOSITORY,
                                    package_command=metadata['build_inputs']['package_command'],
                                    container_image=container_image)
                packages = sorted(package_output.glob("oh-no-parent-control_*.deb"))
        if len(packages) != 1:
            raise ArtifactError("package build did not produce exactly one binary package")
        destination = package_output / packages[0].name
        if packages[0] != destination:
            shutil.copyfile(packages[0], destination)
        verify_package_target(destination, target, build_inputs=metadata['build_inputs'])
        fixture_output = output / "fixtures"
        if 'fixtures' in reuse:
            shutil.copytree(reuse['fixtures'], fixture_output)
        else:
            # Fixture contents are independent of the product commit timestamp.
            fixture_environment = environment | {'SOURCE_DATE_EPOCH': '0'}
            def build_fixtures():
                _run([sys.executable, '-I', '-S', '-B', str(FIXTURE_BUILDER), '--output', str(fixture_output)],
                     cwd=REPOSITORY, environment=fixture_environment)

            if cache_fixtures:
                from e2e_startup_cache import prepare_fixtures
                prepare_fixtures(REPOSITORY, fixture_output, build_fixtures)
            else:
                build_fixtures()
        manifest = {"schema_version": SCHEMA_VERSION, **metadata, "artifacts": {
            "package": {"path": f"package/{destination.name}", "sha256": _sha256(destination)},
            "fixtures": {"path": "fixtures", "digest_manifest": "fixtures/SHA256SUMS.json", "sha256": _fixture_digest(fixture_output)},
        }}
        (output / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    verify(output)
    _log("build", "passed", package=destination.name)
    return output / MANIFEST_NAME


def tagged_release(repository, name):
    """Bind a release name to its annotated tag and peeled source commit."""
    if not name.startswith('v'):
        raise ArtifactError('invalid release tag name')
    upgrade_history.version_key(name[1:])
    prefix = ['git', '-c', 'safe.directory=' + str(repository)]
    ref = 'refs/tags/' + name
    try:
        tag = _run([*prefix, 'rev-parse', '--verify', ref + '^{tag}'], cwd=repository).stdout.strip()
        headers = _run([*prefix, 'cat-file', 'tag', tag], cwd=repository).stdout.split('\n\n', 1)[0].splitlines()
        if len(headers) < 3 or headers[1:3] != ['type commit', 'tag ' + name]:
            raise ArtifactError('tag does not directly name its release commit')
        commit = headers[0].removeprefix('object ')
        if re.fullmatch(r'[0-9a-f]{40}', tag) is None or re.fullmatch(r'[0-9a-f]{40}', commit) is None:
            raise ArtifactError('invalid release object identity')
    except ArtifactError as error:
        raise ArtifactError(f'annotated {name} release source unavailable; check the published Git tag on the controller') from error
    return {'name': name, 'tag': tag, 'commit': commit}


@contextmanager
def released_source(*, repository=None, package_format='deb', release=None):
    """Read a verified release into shared scratch, without Git edits."""
    repository = REPOSITORY if repository is None else repository
    if release is None:
        release = _require_previous_release(package_format)
        actual = tagged_release(repository, release['name'])
        if any(actual[key] != release[key] for key in actual):
            raise ArtifactError(f"authentic {release['name']} release source unavailable")
    with historical_source(release['commit'], repository=repository) as root:
        if 'version' not in release and json.loads((root / 'data/app.json').read_text())['version'] != release['name'][1:]:
            raise ArtifactError(f"{release['name']} tag does not match its source product version")
        yield root


@contextmanager
def historical_source(commit, *, repository=None):
    """Export the package inputs declared by an exact reviewed commit."""
    repository = REPOSITORY if repository is None else repository
    prefix = ['git', '-c', 'safe.directory=' + str(repository)]
    from tools.test_storage import scratch_directory, scratch_descriptors
    with tempfile.TemporaryDirectory(prefix='onpc-release-source-', dir=scratch_directory()) as name:
        workspace = Path(name)
        discovery = workspace / 'discovery'
        root = workspace / 'package'
        discovery.mkdir()
        with tempfile.TemporaryFile(dir=workspace) as exported:
            subprocess.run([*prefix, 'archive', '--format=tar', commit], cwd=repository,
                           check=True, stdout=exported, pass_fds=scratch_descriptors())
            exported.seek(0)
            with tarfile.open(fileobj=exported) as archive:
                members = archive.getmembers()
                files = set()
                other_paths = []
                for entry in members:
                    relative = Path(entry.name)
                    if relative.is_absolute() or '..' in relative.parts:
                        raise ArtifactError(f'unsafe historical archive path in {commit[:12]}: {entry.name!r}')
                    if entry.isfile():
                        files.add(relative)
                    elif not entry.isdir():
                        other_paths.append(relative)
                archive.extractall(discovery, members=(entry for entry in members if entry.isfile() or entry.isdir()),
                                   filter='data')
        if Path('Makefile') not in files:
            raise ArtifactError(f'historical package manifest requires a regular Makefile in {commit[:12]}')
        # Preserve tracked names for Make wildcards without extracting links or special files.
        for relative in other_paths:
            (discovery / relative).touch(exist_ok=False)
        # Historical inputs come from the archive, including any generated assets
        # committed at the time. The old registry may predate today's schema.
        selected = package_inputs.paths(discovery, refresh_support=False)
        for relative in selected:
            if relative not in files:
                raise ArtifactError(f'historical package input is missing or nonregular in {commit[:12]}: {relative}')
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            (discovery / relative).rename(target)
        if package_inputs.paths(root) != selected:
            raise ArtifactError(f'historical package manifest depends on files outside its input list in {commit[:12]}')
        yield root


def historical_identity(root, revision):
    selected = package_inputs.paths(root)
    return {'revision': revision, 'scope': 'package',
            'digest_sha256': package_inputs.digest(root, selected), 'file_count': len(selected)}


def debian_source_version(root):
    return _run(['dpkg-parsechangelog', '-l' + str(root / 'debian/changelog'),
                 '-S', 'Version']).stdout.strip()


def lower_debian_source_version(root):
    changelog = root / 'debian/changelog'
    version = debian_source_version(root)
    changelog.write_text(changelog.read_text().replace(
        '(' + version + ')', '(' + version + DEB_ACTIVATION_SUFFIX + ')', 1))


def build_no_action(output, *, package_format, build_target=None, architecture='x86_64'):
    """Build increasing native packages from the same product payload."""
    build_activation(output, package_format=package_format, profile='none',
                     build_target=build_target, architecture=architecture)


@contextmanager
def process_source(*, repository=None, package_format='rpm'):
    with activation_source(PROCESS_BASELINE, PROCESS_MODULE, repository=repository,
                           package_format=package_format) as root:
        yield root


@contextmanager
def session_source(*, repository=None, package_format='rpm'):
    with activation_source(SESSION_BASELINE, SESSION_MODULE, repository=repository,
                           package_format=package_format) as root:
        yield root


@contextmanager
def reboot_source(*, repository=None, package_format='rpm'):
    with activation_source(REBOOT_BASELINE, REBOOT_MODULE, repository=repository,
                           package_format=package_format) as root:
        yield root


@contextmanager
def activation_source(baseline=None, module=None, *, repository=None, package_format='rpm'):
    repository = REPOSITORY if repository is None else repository
    if baseline is None and package_format == 'rpm':
        yield repository
        return
    from tools.test_storage import scratch_directory
    with tempfile.TemporaryDirectory(prefix='onpc-process-source-', dir=scratch_directory()) as name:
        root = Path(name)
        _copy_source(package_inputs.paths(repository), root, root=repository)
        if baseline is not None:
            with historical_source(baseline, repository=repository) as old:
                shutil.copy2(old / module, root / module)
            if (root / module).read_bytes() == (repository / module).read_bytes():
                raise ArtifactError('activation profile requires changed payload')
        if package_format == 'deb':
            # Debian takes its version from the changelog, rather than a
            # separate RPM Release input. Give only the private predecessor a
            # lower native version; keep today's packaging and product logic.
            lower_debian_source_version(root)
        yield root


ACTIVATION_INPUTS = {
    'none': (activation_source, 'deb_version_suffix', DEB_ACTIVATION_SUFFIX),
    'process': (process_source, 'process_baseline', PROCESS_BASELINE),
    'session': (session_source, 'session_baseline', SESSION_BASELINE),
    'reboot': (reboot_source, 'reboot_baseline', REBOOT_BASELINE),
}


def build_process(output, *, package_format):
    return build_activation(output, package_format=package_format, profile='process')


def build_session(output, *, package_format):
    return build_activation(output, package_format=package_format, profile='session')


def build_activation(output, *, package_format, profile, build_target=None, architecture='x86_64'):
    if package_format not in ('deb', 'rpm'):
        raise ArtifactError('unsupported package format')
    source, marker, value = ACTIVATION_INPUTS[profile]
    output = _require_empty_output(output)
    for label, release in NO_ACTION_RPM_RELEASES.items():
        with source(package_format=package_format) if label == 'previous' else nullcontext(REPOSITORY) as root:
            selected = package_inputs.paths(root)
            digest = package_inputs.digest(root, selected)
            metadata = _metadata(selected, digest)
            if package_format == 'rpm':
                metadata['source']['rpm_release'] = release
            if label == 'previous' and (profile != 'none' or package_format == 'deb'):
                metadata['source'][marker] = value
            _build(output / label, root, selected, digest, metadata,
                   package_format=package_format, rpm_release=release,
                   build_target=build_target, architecture=architecture, cache_fixtures=True,
                   reuse={'fixtures': output / 'previous' / 'fixtures'} if label == 'current' else None)
    verify_upgrade(output)


def verify_no_action_payloads(packages, *, activation='none'):
    """Compare the actual shipped activation manifests with the product classifier."""
    import runpy
    from tools.test_storage import scratch_directory, scratch_descriptors
    member = './usr/share/oh-no-parent-control/package-activation.json'
    classifier = runpy.run_path(str(REPOSITORY / 'packaging/package_activation.py'))
    with tempfile.TemporaryDirectory(prefix='onpc-activation-pair-', dir=scratch_directory()) as name:
        paths = []
        for label, package in packages.items():
            if package.suffix == '.rpm':
                archive = subprocess.run(['rpm2cpio', str(package)], check=True, capture_output=True,
                                         pass_fds=scratch_descriptors()).stdout
                raw = subprocess.run(['cpio', '--extract', '--to-stdout', '--quiet', member],
                    input=archive, check=True, capture_output=True,
                    pass_fds=scratch_descriptors()).stdout
            else:
                archive = subprocess.run(['dpkg-deb', '--fsys-tarfile', str(package)],
                    check=True, capture_output=True, pass_fds=scratch_descriptors()).stdout
                with tarfile.open(fileobj=io.BytesIO(archive)) as content:
                    entries = [entry for entry in content if entry.name == member]
                    if len(entries) != 1 or not entries[0].isfile():
                        raise ArtifactError('no-action activation manifest missing or ambiguous')
                    raw = content.extractfile(entries[0]).read()
            if not 0 < len(raw) <= 1024 * 1024:
                raise ArtifactError('no-action activation manifest unavailable')
            path = Path(name) / (label + '.json')
            path.write_bytes(raw)
            paths.append(path)
        if classifier['changed_impacts'](*paths) != ([] if activation == 'none' else [activation]):
            old, new = (classifier['read_manifest'](path) for path in paths)
            for path in sorted(old.keys() | new.keys()):
                before, after = old.get(path), new.get(path)
                if before != after:
                    _log('activation-difference', 'observed', path=path,
                         previous=json.dumps(before), current=json.dumps(after))
            raise ArtifactError('reviewed update activation mismatch: ' + activation)


def release_identity(root, release, *, named=False):
    selected = package_inputs.paths(root)
    return {'revision': release['commit'], 'release_tag': release['tag'], 'scope': 'package',
            **({'release_name': release['name']} if named else {}),
            'digest_sha256': package_inputs.digest(root, selected), 'file_count': len(selected)}


def _require_previous_release(package_format):
    if package_format not in PREVIOUS_RELEASES:
        raise ArtifactError('unsupported upgrade package format')
    return PREVIOUS_RELEASES[package_format]


def matrix_release(repository, package_format, name, *, revision):
    _, supported = upgrade_history.supported_releases(repository, package_format, revision=revision)
    if not isinstance(name, str) or name not in {'v' + version for version, _ in supported}:
        raise ArtifactError(f'{name!r} is not a supported earlier {package_format.upper()} release')
    return tagged_release(repository, name)


def adapt_prior_rpm_installer(root):
    """Replace the historical Fedora 44-only gates in a private build copy."""
    spec = root / 'rpm/oh-no-parent-control.spec.in'
    if 'Requires:       gnome-shell < 51\n' not in spec.read_text():
        return False
    for relative, replacements in (
            ('rpm/oh-no-parent-control.spec.in', (
                ('Requires:       gnome-shell < 51\n', ''),)),
            ('packaging/fedora.inc', (
                ('[ "$ID" != fedora ] || [ "$VERSION_ID" != 44 ] || [ "$VARIANT_ID" != workstation ]',
                 RPM_PRIOR_OS_CHECK),
                ('Fedora Workstation 44;', 'Fedora Workstation;'),
                ('Fedora Workstation 44 for this', 'Fedora Workstation for this')))):
        path = root / relative
        content = path.read_text()
        for original, replacement in replacements:
            if content.count(original) != 1:
                raise ArtifactError(f'unexpected historical Fedora installer input: {relative}')
            content = content.replace(original, replacement)
        path.write_text(content)
    return True


def prior_deb_needs_dbus(root, target):
    # Ubuntu 26.10 switched the system bus to dbus-broker. Older releases
    # relied on dbus-run-session being present without declaring dbus-daemon.
    if target.package_format != 'deb' or tuple(map(int, target.version.split('.'))) < (26, 10):
        return False
    return not re.search(r'^Depends:.*?, dbus-daemon(?:,|$)',
                         (root / 'debian/control').read_text(), re.MULTILINE)


def adapt_prior_deb_dependencies(root):
    control = root / 'debian/control'
    content, count = re.subn(r'^(Depends:.*?, )dbus-user-session(?=,|$)',
                             r'\g<1>dbus-daemon, dbus-user-session', control.read_text(),
                             flags=re.MULTILINE)
    if count != 1:
        raise ArtifactError('unexpected historical Debian D-Bus dependency')
    control.write_text(content)


def build_upgrade(output, *, package_format, build_target=None, architecture='x86_64', upgrade_from=None,
                  saved_grant_schema1=False):
    """Prepare a current package paired with a genuine earlier product payload."""
    from upgrade_package_cache import prepare_current, prepare_release

    if upgrade_from is not None and saved_grant_schema1:
        raise ArtifactError('saved-grant schema 1 inputs select their own predecessor')
    revision = upgrade_history.main_revision(REPOSITORY) if upgrade_from else None
    if saved_grant_schema1:
        previous_source = historical_source(SAVED_GRANT_SCHEMA1_COMMIT)
    else:
        release = (matrix_release(REPOSITORY, package_format, upgrade_from, revision=revision) if upgrade_from else
                   _require_previous_release(package_format))
        previous_source = released_source(package_format=package_format,
                                          **({'release': release} if upgrade_from else {}))
    output = _require_empty_output(output)
    target = build_targets.get(build_target or ('fedora44' if package_format == 'rpm' else 'ubuntu26.04'),
                               architecture, package_format)
    target_options = dict(package_format=package_format, build_target=target.name, architecture=architecture)
    builder = sys.modules[__name__]
    current = output / 'current'
    with historical_source(revision) if revision else nullcontext(REPOSITORY) as root:
        paths = package_inputs.paths(root)
        metadata = (_historical_upgrade_metadata(historical_identity(root, revision)) if revision else
                    _metadata(paths, package_inputs.digest(root, paths)))
        prepare_current(builder, current, root, target, metadata,
                        lambda container_image=None: _build(current, root, paths,
                            metadata['source']['digest_sha256'], metadata,
                            container_image=container_image, cache_fixtures=True, **target_options))
    with previous_source as root:
        source = (historical_identity(root, SAVED_GRANT_SCHEMA1_COMMIT) if saved_grant_schema1 else
                  release_identity(root, release, named=bool(upgrade_from)))
        prior_deb_dbus = not saved_grant_schema1 and prior_deb_needs_dbus(root, target)
        previous = output / 'previous'

        def build_previous(*, package=None, metadata=None):
            reuse = {'fixtures': current / 'fixtures'}
            if package is not None:
                reuse['package'] = package
            _build(previous, root, package_inputs.paths(root), source['digest_sha256'],
                   metadata or _historical_upgrade_metadata(source), reuse=reuse,
                   saved_grant_schema1=saved_grant_schema1, prior_deb_dbus=prior_deb_dbus,
                   **target_options)
            verify_upgrade(output)
            return verify(previous)

        if saved_grant_schema1:
            build_previous()
        else:
            prepare_release(builder, previous, target, source, build_previous,
                            variant='deb-dbus-daemon' if prior_deb_dbus else None)


def _historical_upgrade_metadata(source):
    metadata = _metadata(package_inputs.paths(REPOSITORY), source['digest_sha256'])
    metadata['source'] = source
    metadata['build_inputs']['source_date_epoch'] = int(_run(
        ['git', 'show', '-s', '--format=%ct', source['revision']], cwd=REPOSITORY).stdout.strip())
    return metadata


def package_identity(path):
    if path.suffix == '.rpm':
        values = _run(['rpm', '-qp', '--queryformat',
            '%{NAME}\n%{EPOCHNUM}:%{VERSION}-%{RELEASE}\n%{ARCH}\n', str(path)]).stdout.splitlines()
        if len(values) != 3 or any(not value or '\t' in value for value in values):
            raise ArtifactError('package identity unavailable')
        return {'name': values[0], 'version': values[1], 'architecture': values[2],
                'sha256': _sha256(path)}
    values = _run(['dpkg-deb', '-f', str(path), 'Package', 'Version', 'Architecture']).stdout.splitlines()
    # dpkg prints field prefixes for a multi-field query.
    fields = dict(row.split(': ', 1) for row in values)
    if set(fields) != {'Package', 'Version', 'Architecture'}:
        raise ArtifactError('package identity unavailable')
    return {'name': fields['Package'], 'version': fields['Version'],
            'architecture': fields['Architecture'], 'sha256': _sha256(path)}


def verify_package_target(path, target, *, build_inputs=None):
    """Check headers independently of filenames and claimed build inputs."""
    identity = package_identity(path)
    if (path.suffix != '.' + target.package_format or identity['name'] != 'oh-no-parent-control'
            or identity['architecture'] != target.package_architecture
            or not target.matches_package_version(identity['version'])):
        raise ArtifactError('package build target or architecture mismatch')
    if build_inputs and 'build_target' in build_inputs and (
            build_inputs['build_target'], build_inputs.get('target_architecture')) != (
            target.name, target.architecture):
        raise ArtifactError('package build target or architecture mismatch')
    return identity


def _require_newer_version(new, old, *, package_format):
    if package_format == 'deb':
        _run(['dpkg', '--compare-versions', new, 'gt', old])
        return
    # Compare epoch, version and release separately with RPM's own comparator.
    # Strict EVR parsing also keeps package header values out of Lua syntax.
    pattern = r'([0-9]+):([A-Za-z0-9][A-Za-z0-9._+~^]*)-([A-Za-z0-9][A-Za-z0-9._+~^]*)'
    values = [re.fullmatch(pattern, value) for value in (new, old)]
    if any(value is None for value in values):
        raise ArtifactError('invalid RPM upgrade version')
    for current, previous in zip(values[0].groups(), values[1].groups()):
        result = _run(['rpm', '--eval',
            '%{lua:print(rpm.vercmp("' + current + '","' + previous + '"))}']).stdout.strip()
        if result == '1':
            return
        if result != '0':
            raise ArtifactError('RPM upgrade version is not newer')
    raise ArtifactError('RPM upgrade version is not newer')


def verify_upgrade(output, *, staged=False, repository=None, package_only=False):
    """Independently bind both manifests, source identities and exact package bytes."""
    output = Path(output)
    if output.resolve() != output or not output.is_dir():
        raise ArtifactError('unsafe upgrade asset directory')
    owner = output.stat().st_uid
    if owner not in (os.geteuid(), REPOSITORY.stat().st_uid):
        raise ArtifactError('unsafe upgrade asset owner')
    for path in (output, *output.rglob('*')):
        info = path.lstat()
        if (path.resolve() != path or info.st_uid != owner or info.st_mode & 0o022
                or not (stat.S_ISDIR(info.st_mode) or
                        (stat.S_ISREG(info.st_mode) and info.st_nlink == 1))):
            raise ArtifactError('unsafe upgrade asset file')
    if not staged:
        if set(path.name for path in output.iterdir()) != {'current', 'previous'}:
            raise ArtifactError('upgrade input layout mismatch')
        for root in (output / 'current', output / 'previous'):
            if any(os.path.lexists(root / name) for name in (
                    'package.deb', 'package.rpm', 'installed-files.json', 'transfer-sha256.json', 'previous')):
                raise ArtifactError('upgrade staging name collision')
    current_root = output if staged else output / 'current'
    options = {'package_only': True} if package_only else {}
    current, previous = verify(current_root, **options), verify(output / 'previous', **options)
    formats = {Path(manifest['artifacts']['package']['path']).suffix
               for manifest in (current, previous)}
    if len(formats) != 1:
        raise ArtifactError('upgrade package format mismatch')
    package_format = formats.pop().removeprefix('.')
    release = _require_previous_release(package_format)
    repository = REPOSITORY if repository is None else repository
    current_inputs, previous_inputs = (manifest.get('build_inputs', {}) for manifest in (current, previous))
    target_fields = ('build_target', 'target_architecture')
    if ('build_target' in current_inputs and 'build_target' in previous_inputs
            and any(current_inputs.get(key) != previous_inputs.get(key) for key in target_fields)):
        raise ArtifactError('upgrade package build targets do not match')
    target = build_targets.get(current_inputs.get('build_target',
        'fedora44' if package_format == 'rpm' else 'ubuntu26.04'),
        current_inputs.get('target_architecture', 'x86_64'), package_format)
    saved_grant_schema1 = previous['source'].get('revision') == SAVED_GRANT_SCHEMA1_COMMIT
    historical_no_action = previous['source'].get('revision') == NO_ACTION_REVISIONS['previous']
    process = 'process_baseline' in previous['source']
    session = 'session_baseline' in previous['source']
    reboot = 'reboot_baseline' in previous['source']
    deb_no_action = package_format == 'deb' and 'deb_version_suffix' in previous['source']
    activation_profile = process or session or reboot
    rpm_no_action = (package_format == 'rpm' and 'rpm_release' in previous['source']
                     and not activation_profile)
    no_action = historical_no_action or rpm_no_action or deb_no_action
    release_name = previous['source'].get('release_name')
    if release_name is not None and (no_action or activation_profile or saved_grant_schema1):
        raise ArtifactError('ambiguous upgrade test source')
    main = upgrade_history.main_revision(repository) if release_name is not None else None
    release_version = release['version']
    prior_fedora44_only = True
    prior_deb_dbus = False
    if saved_grant_schema1:
        with historical_source(SAVED_GRANT_SCHEMA1_COMMIT, repository=repository) as root:
            if previous['source'] != historical_identity(root, SAVED_GRANT_SCHEMA1_COMMIT):
                raise ArtifactError('saved-grant schema 1 source identity mismatch')
            if package_format == 'rpm':
                from tools.build_rpm import metadata as rpm_metadata
                version = rpm_metadata(root, SAVED_GRANT_SCHEMA1_RPM_RELEASE)[0]
                release_version = f'0:{version}-{SAVED_GRANT_SCHEMA1_RPM_RELEASE}{target.dist}'
                prior_fedora44_only = False
            else:
                release_version = debian_source_version(root) + DEB_ACTIVATION_SUFFIX
    elif activation_profile or deb_no_action:
        if historical_no_action or sum((process, session, reboot, deb_no_action)) != 1:
            raise ArtifactError('ambiguous activation profile')
        profile = 'reboot' if reboot else 'session' if session else 'process' if process else 'none'
        source, marker, value = ACTIVATION_INPUTS[profile]
        with source(repository=repository, package_format=package_format) as root:
            selected_previous = package_inputs.paths(root)
            expected_previous = {**current['source'],
                'digest_sha256': package_inputs.digest(root, selected_previous),
                'file_count': len(selected_previous),
                marker: value}
            if package_format == 'rpm':
                expected_previous['rpm_release'] = NO_ACTION_RPM_RELEASES['previous']
            if previous['source'] != expected_previous:
                raise ArtifactError('activation source identity mismatch')
        if package_format == 'rpm' and current['source'].get('rpm_release') != NO_ACTION_RPM_RELEASES['current']:
            raise ArtifactError('process RPM release input mismatch')
    elif rpm_no_action:
        for label, manifest in (('previous', previous), ('current', current)):
            if manifest['source'].get('rpm_release') != NO_ACTION_RPM_RELEASES[label]:
                raise ArtifactError('no-action RPM release input mismatch')
        if ({key: value for key, value in previous['source'].items() if key != 'rpm_release'}
                != {key: value for key, value in current['source'].items() if key != 'rpm_release'}):
            raise ArtifactError('no-action RPM source generation mismatch')
    elif historical_no_action:
        for label, manifest in (('previous', previous), ('current', current)):
            revision = NO_ACTION_REVISIONS[label]
            with historical_source(revision, repository=repository) as root:
                if manifest['source'] != historical_identity(root, revision):
                    raise ArtifactError('no-action source identity mismatch')
    else:
        if release_name is not None:
            release = matrix_release(repository, package_format, release_name, revision=main)
        with released_source(repository=repository, package_format=package_format,
                             **({'release': release} if release_name is not None else {})) as root:
            if previous['source'] != release_identity(root, release, named=release_name is not None):
                raise ArtifactError(f"{release['name']} source identity mismatch")
            prior_deb_dbus = prior_deb_needs_dbus(root, target)
            if release_name is not None:
                if package_format == 'rpm':
                    prior_fedora44_only = 'Requires:       gnome-shell < 51\n' in (
                        root / 'rpm/oh-no-parent-control.spec.in').read_text()
                    release_version = f'0:{release_name[1:]}-0.1.dev{target.dist}'
                else:
                    release_version = debian_source_version(root)
    current_source = {key: value for key, value in current['source'].items()
                      if not (rpm_no_action or (activation_profile and package_format == 'rpm')) or key != 'rpm_release'}
    with (historical_source(main, repository=repository) if main else nullcontext(repository)) as root:
        revision = main or current_source.get('revision')
        if not historical_no_action and (not isinstance(revision, str) or
                re.fullmatch(r'[0-9a-f]{40}', revision) is None or current_source != historical_identity(root, revision)):
            raise ArtifactError('current package source identity mismatch')
        if package_format == 'rpm':
            from tools.build_rpm import metadata as rpm_metadata
            current_version = rpm_metadata(root, '0.1.dev')[0]
            expected = f'0:{current_version}-0.1.dev{target.dist}'
        else:
            expected = debian_source_version(root)
    identities = {}
    for label, directory, manifest in (('current', current_root, current),
                                       ('previous', output / 'previous', previous)):
        item = package_identity(directory / manifest['artifacts']['package']['path'])
        if item['name'] != 'oh-no-parent-control' or item['architecture'] != target.package_architecture:
            raise ArtifactError('upgrade package product or architecture mismatch')
        identities[label] = item
    old, new = identities['previous'], identities['current']
    if prior_deb_dbus:
        old_deb = output / 'previous' / previous['artifacts']['package']['path']
        dependencies = _run(['dpkg-deb', '-f', str(old_deb), 'Depends']).stdout
        if 'dbus-daemon' not in [item.strip() for item in dependencies.split(',')]:
            raise ArtifactError('historical test DEB lacks the dbus-daemon dependency')
    prior_installer = None
    if package_format == 'rpm':
        if target.name != RPM_PRIOR_TARGET and prior_fedora44_only and not (no_action or activation_profile):
            old_rpm = str(output / 'previous' / previous['artifacts']['package']['path'])
            requirements = _run(['rpm', '-qp', '--requires', old_rpm]).stdout.splitlines()
            shell_requirements = {line for line in requirements if line.startswith('gnome-shell ')}
            scripts = _run(['rpm', '-qp', '--scripts', old_rpm]).stdout
            prior_installer = previous.get('build_inputs', {}).get('prior_installer')
            compatible = (prior_installer == RPM_PRIOR_INSTALLER
                          and shell_requirements == {'gnome-shell >= 50'} and RPM_PRIOR_OS_CHECK in scripts)
            legacy = (target.version == '45' and prior_installer == 'fedora45-gnome51'
                      and shell_requirements == {'gnome-shell >= 50', 'gnome-shell < 52'}
                      and '[ "$VERSION_ID" != 45 ]' in scripts)
            if not (compatible or legacy):
                raise ArtifactError('historical test RPM installer does not match the selected target')
    old_version = (release_version.rsplit('.fc', 1)[0] + target.dist
                   if package_format == 'rpm' and previous.get('build_inputs', {}).get('build_target')
                   else release_version)
    if rpm_no_action or (activation_profile and package_format == 'rpm'):
        old_version = f"0:{current_version}-{NO_ACTION_RPM_RELEASES['previous']}{target.dist}"
        expected = f"0:{current_version}-{NO_ACTION_RPM_RELEASES['current']}{target.dist}"
    elif activation_profile or deb_no_action:
        old_version = expected + DEB_ACTIVATION_SUFFIX
    elif historical_no_action:
        old_version, expected = NO_ACTION_VERSIONS[package_format]
    if package_format == 'deb':
        old_version = target.debian_version(old_version)
        expected = target.debian_version(expected)
    if (old['version'] != old_version or new['version'] != expected
            or old['sha256'] == new['sha256']
            or (not rpm_no_action and
                current['source']['digest_sha256'] == previous['source']['digest_sha256'])):
        raise ArtifactError('upgrade package release identity mismatch')
    _require_newer_version(new['version'], old['version'], package_format=package_format)
    if no_action or activation_profile:
        activation = ('reboot' if reboot else 'session-renewal' if session
                      else 'process-restart' if process else 'none')
        verify_no_action_payloads({'previous': output / 'previous' / previous['artifacts']['package']['path'],
                                  'current': current_root / current['artifacts']['package']['path']},
                                 activation=activation)
        return {'packages': identities, 'sources': {'current': current['source'], 'previous': previous['source']},
                'activation': activation}
    result = {'packages': identities, 'sources': {'current': current['source'], 'previous': previous['source']}}
    if prior_installer is not None:
        result['prior_installer'] = prior_installer
    return result


def verify_package_input(output: Path) -> dict[str, Any]:
    """Verify a controller-staged package without claiming a fixture collection.

    This distinct schema carries the original verified source identity, exact
    package alias and installation metadata. It is never a full artifact input.
    """
    try:
        manifest = json.loads((output / PACKAGE_INPUT_NAME).read_text(encoding='utf-8'))
        if (type(manifest) is not dict or set(manifest) - {'build_inputs'} != {
                'schema', 'source', 'artifacts', 'installed_files_sha256'}
                or manifest['schema'] != PACKAGE_INPUT_SCHEMA
                or type(manifest['source']) is not dict
                or type(manifest['artifacts']) is not dict
                or set(manifest['artifacts']) != {'package'}):
            raise ValueError('fields')
        package = manifest['artifacts']['package']
        if 'build_inputs' in manifest:
            inputs = manifest['build_inputs']
            if type(inputs) is not dict:
                raise ValueError('build inputs')
            if 'build_target' in inputs or 'target_architecture' in inputs:
                build_targets.get(inputs.get('build_target'), inputs.get('target_architecture'),
                                  Path(package['path']).suffix.removeprefix('.'))
        if (type(package) is not dict or set(package) != {'path', 'sha256'}
                or package['path'] not in ('package.deb', 'package.rpm')
                or any(type(value) is not str or re.fullmatch(r'[0-9a-f]{64}', value) is None
                       for value in (package['sha256'], manifest['installed_files_sha256']))):
            raise ValueError('package')
        for name, expected in ((package['path'], package['sha256']),
                               ('installed-files.json', manifest['installed_files_sha256'])):
            path = output / name
            info = path.lstat()
            if (path.resolve() != path or not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1 or _sha256(path) != expected):
                raise ValueError('bytes')
        alternate = 'package.rpm' if package['path'] == 'package.deb' else 'package.deb'
        if os.path.lexists(output / alternate) or os.path.lexists(output / MANIFEST_NAME):
            raise ValueError('ambiguous input')
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ArtifactError('package input verification failed') from error
    return manifest


def verify(output: Path, *, package_only=False) -> dict[str, Any]:
    if package_only:
        return verify_package_input(output)
    try:
        manifest = json.loads((output / MANIFEST_NAME).read_text(encoding="utf-8"))
        package = manifest["artifacts"]["package"]
        fixtures = manifest["artifacts"]["fixtures"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ArtifactError("artifact manifest is invalid") from error
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ArtifactError("artifact manifest schema is unsupported")
    package_path = (output / package.get("path", "")).resolve(strict=False)
    if output not in package_path.parents or not package_path.is_file() or package.get("sha256") != _sha256(package_path):
        raise ArtifactError("package artifact digest verification failed")
    fixture_path = (output / fixtures.get("path", "")).resolve(strict=False)
    if output not in fixture_path.parents or not fixture_path.is_dir() or fixtures.get("sha256") != _fixture_digest(fixture_path):
        raise ArtifactError("fixture artifact digest verification failed")
    _log("verify", "passed")
    return manifest


def build_matrix(output):
    output = _require_empty_output(output)
    targets = build_targets.configured(REPOSITORY)
    members = []
    fixtures = {}
    for target in targets:
        relative = target.name + '/' + target.architecture
        build(output / relative, package_format=target.package_format,
              build_target=target.name, architecture=target.architecture,
              reuse={'fixtures': fixtures[target.architecture]} if target.architecture in fixtures else None)
        fixtures.setdefault(target.architecture, output / relative / 'fixtures')
        members.append({'build_target': target.name, 'architecture': target.architecture, 'path': relative})
    (output / MATRIX_NAME).write_text(json.dumps({'schema': 1, 'targets': members}, indent=2) + '\n')
    verify_matrix(output)


def verify_matrix(output):
    try:
        matrix = json.loads((output / MATRIX_NAME).read_text())
        expected = [{'build_target': target.name, 'architecture': target.architecture,
                     'path': target.name + '/' + target.architecture}
                    for target in build_targets.configured(REPOSITORY)]
        if matrix != {'schema': 1, 'targets': expected}:
            raise ValueError('matrix target selection mismatch')
        for entry in expected:
            manifest = verify(output / entry['path'])
            inputs = manifest['build_inputs']
            target = build_targets.get(entry['build_target'], entry['architecture'])
            if Path(manifest['artifacts']['package']['path']).suffix != '.' + target.package_format:
                raise ValueError('matrix package format mismatch')
            verify_package_target(output / entry['path'] / manifest['artifacts']['package']['path'], target,
                                  build_inputs=manifest['build_inputs'])
            if any(inputs[key] != value for key, value in (
                    ('build_target', entry['build_target']), ('target_architecture', entry['architecture']))):
                raise ValueError('matrix target provenance mismatch')
        return matrix
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ArtifactError('package matrix verification failed') from error


def compare(first: Path, second: Path) -> None:
    if (first / MATRIX_NAME).exists() or (second / MATRIX_NAME).exists():
        matrix = verify_matrix(first)
        if matrix != verify_matrix(second):
            raise ArtifactError('package matrix mismatch')
        for entry in matrix['targets']:
            compare(first / entry['path'], second / entry['path'])
        return
    first_manifest = verify(first)
    second_manifest = verify(second)
    for key in ("source", "build_inputs"):
        if first_manifest[key] != second_manifest[key]:
            raise ArtifactError(f"repeated build changed {key}")
    first_package = first_manifest["artifacts"]["package"]
    second_package = second_manifest["artifacts"]["package"]
    if first_package["path"] != second_package["path"] or first_package["sha256"] != second_package["sha256"]:
        raise ArtifactError("repeated build changed the package")
    for path in (first / first_package["path"], second / second_package["path"]):
        if path.suffix == '.rpm':
            _run(['rpm', '-qpi', str(path)])
            _run(['rpm', '-qpl', str(path)])
        else:
            _run(["dpkg-deb", "--info", str(path)])
            _run(["dpkg-deb", "--contents", str(path)])
    if first_manifest["artifacts"]["fixtures"] != second_manifest["artifacts"]["fixtures"]:
        raise ArtifactError("repeated build changed the fixture payload")
    _log("reproducibility", "passed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="an empty output directory outside the checkout")
    parser.add_argument("--verify", action="store_true", help="verify an existing artifact manifest")
    parser.add_argument("--reuse", action="store_true", help="prepare verified matching inputs, building on a cache miss")
    parser.add_argument('--package-format', choices=('deb', 'rpm'),
                        help='required for every build; no default package format')
    parser.add_argument('--build-target')
    parser.add_argument('--architecture', default='x86_64')
    parser.add_argument('--matrix', action='store_true', help='build every configured target/architecture combination')
    parser.add_argument('--upgrade-inputs', action='store_true',
                        help='build pinned genuine prior-release/current inputs for the selected format')
    parser.add_argument('--upgrade-from', help='dated earlier product release tag for --upgrade-inputs')
    parser.add_argument('--saved-grant-schema1-inputs', action='store_true',
                        help='build the pinned saved-grant schema 1 and current packages')
    parser.add_argument('--no-action-inputs', action='store_true',
                        help='build the finite version-only update with no activation')
    parser.add_argument('--process-inputs', action='store_true',
                        help='build the finite older-broker/current process update')
    parser.add_argument('--session-inputs', action='store_true',
                        help='build the finite older-extension/current session update')
    parser.add_argument('--reboot-inputs', action='store_true',
                        help='build the finite earlier-service/current reboot update')
    parser.add_argument('--native-inputs', action='store_true',
                        help='prepare the reviewed finite native dependency pair, not product packages')
    parser.add_argument('--verify-native-inputs', action='store_true',
                        help='reverify a native dependency bundle without changing it')
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("FIRST", "SECOND"), help="compare two built artifact directories")
    arguments = parser.parse_args()
    if not (arguments.verify or arguments.compare or arguments.verify_native_inputs or arguments.matrix) and arguments.package_format is None:
        parser.error('--package-format deb|rpm is required when building')
    try:
        if arguments.upgrade_from is not None and not arguments.upgrade_inputs:
            raise ArtifactError('--upgrade-from requires --upgrade-inputs')
        if arguments.package_format:
            target = build_targets.get(arguments.build_target or
                ('fedora44' if arguments.package_format == 'rpm' else 'ubuntu26.04'),
                arguments.architecture, arguments.package_format)
        if arguments.matrix:
            if (arguments.output is None or arguments.package_format or arguments.build_target
                    or arguments.reuse or arguments.upgrade_inputs or arguments.no_action_inputs
                    or arguments.saved_grant_schema1_inputs
                    or arguments.native_inputs or arguments.verify_native_inputs or arguments.verify
                    or arguments.compare or arguments.process_inputs or arguments.session_inputs or arguments.reboot_inputs
                    or arguments.architecture != 'x86_64'):
                raise ArtifactError('--matrix requires only --output')
            build_matrix(arguments.output)
            return 0
        if arguments.process_inputs or arguments.session_inputs or arguments.reboot_inputs:
            if (arguments.output is None or arguments.verify or arguments.compare or arguments.reuse
                    or arguments.upgrade_inputs or arguments.no_action_inputs or arguments.native_inputs
                    or arguments.saved_grant_schema1_inputs
                    or arguments.verify_native_inputs
                    or sum((arguments.process_inputs, arguments.session_inputs, arguments.reboot_inputs)) != 1):
                raise ArtifactError('activation inputs require only --output and --package-format')
            build_activation(arguments.output, package_format=arguments.package_format,
                             build_target=arguments.build_target, architecture=arguments.architecture,
                             profile='reboot' if arguments.reboot_inputs else
                                     'session' if arguments.session_inputs else 'process')
            return 0
        if arguments.no_action_inputs:
            if (arguments.output is None or arguments.verify or arguments.compare or arguments.reuse
                    or arguments.upgrade_inputs or arguments.native_inputs or arguments.verify_native_inputs
                    or arguments.saved_grant_schema1_inputs):
                raise ArtifactError('--no-action-inputs requires only --output and --package-format')
            build_no_action(arguments.output, package_format=arguments.package_format,
                            build_target=arguments.build_target, architecture=arguments.architecture)
            return 0
        if arguments.native_inputs or arguments.verify_native_inputs:
            from tools.native_transaction_inputs import prepare, verify as verify_native
            if (arguments.output is None or arguments.verify or arguments.compare or
                    arguments.reuse or arguments.upgrade_inputs or arguments.saved_grant_schema1_inputs or
                    arguments.native_inputs and arguments.verify_native_inputs):
                raise ArtifactError('native inputs require only --output and an explicit build format')
            if arguments.verify_native_inputs:
                verify_native(arguments.output, package_format=arguments.package_format)
            else:
                prepare(arguments.output, package_format=arguments.package_format)
        elif arguments.upgrade_inputs or arguments.saved_grant_schema1_inputs:
            if (arguments.output is None or arguments.verify or arguments.compare or arguments.reuse
                    or arguments.upgrade_inputs and arguments.saved_grant_schema1_inputs):
                raise ArtifactError('upgrade inputs require one source profile, --output and --package-format')
            build_upgrade(arguments.output, package_format=arguments.package_format,
                          build_target=arguments.build_target, architecture=arguments.architecture,
                          upgrade_from=arguments.upgrade_from,
                          saved_grant_schema1=arguments.saved_grant_schema1_inputs)
        elif arguments.reuse:
            if arguments.output is None or arguments.verify or arguments.compare:
                raise ArtifactError('--reuse requires only --output')
            if container_build(target) is None:
                build(arguments.output, package_format=target.package_format,
                      build_target=target.name, architecture=target.architecture, cache_fixtures=True)
                return 0
            # Import by the same tools path used by the maintained launchers.
            from e2e_startup_cache import prepare_artifacts
            prepare_artifacts(sys.modules[__name__], arguments.output.resolve(strict=True), target)
        elif arguments.compare:
            compare(arguments.compare[0].resolve(strict=True), arguments.compare[1].resolve(strict=True))
        elif arguments.verify:
            if arguments.output is None:
                raise ArtifactError("--verify requires --output")
            output = arguments.output.resolve(strict=True)
            if (output / MATRIX_NAME).is_file():
                verify_matrix(output)
            elif (output / 'previous').is_dir() and (output / 'current').is_dir():
                verify_upgrade(output)
            else:
                verify(output)
        elif arguments.output is not None:
            build(arguments.output, package_format=arguments.package_format,
                  build_target=arguments.build_target, architecture=arguments.architecture)
        else:
            raise ArtifactError("--output is required when building")
    except (ArtifactError, ValueError, OSError, subprocess.SubprocessError) as error:
        _log("command", "failed", category=str(error))
        return 1
    return 0


if __name__ == "__main__":
    if not sys.flags.isolated or not sys.flags.no_site:
        os.execv(sys.executable, [sys.executable, '-I', '-S', '-B', __file__, *sys.argv[1:]])
    os.umask(0o022)
    raise SystemExit(main())
