"""Kubuntu container behind tools/preview-* --plasma. ./setup.sh builds its image."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tools/plasma_preview'
CONTEXT = ('Containerfile', 'onpc-preview@.service', 'onpc-preview-broker.service')
GUIDANCE = 'run ./setup.sh --preview-only'
# The uid each surface runs as inside the image. It maps to the caller outside.
ACCOUNTS = {'parent': ('onpc-parent-jamie', 1000), 'child': ('onpc-child-jordan', 1002),
            'kiosk': ('onpc-child-jordan', 1002)}


def dependencies(control: str) -> str:
    """The package's own runtime dependencies, as Kubuntu installs them."""
    binary = control.split('\n\n', 1)[1]
    line = next(line for line in binary.splitlines() if line.startswith('Depends:'))
    items = (item.strip() for item in line.removeprefix('Depends:').split(','))
    return ''.join(f'{item}\n' for item in items if not item.startswith('${'))


def inputs() -> tuple[dict[str, bytes], str]:
    files = {name: (SOURCE / name).read_bytes() for name in CONTEXT}
    files['depends'] = dependencies((ROOT / 'debian/control').read_text()).encode()
    digest = hashlib.sha256()
    for name, content in files.items():
        digest.update(f'{name}\0{len(content)}\0'.encode() + content)
    return files, f'localhost/onpc-plasma-preview:{digest.hexdigest()[:20]}'


def image_exists(image: str) -> bool:
    if shutil.which('podman') is None:
        raise ValueError(f'podman is missing; {GUIDANCE}')
    return subprocess.run(['podman', 'image', 'exists', image], check=False).returncode == 0


def setup() -> None:
    files, image = inputs()
    if not image_exists(image):
        with tempfile.TemporaryDirectory(prefix='onpc-plasma-preview-') as temporary:
            for name, content in files.items():
                (Path(temporary) / name).write_bytes(content)
            subprocess.run(['podman', 'build', '--pull=missing', '--tag', image, temporary], check=True)
    print('setup: Plasma preview image is ready', flush=True)


def host_display() -> list[str]:
    """Mount the desktop's X11 display. GNOME gives X11 windows a frame to move and resize them."""
    display = os.environ.get('DISPLAY', '')
    socket = Path('/tmp/.X11-unix') / f'X{display.removeprefix(":").split(".")[0]}'
    cookie = Path(os.environ.get('XAUTHORITY') or Path.home() / '.Xauthority')
    if not display.startswith(':') or not socket.is_socket() or not cookie.is_file():
        raise ValueError('--plasma needs a desktop session with X11 or Xwayland')
    return ['--volume', f'{socket}:/run/onpc-preview/x11', '--volume', f'{cookie}:/run/onpc-preview/xauthority:ro']


def run(surface: str) -> int:
    """Show one surface until its window closes or the caller interrupts it."""
    image = inputs()[1]
    if not image_exists(image):
        raise ValueError(f'the Plasma preview image is missing or outdated; {GUIDANCE}')
    account, uid = ACCOUNTS[surface]
    name = f'onpc-preview-{surface}-{os.getpid()}'
    command = [
        'podman', 'run', '--detach', '--rm', '--name', name, '--pull=never', '--network=none',
        '--systemd=always', '--user=root', f'--userns=keep-id:uid={uid},gid={uid}',
        '--security-opt=label=disable',
        # systemd's service sandboxes and KWin need these, inside the container's own user namespace.
        '--cap-add=SYS_ADMIN,SYS_NICE',
        '--device=/dev/dri', '--tz=local', '--env', f'ONPC_PREVIEW_SURFACE={surface}',
        '--volume', f'{ROOT}:/src:ro', *host_display(),
        image, '/sbin/init', f'--unit=onpc-preview@{account}.service',
    ]
    print('Opening the Kubuntu preview. The parent password is "preview". Press Ctrl+C here to stop.', flush=True)
    try:
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        # Show the output of the apps, the widget's controller and the widget itself.
        # Only this process holds the pipe, so the container also ends if it is killed.
        subprocess.Popen(['podman', 'exec', '--interactive', name, 'sh', '-c',
                          'journalctl --follow --no-tail --output=cat _COMM=python3 + _COMM=gjs + _COMM=plasmashell &'
                          ' cat; systemctl poweroff'], stdin=subprocess.PIPE)
        return subprocess.run(['podman', 'wait', name], check=False, stdout=subprocess.DEVNULL).returncode
    except KeyboardInterrupt:
        return 0
    finally:
        subprocess.run(['podman', 'stop', '--ignore', '--time=10', name], check=False, stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    try:
        setup()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f'setup-plasma-preview: {error}')
