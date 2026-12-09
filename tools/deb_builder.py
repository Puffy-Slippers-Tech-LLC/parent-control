"""Caller-owned Ubuntu build image; setup installs dependencies, builds do not."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_targets
    from .test_storage import scratch_directory, scratch_descriptors
else:
    import build_targets
    from test_storage import scratch_directory, scratch_descriptors


DEFAULT_TARGET = 'ubuntu26.04'
_IMAGE_ID = re.compile(r'[0-9a-f]{64}')


def inputs(root: Path, *, target=DEFAULT_TARGET):
    selected = build_targets.get(target, package_format='deb')
    recipe = (root / 'debian/Containerfile').read_bytes()
    base = b'FROM docker.io/library/ubuntu:26.04\n'
    if recipe.count(base) != 1:
        raise ValueError('unexpected Ubuntu builder base image')
    recipe = recipe.replace(base, f'FROM docker.io/library/ubuntu:{selected.version}\n'.encode())
    # Binary Depends changes do not invalidate the build environment.
    control = (root / 'debian/control').read_text().split('\n\n', 1)[0] + '\n'
    requirements = []
    collecting = False
    for line in control.splitlines():
        if not line.startswith((' ', '\t')):
            collecting = line.startswith(('Build-Depends:', 'Build-Depends-Arch:', 'Build-Depends-Indep:'))
        if collecting:
            requirements.append(line)
    fingerprint = hashlib.sha256(recipe + b'\0' + '\n'.join(requirements).encode()).hexdigest()
    return recipe, control, f'localhost/onpc-deb-builder:{target}-{fingerprint[:20]}'


def require_image(root: Path, *, target=DEFAULT_TARGET) -> str:
    image = inputs(root, target=target)[2]
    guidance = 'run ./setup.sh --package'
    if shutil.which('podman') is None:
        raise ValueError(f'{target} DEB builder is missing; {guidance}')
    result = subprocess.run(['podman', 'image', 'exists', image], check=False,
                            pass_fds=scratch_descriptors())
    if result.returncode != 0:
        raise ValueError(f'{target} DEB builder is unavailable or outdated; {guidance}')
    return image


def image_id(root: Path, *, target=DEFAULT_TARGET) -> str:
    image = require_image(root, target=target)
    result = subprocess.run(['podman', 'image', 'inspect', '--format', '{{.Id}}', image],
                            check=False, capture_output=True, text=True, pass_fds=scratch_descriptors())
    identity = result.stdout.strip().removeprefix('sha256:')
    if result.returncode or _IMAGE_ID.fullmatch(identity) is None:
        raise ValueError(f'{target} DEB builder image identity is unavailable; run ./setup.sh --package')
    return identity


def setup(root: Path, *, target=DEFAULT_TARGET) -> None:
    if shutil.which('podman') is None:
        raise ValueError('podman is missing; run ./setup.sh --package')
    recipe, control, image = inputs(root, target=target)
    with tempfile.TemporaryDirectory(prefix='onpc-deb-builder-', dir=scratch_directory()) as temporary:
        context = Path(temporary)
        (context / 'Containerfile').write_bytes(recipe)
        (context / 'control').write_text(control)
        subprocess.run(['podman', 'build', '--pull=missing', '--tag', image, str(context)],
                       check=True, pass_fds=scratch_descriptors())
    require_image(root, target=target)
    print(f'setup: {target} DEB builder is ready', flush=True)


def command(root: Path, workspace: Path, architecture: str, *, target=DEFAULT_TARGET,
            environment=None, container_image: str | None = None) -> list[str]:
    environment = os.environ if environment is None else environment
    if container_image is not None and _IMAGE_ID.fullmatch(container_image) is None:
        raise ValueError('DEB container build requires an exact image ID')
    return ['podman', 'run', '--rm', '--pull=never', '--network=none',
            '--userns=keep-id', '--cap-drop=all',
            '--env', f'DEB_BUILD_OPTIONS={environment.get("DEB_BUILD_OPTIONS", "")}',
            *(['--env', 'SOURCE_DATE_EPOCH=' + environment['SOURCE_DATE_EPOCH']]
              if 'SOURCE_DATE_EPOCH' in environment else []),
            '--volume', f'{workspace}:/build:rw,Z',
            container_image or require_image(root, target=target),
            'make', '--no-print-directory', '_build-package', f'DEB_HOST_ARCH={architecture}']


if __name__ == '__main__':
    import sys
    if len(sys.argv) != 1:
        sys.exit('setup-deb-builder: invoke through ./setup.sh')
    try:
        root = Path(__file__).resolve().parents[1]
        for target in build_targets.configured(root):
            if target.package_format == 'deb' and not target.native():
                setup(root, target=target.name)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f'setup-deb-builder: {error}')
