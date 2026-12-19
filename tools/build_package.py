#!/usr/bin/python3 -B
"""Build local packages for the configured targets."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from . import bump_version, build_rpm, deb_builder, package_inputs, build_targets
    from .test_storage import scratch_directory, scratch_descriptors
else:
    import deb_builder
    import bump_version
    import build_rpm
    import package_inputs
    import build_targets
    from test_storage import scratch_directory, scratch_descriptors


def build(root: Path, architecture: str = 'x86_64', *, destination: Path | None = None,
          target='ubuntu26.04', environment=None, package_command=None,
          builder_root: Path | None = None, container_image=None) -> None:
    target = build_targets.get(target, 'x86_64' if architecture == 'amd64' else architecture, 'deb')
    with tempfile.TemporaryDirectory(prefix='onpc-package-', dir=scratch_directory()) as temporary:
        source = Path(temporary) / 'source'
        source.mkdir()
        package_inputs.copy(root, source)
        target.retarget_changelog(source / 'debian/changelog')
        architecture = target.package_architecture
        native_command = package_command or ['make', '--no-print-directory', '_build-package',
                                              f'DEB_HOST_ARCH={architecture}']
        native = target.native()
        arguments = (native_command if native else
                     [*deb_builder.command(builder_root or source, Path(temporary), architecture,
                                           target=target.name, environment=environment,
                                           container_image=container_image)[:-4],
                      *native_command])
        # Podman needs the caller's prepared rootless storage. Package build
        # settings enter the container only through its explicit arguments.
        subprocess.run(
            arguments, cwd=source, check=True,
            env=environment if native else None, pass_fds=scratch_descriptors())
        output = destination or target.output(root)
        output.mkdir(parents=True, exist_ok=True)
        artifacts = (Path(temporary).iterdir() if package_command else (source / 'output/deb').iterdir())
        for artifact in artifacts:
            if not artifact.is_file():
                continue
            shutil.move(str(artifact), output / artifact.name)


def build_both(root: Path, architecture: str, release: str, *, targets=None, mode='rpm') -> None:
    targets = build_targets.configured(root) if targets is None else targets
    architecture = 'x86_64' if architecture == 'amd64' else architecture
    if any(target.architecture != architecture for target in targets):
        raise ValueError('requested architecture does not match configured targets')
    # One snapshot gives every target the same checkout generation. Each
    # backend receives its own copy and output tree; dpkg cleanup cannot race
    # RPM staging. Initialize the scratch lease before starting worker threads.
    with tempfile.TemporaryDirectory(prefix='onpc-build-', dir=scratch_directory()) as temporary:
        frozen = Path(temporary) / 'source'
        frozen.mkdir()
        package_inputs.copy(root, frozen)
        failures = []
        with ThreadPoolExecutor(max_workers=max(1, len(targets))) as pool:
            jobs = {}
            for target in targets:
                if target.package_format == 'deb':
                    job = pool.submit(build, frozen, architecture, destination=target.output(root),
                                      target=target.name)
                else:
                    job = pool.submit(build_rpm.build, frozen, target.output(root), target=target.name,
                                      architecture=architecture, release=release, mode=mode)
                jobs[f'{target.name}/{architecture}'] = job, target.output(root)
            built = []
            for name, (job, output) in jobs.items():
                try:
                    job.result()
                    built.append(output)
                except (OSError, ValueError, subprocess.CalledProcessError) as error:
                    failures.append(f'{name}: {error}')
        # Parallel builders interleave their logs; report results last, in target order.
        for output in built:
            print(f'\033[32mSUCCESS: build artifacts are in {output}\033[0m', flush=True)
        if failures:
            raise ValueError('; '.join(failures))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--architecture', default='x86_64')
    parser.add_argument('--build-target', help='build only this configured target')
    parser.add_argument('--format', choices=('both', 'deb', 'rpm', 'srpm', 'rpm-source'), default='both')
    parser.add_argument('--rpm-release', default='0.1.dev')
    arguments = parser.parse_args()
    try:
        root = Path(__file__).resolve().parents[1]
        bump_version.check_repository()
        targets = build_targets.configured(root)
        package_format = 'rpm' if arguments.format in ('srpm', 'rpm-source') else arguments.format
        targets = tuple(target for target in targets if
                        (package_format == 'both' or target.package_format == package_format)
                        and (arguments.build_target is None or target.name == arguments.build_target))
        if not targets:
            raise ValueError('no configured build targets match the selection')
        build_both(root, arguments.architecture, arguments.rpm_release, targets=targets,
                   mode=arguments.format if arguments.format in ('srpm', 'rpm-source') else 'rpm')
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'FAIL: build: {error}\n')
