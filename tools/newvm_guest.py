"""Update boots of a newly installed VM. Staged by the unattended installer."""

import os
from pathlib import Path
import subprocess
import sys

from guest_updates import (PLASMA_DISPLAY_MANAGERS, PROVISIONING_USER, account_session,
                           cleanup_ubuntu_kernels, suppress_first_login, suppress_plasma_welcome,
                           update_guest)

SERVICE = 'onpc-newvm-first-boot.service'
TIMEZONE = 'America/Los_Angeles'
BOOT_ID = Path('/proc/sys/kernel/random/boot_id')
KERNEL_CLEANUP = Path(__file__).with_name('kernel-cleanup')


def run(*args):
    return subprocess.run(args, check=True, stdin=subprocess.DEVNULL, text=True, timeout=120)


def report(witness, attempt):
    with open('/dev/ttyS0', 'w', encoding='ascii') as serial:
        # An existing console prompt may end without a newline.
        serial.write(f'\n{witness} {attempt}\n')


def release():
    # Read again after updates, even if /etc/os-release has just been replaced.
    import shlex

    values = {}
    for line in Path('/etc/os-release').read_text().splitlines():
        key, _, value = line.partition('=')
        if key in ('ID', 'VERSION_ID'):
            values[key] = shlex.split(value)[0]
    return values.get('ID'), values.get('VERSION_ID')


def main(distribution, version, desktop, hostname, attempt, snap_health):
    run('systemctl', 'disable', SERVICE)
    expected_release = distribution, version
    if (release() != expected_release or os.uname().nodename != hostname or
            Path('/etc/localtime').resolve() != Path('/usr/share/zoneinfo') / TIMEZONE):
        raise ValueError('Unexpected installed distribution, release, hostname or timezone')
    if desktop == 'plasma':
        if (Path('/etc/systemd/system/display-manager.service').resolve().name not in PLASMA_DISPLAY_MANAGERS
                or not Path('/usr/share/wayland-sessions/plasma.desktop').is_file()):
            raise ValueError('Plasma installation requires SDDM or Plasma Login Manager and a Plasma Wayland session')

    if desktop == 'cinnamon':
        if (Path('/etc/systemd/system/display-manager.service').resolve().name != 'lightdm.service'
                or not Path('/usr/share/xsessions/cinnamon.desktop').is_file()
                or not Path('/usr/share/wayland-sessions/cinnamon-wayland.desktop').is_file()):
            raise ValueError('Mint installation requires LightDM and both Cinnamon sessions')

    cleanup_kernels = distribution in ('ubuntu', 'linuxmint')
    if cleanup_kernels and KERNEL_CLEANUP.exists():
        previous_boot = KERNEL_CLEANUP.read_text()
        if not previous_boot or previous_boot == BOOT_ID.read_text():
            raise ValueError('Kernel cleanup requires a fresh boot')
        cleanup_ubuntu_kernels()
        KERNEL_CLEANUP.unlink()
    else:
        if distribution == 'fedora':
            run('fedora-third-party', 'enable')
        update_guest(distribution, snap_is_healthy=snap_health == 'true', username=PROVISIONING_USER)
        if release() != expected_release:
            raise ValueError('The installed OS release changed during updates')
        if cleanup_kernels:
            KERNEL_CLEANUP.write_text(BOOT_ID.read_text())
            run('systemctl', 'enable', SERVICE)
            report('ONPC-NEWVM-UPDATES-APPLIED', attempt)
            return

    # Finish before display-manager startup.
    suppress_plasma_welcome(PROVISIONING_USER)
    if desktop == 'gnome':
        with account_session(PROVISIONING_USER):
            suppress_first_login(PROVISIONING_USER, distribution, version)

        if distribution == 'ubuntu':
            Path('/var/log/installer/autoinstall-user-data').unlink(missing_ok=True)
    directory = Path(__file__).parent
    (directory / 'guest_updates.py').unlink()
    Path(__file__).unlink()
    directory.rmdir()
    Path('/etc/systemd/system', SERVICE).unlink()
    report('ONPC-NEWVM-UPDATED', attempt)


if __name__ == '__main__':
    main(*sys.argv[1:])
