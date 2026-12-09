"""Noninteractive system and app updates within the installed guest release."""

from contextlib import contextmanager
import os
import pwd
import shutil
import subprocess
import time

# The administrator the newvm installer creates; manually created VMs may lack it.
PROVISIONING_USER = 'edgar'


def run_package_command(command):
    environment = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive', 'NEEDRESTART_MODE': 'a'}
    subprocess.run(command, check=True, timeout=3600, env=environment, stdin=subprocess.DEVNULL)


def update_packages(os_id):
    if os_id == 'ubuntu':
        commands = (
            ['apt-get', '-o', 'APT::Update::Error-Mode=any', 'update'],
            ['apt-get', '-o', 'DPkg::Lock::Timeout=300',
             '-o', 'Dpkg::Options::=--force-confdef', '-o', 'Dpkg::Options::=--force-confold',
             '-y', 'dist-upgrade'],
            ['apt-get', 'check'],
        )
    elif os_id == 'fedora':
        commands = (['dnf5', '--refresh', '-y', 'upgrade'], ['dnf5', 'check'])
    else:
        raise ValueError('baseline:unsupported-os')
    for command in commands:
        print(f'baseline: updating {os_id}: {command[-1]}', flush=True)
        # APT does not classify every gateway error as retryable.
        attempts = 3 if command[-1] == 'update' else 1
        for attempt in range(1, attempts + 1):
            try:
                run_package_command(command)
            except subprocess.CalledProcessError as error:
                if error.returncode != 100 or attempt == attempts:
                    raise
                print('baseline: [update:apt-index-retry] retrying Ubuntu index refresh', flush=True)
                time.sleep(5)
            else:
                break


def cleanup_ubuntu_kernels():
    # APT's garbage set protects the running and fallback kernels. Match the
    # versioned Ubuntu packages, including common headers without a flavor.
    unused_kernels = '?and(?installed,?garbage,?name(^linux-.*-[0-9]+[.][0-9]+[.][0-9]+-[0-9]+))'
    print('baseline: [update:kernel-cleanup] removing unused Ubuntu kernels', flush=True)
    run_package_command(['apt-get', '-o', 'DPkg::Lock::Timeout=300',
                         '-o', 'APT::Get::AutomaticRemove=false',
                         '-y', 'remove', unused_kernels])


def update_guest(os_id, *, snap_is_healthy, username=PROVISIONING_USER):
    update_packages(os_id)
    if not snap_is_healthy:
        print('baseline: [update:snap-skipped] snap_is_healthy=false', flush=True)
    elif shutil.which('snap'):
        print('baseline: [update:snap] refreshing installed Snaps', flush=True)
        subprocess.run(['snap', 'wait', 'system', 'seed.loaded'], check=True, timeout=600)
        subprocess.run(['snap', 'refresh'], check=True, timeout=1800)
    if shutil.which('flatpak'):
        print('baseline: [update:flatpak-system] updating system Flatpaks', flush=True)
        update = ['update', '--noninteractive', '-y']
        subprocess.run(['flatpak', '--system', *update], check=True, timeout=1800)
        try:
            pwd.getpwnam(username)
        except KeyError:
            # Older or manually installed baselines may have a different administrator.
            return
        print('baseline: [update:flatpak-user] updating provisioning account Flatpaks', flush=True)
        with account_session(username):
            subprocess.run([*account_command(username), 'flatpak', '--user', *update],
                           check=True, timeout=1800)


def account_command(username):
    """Command prefix that runs as an account on its user manager's session bus.

    Commands use local file access only, so no desktop VFS daemons start before
    login. The bus exists only within account_session().
    """
    uid = pwd.getpwnam(username).pw_uid
    return ('runuser', '-u', username, '--', 'env', 'GIO_USE_VFS=local',
            f'XDG_RUNTIME_DIR=/run/user/{uid}',
            f'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus')


@contextmanager
def account_session(username):
    """Run the account's systemd user manager, whose bus account_command() uses.

    Its session bus works with dbus-daemon and dbus-broker, while Ubuntu 26.10
    no longer ships dbus-run-session. A manager started here is stopped again;
    an existing one is reused and kept.
    """
    unit = f'user@{pwd.getpwnam(username).pw_uid}.service'
    started = subprocess.run(['systemctl', 'is-active', '--quiet', unit],
                             stdin=subprocess.DEVNULL, timeout=120).returncode != 0
    if started:
        subprocess.run(['systemctl', 'start', unit], check=True, stdin=subprocess.DEVNULL, timeout=300)
    try:
        yield
    finally:
        if started:
            subprocess.run(['systemctl', 'stop', unit], check=True, stdin=subprocess.DEVNULL, timeout=300)
