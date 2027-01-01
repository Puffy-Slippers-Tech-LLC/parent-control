"""Noninteractive system and app updates within the installed guest release."""

from contextlib import contextmanager
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import time

# The administrator the newvm installer creates; manually created VMs may lack it.
PROVISIONING_USER = 'edgar'
PLASMA_DISPLAY_MANAGERS = frozenset({'sddm.service', 'plasmalogin.service'})


def run_package_command(command, timeout=3600):
    environment = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive', 'NEEDRESTART_MODE': 'a'}
    subprocess.run(command, check=True, timeout=timeout, env=environment, stdin=subprocess.DEVNULL)


def update_packages(os_id):
    if os_id in ('ubuntu', 'linuxmint'):
        upgrade = ['apt-get', '-o', 'DPkg::Lock::Timeout=300',
                   '-o', 'Dpkg::Options::=--force-confdef', '-o', 'Dpkg::Options::=--force-confold',
                   '-y', 'dist-upgrade']
        download = (['apt-get', '-o', 'APT::Update::Error-Mode=any', 'update'],
                    [*upgrade, '--download-only'])
        check = ['apt-get', 'check']
    elif os_id == 'fedora':
        upgrade = ['dnf5', '-y', 'upgrade']
        # DNF5 otherwise keeps using a mirror that still sends 1000 bytes/s.
        download = ([*upgrade, '--refresh', '--setopt=minrate=50k', '--downloadonly'],)
        check = ['dnf5', 'check']
    else:
        raise ValueError('baseline:unsupported-os')
    # Mirrors can briefly fail, crawl or list packages that some of them do not
    # serve yet. Each attempt refreshes the indexes, then resumes downloading,
    # possibly from another mirror. Only downloads are stopped early, because
    # interrupting an installation can leave packages half-installed.
    for attempt in range(1, 4):
        try:
            for command in download:
                print(f'baseline: updating {os_id}: {command[-1]}', flush=True)
                run_package_command(command, timeout=900)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt == 3:
                raise
            print('baseline: [update:package-retry] retrying package refresh and download', flush=True)
            time.sleep(30)
        else:
            break
    for command in (upgrade, check):
        print(f'baseline: updating {os_id}: {command[-1]}', flush=True)
        run_package_command(command)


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
    if os_id == 'linuxmint':
        print('baseline: [update:snap-skipped] Mint disables Snap', flush=True)
    elif not snap_is_healthy:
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


def suppress_first_login(username, os_id, version):
    """Disable the desktop's welcome screen for an individual account.

    GNOME requires account_session(username) for its Shell settings.
    """
    home = Path('/home', username)
    if os_id == 'linuxmint':
        # mintwelcome-launcher checks this flag before opening the welcome screen.
        markers = [home / '.linuxmint/mintwelcome/norun.flag']
    else:
        markers = [home / '.config/gnome-initial-setup-done']
    if os_id == 'ubuntu':
        # Ubuntu also opens the wizard once per release, unless this marker exists.
        if not re.fullmatch(r'[0-9]+\.[0-9]{2}', version):
            raise ValueError('Ubuntu release identity is malformed')
        markers.append(home / '.config/gnome-initial-setup' / f'upgrade-{version}-done')
    # Drop privileges before accessing account-controlled paths, including any
    # symlinks. New directories and markers belong to the account, not root.
    user = ('runuser', '-u', username, '--')
    options = {'check': True, 'stdin': subprocess.DEVNULL, 'text': True, 'timeout': 120}
    subprocess.run([*user, 'mkdir', '-p', '--', str(markers[-1].parent)], **options)
    subprocess.run([*user, 'touch', '--', *map(str, markers)], **options)
    for path in markers:
        subprocess.run([*user, 'test', '-f', str(path)], **options)
    if os_id == 'linuxmint':
        return
    # Shell's tour is independent of initial setup. GNOME's schema documents a
    # future version as the supported suppression value. The account's session
    # bus lets dconf own its persistent database.
    settings = (*account_command(username), 'gsettings')
    key = ('org.gnome.shell', 'welcome-dialog-last-shown-version')
    disabled = "'4294967295'"
    subprocess.run([*settings, 'set', *key, disabled], **options)
    if subprocess.run([*settings, 'get', *key], capture_output=True, **options).stdout.strip() != disabled:
        raise ValueError('GNOME Shell tour remains enabled')


def suppress_plasma_welcome(username):
    """Keep Plasma's Welcome Center from opening at login or after Plasma upgrades.

    Applies wherever the Welcome Center is installed, on any distribution. Plasma
    opens it for accounts without a last seen version, and again after an upgrade
    unless its update page is disabled.
    """
    if shutil.which('plasma-welcome') is None:
        return
    # Drop privileges before accessing account-controlled paths.
    user = ('runuser', '-u', username, '--', 'env', 'LC_ALL=C.UTF-8', f'HOME=/home/{username}')
    entry = ('--file', 'plasma-welcomerc', '--group', 'General', '--key')
    options = {'check': True, 'stdin': subprocess.DEVNULL, 'text': True, 'timeout': 120}
    for key, value in (('LastSeenVersion', '999.0.0'), ('ShowUpdatePage', 'false')):
        subprocess.run([*user, 'kwriteconfig6', *entry, key, value], **options)
        if subprocess.run([*user, 'kreadconfig6', *entry, key], capture_output=True,
                          **options).stdout.strip() != value:
            raise ValueError('Plasma Welcome Center remains enabled')
