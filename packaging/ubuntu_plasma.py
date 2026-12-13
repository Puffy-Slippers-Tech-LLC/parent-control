"""Configure the Ubuntu SDDM and Plasma integrations under package ownership."""

import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from distro_pam import LOGIN_CHECK, TIME_CHECK, logical_lines, run, sddm_installed
from lifecycle_migration import STATE_DIRECTORY, directory, erase, read, write


PAM = Path('/etc/pam.d')
VENDOR_PAM = Path('/usr/lib/pam.d')
SHARE = Path('/usr/share/oh-no-parent-control')
LIFECYCLE = Path('/usr/lib/oh-no-parent-control/lifecycle')
LIBEXEC = Path('/usr/libexec')
LAUNCHER = LIBEXEC / 'oh-no-parent-control-sddm-session'
CONFIG = Path('/etc/sddm.conf.d/90-oh-no-parent-control.conf')
THEMES = Path('/usr/share/sddm/themes')
NATIVE_SESSION = Path('/etc/sddm/wayland-session')
PLASMA_SESSION = Path('/usr/share/wayland-sessions/plasma.desktop')
LOCKER_SERVICES = ('kde', 'kde-fingerprint', 'kde-smartcard')
LOCKER_SOCKET = 'oh-no-parent-control-plasma-locker.socket'
LOCKER_ENDPOINT = Path('/run/oh-no-parent-control-plasma-locker.sock')
LOCKER_WORKERS = 'oh-no-parent-control-plasma-locker@*.service'
SYSTEMD = Path('/run/systemd/system')
SERVICE_POLICY = Path('/usr/sbin/policy-rc.d')
RUNTIME = Path('/run/oh-no-parent-control-plasma')
FENCE = RUNTIME / 'sddm-session-ready'
LOCKER_CONFIG = Path('/etc/xdg/kscreenlockerrc')
LOCKER_CONFIG_TARGET = RUNTIME / LOCKER_CONFIG.name
TMPFILES = '/usr/lib/tmpfiles.d/oh-no-parent-control-plasma.conf'
CHECK_MODULE = 'pam_oh_no_parent_control.so'
SDDM_SESSION_TEST = 'session [success=1 default=ignore] pam_succeed_if.so quiet service != sddm'
GREETER_SESSION_TEST = 'session [success=1 default=ignore] pam_succeed_if.so quiet service != sddm-greeter'
COMMON_STACKS = {'common-auth': 'auth', 'common-account': 'account', 'common-session': 'session',
                 'common-session-noninteractive': 'session', 'common-password': 'password'}


def owned(path, contents=None, *, mode=0o644, check=False):
    """Journal both possible hashes before replacement and erase the receipt last."""
    receipt = STATE_DIRECTORY / ('installed-plasma-' + path.name)
    saved = read(receipt, private=True, optional=True)
    hashes = saved[1].splitlines() if saved else []
    if saved and (not 1 <= len(hashes) <= 2 or any(not re.fullmatch(rb'[0-9a-f]{64}', value) for value in hashes)):
        raise ValueError(f'invalid Plasma integration ownership: {path.name}')
    installed = read(path, optional=True)
    old_hash = hashlib.sha256(installed[1]).hexdigest().encode() if installed else None
    if installed and (old_hash not in hashes or stat.S_IMODE(installed[0].st_mode) != mode):
        raise ValueError(f'preserving unowned or modified Plasma integration: {path.name}')
    if contents is None:
        if not check and saved:
            erase(path)
            erase(receipt)
        return bool(saved)
    new_hash = hashlib.sha256(contents).hexdigest().encode()
    if check:
        if old_hash != new_hash:
            raise ValueError(f'Plasma integration not installed: {path.name}')
        return
    if old_hash != new_hash:
        pending = [old_hash, new_hash] if old_hash else [new_hash]
        write(receipt, b'\n'.join(pending) + b'\n')
        write(path, contents, mode)
    if hashes != [new_hash]:
        write(receipt, new_hash + b'\n')


def pam_entries(name, kind):
    entries = []
    for line in logical_lines(read(PAM / name)[1].decode()):
        field, _, rest = line.partition(' ')
        if field in (kind, '-' + kind) or (field == '@include' and COMMON_STACKS.get(rest, kind) == kind):
            entries.append(line)
    return entries


def reaches(entries, target, *, native_expiry=False, exempt=None):
    """Reject a native early success or a jump across an owned boundary."""
    index = entries.index(target)
    for position, entry in enumerate(entries[:index]):
        if entry == exempt and position == index - 1:
            continue
        if native_expiry and entry.endswith(' pam_unix.so'):
            entry = entry.replace('new_authtok_reqd=done', '')
        if (entry.startswith('@include ') or re.search(r'\b(?:include|sufficient|reset)\b|=done\b', entry) or
                any(position + int(skip) >= index for skip in re.findall(r'=(\d+)\b', entry))):
            raise ValueError('effective SDDM PAM stack can skip the product check')
    return index


def verify_pam():
    try:
        for service in ('sddm', 'sddm-autologin', 'sddm-greeter'):
            reaches(pam_entries(service, 'account'), '@include common-account')
            reaches(pam_entries(service, 'session'), '@include common-session')
        reaches(pam_entries('sddm', 'auth'), '@include common-auth')
        reaches(pam_entries('sddm', 'password'), '@include common-password')

        auth = pam_entries('common-auth', 'auth')
        station = re.fullmatch(r'auth \[success=(\d+) ignore=ignore default=die\] '
                               rf'{re.escape(CHECK_MODULE)} sddm-station', auth[0])
        if station is None or auth[int(station[1]) + 1] != 'auth required pam_permit.so':
            raise ValueError('SDDM station authentication is not the first common PAM check')
        account = pam_entries('common-account', 'account')
        reaches(account, 'account required ' + CHECK_MODULE + ' kiosk', native_expiry=True)
        reaches(account, 'account [success=6 default=ignore] ' + CHECK_MODULE + ' locker-inner',
                native_expiry=True)

        session = pam_entries('common-session', 'session')
        systemd, = [i for i, row in enumerate(session) if ' pam_systemd.so' in row]
        desktop = reaches(session, 'session requisite ' + CHECK_MODULE + ' desktop', exempt=SDDM_SESSION_TEST)
        kiosk = reaches(session, 'session required ' + CHECK_MODULE + ' kiosk')
        if (desktop == 0 or session[desktop - 1] != SDDM_SESSION_TEST or
                not max(desktop, kiosk) < systemd or
                any(' pam_env.so' in row for row in session[:max(desktop, kiosk)])):
            raise ValueError('SDDM desktop and station checks must precede PAM session registration')
        observation = f'session optional pam_exec.so quiet quiet_log type=open_session {TIME_CHECK} --observe-sddm-greeter'
        observer = reaches(session, observation, exempt=GREETER_SESSION_TEST)
        if not systemd < observer or session[observer - 1] != GREETER_SESSION_TEST:
            raise ValueError('SDDM greeter observation must follow PAM session registration')

        password = pam_entries('common-password', 'password')
        renewal = password.index('password requisite ' + CHECK_MODULE + ' renew')
        if password[renewal - 3:renewal] != [
                'password [success=3 default=ignore] pam_succeed_if.so quiet service != sddm',
                'password [success=2 default=ignore] pam_succeed_if.so quiet user = oh-no-parent-control',
                'password [success=1 default=ignore] pam_succeed_if.so quiet user ingroup sudo']:
            raise ValueError('SDDM password renewal checks are out of order')
    except (IndexError, ValueError) as error:
        raise ValueError(f'SDDM PAM integration could not be verified: {error}') from error


def lockers():
    services = [service for service in LOCKER_SERVICES if read(VENDOR_PAM / service, optional=True)]
    if (services or os.path.lexists(PLASMA_SESSION)) and tuple(services) != LOCKER_SERVICES:
        raise ValueError('native Plasma locker PAM services are incomplete')
    if not services:
        return
    template = read(SHARE / 'pam/oh-no-parent-control-plasma-locker')[1]
    for service in services:
        yield PAM / service, template.replace(b'@NATIVE_SERVICE@', os.fsencode(VENDOR_PAM / service))


def locker_config(*, install=False, check=False):
    receipt = STATE_DIRECTORY / ('installed-plasma-' + LOCKER_CONFIG.name)
    saved = read(receipt, private=True, optional=True)
    expected = os.fsencode(LOCKER_CONFIG_TARGET) + b'\n'
    if saved and saved[1] != expected:
        raise ValueError('invalid Plasma locker configuration ownership')
    if install and not check and not os.path.lexists(LOCKER_CONFIG.parent):
        LOCKER_CONFIG.parent.mkdir(mode=0o755)
    with directory(LOCKER_CONFIG.parent) as parent:
        existing = os.path.lexists(LOCKER_CONFIG)
        matches = LOCKER_CONFIG.is_symlink() and os.readlink(LOCKER_CONFIG) == str(LOCKER_CONFIG_TARGET)
        if existing and (saved or install) and not matches:
            raise ValueError('preserving conflicting Plasma locker configuration')
        if check:
            if install and not matches:
                raise ValueError('Plasma locker configuration is unavailable')
            return
        if install and not existing:
            write(receipt, expected)
            os.symlink(LOCKER_CONFIG_TARGET, LOCKER_CONFIG.name, dir_fd=parent)
            os.fsync(parent)
        if not install and saved:
            if matches:
                os.unlink(LOCKER_CONFIG.name, dir_fd=parent)
                os.fsync(parent)
            erase(receipt)


def verify_stock_session():
    if not os.access(NATIVE_SESSION, os.X_OK) or not read(NATIVE_SESSION)[0].st_mode & 0o111:
        raise ValueError('Ubuntu SDDM Wayland session command is unavailable')


def verify_socket():
    run(['/usr/bin/systemctl', 'is-enabled', '--quiet', LOCKER_SOCKET])
    if not SYSTEMD.is_dir():
        return
    try:
        run(['/usr/bin/systemctl', 'is-active', '--quiet', LOCKER_SOCKET])
    except subprocess.CalledProcessError:
        if os.access(SERVICE_POLICY, os.X_OK):
            try:
                run([str(SERVICE_POLICY), LOCKER_SOCKET, 'start'])
            except subprocess.CalledProcessError as policy:
                if policy.returncode == 101:
                    return
                raise
        raise
    info = LOCKER_ENDPOINT.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o666:
        raise ValueError('Plasma locker socket endpoint is unavailable')


def sddm_config(*, installed):
    """Extend only the selected Breeze theme, leaving other greeters alone."""
    action = '--verify-sddm-configuration' if installed else '--preflight-sddm-configuration'
    name = run([str(LOGIN_CHECK), action]).stdout.strip()
    contents = read(SHARE / CONFIG.name)[1]
    if name == 'ubuntu-theme':
        # Ubuntu's default is an alternatives link, not necessarily Breeze.
        if (THEMES / name).resolve() != THEMES / 'breeze':
            return contents
        name = 'breeze'
    if name:
        theme = '.oh-no-parent-control/' + name
        required = ('Main.qml', 'Login.qml', 'qmldir', 'metadata.desktop', 'theme.conf',
                    'base/Login.qml', 'base/Background.qml', 'base/KeyboardButton.qml', 'base/SessionButton.qml')
        if all((THEMES / theme / file).is_file() for file in required):
            contents += f'\n[Theme]\nCurrent={theme}\n'.encode()
    return contents


def verify():
    verify_pam()
    owned(LAUNCHER, read(LIFECYCLE / 'sddm-session')[1], mode=0o755, check=True)
    owned(CONFIG, sddm_config(installed=True), check=True)
    verify_stock_session()
    active_lockers = list(lockers())
    for path, contents in active_lockers:
        owned(path, contents, check=True)
    if active_lockers:
        locker_config(install=True, check=True)
        for name in ('oh-no-parent-control-plasma-locker-auth', 'oh-no-parent-control-plasma-locker-check'):
            if not read(LIBEXEC / name)[0].st_mode & 0o111:
                raise ValueError('Plasma locker executable is unavailable')
        verify_socket()


def activate():
    if not sddm_installed():
        remove()
        return
    verify_pam()
    verify_stock_session()
    if not CONFIG.parent.exists():
        CONFIG.parent.mkdir(mode=0o755)
    config = sddm_config(installed=False)
    active_lockers = list(lockers())
    for path, mode in ((CONFIG, 0o644), (LAUNCHER, 0o755), *((path, 0o644) for path, _ in active_lockers)):
        owned(path, mode=mode, check=True)
    run(['/usr/bin/systemd-tmpfiles', '--create', TMPFILES])
    for path, contents in active_lockers:
        owned(path, contents)
    if active_lockers:
        locker_config(install=True)
        run(['/usr/bin/systemctl', 'enable', LOCKER_SOCKET])
        if SYSTEMD.is_dir():
            run(['/usr/bin/deb-systemd-invoke', 'start', LOCKER_SOCKET])

    installed = read(CONFIG, optional=True)
    owned(LAUNCHER, read(LIFECYCLE / 'sddm-session')[1], mode=0o755)
    if not installed or installed[1] != config:
        # If configuration or publication is interrupted, deny passwordless
        # station auth until a retry has fenced every earlier helper.
        write(FENCE, b'pending\n')
    owned(CONFIG, config)
    fence = read(FENCE, private=True, optional=True)
    if fence and fence[1] == b'pending\n':
        write(FENCE, f'{time.clock_gettime_ns(time.CLOCK_BOOTTIME)}\n'.encode())
    if SYSTEMD.is_dir():
        run(['/usr/bin/busctl', '--system', 'call', 'org.freedesktop.DBus',
             '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ReloadConfig'])
    verify()


def verify_removal():
    """Preflight every recorded file before the native package can erase it."""
    if os.path.lexists(STATE_DIRECTORY / ('installed-plasma-' + LOCKER_CONFIG.name)):
        locker_config(check=True)
    for path, mode in integrations():
        receipt = STATE_DIRECTORY / ('installed-plasma-' + path.name)
        if os.path.lexists(receipt):
            owned(path, mode=mode, check=True)


def integrations():
    return ((CONFIG, 0o644), (LAUNCHER, 0o755), *((PAM / service, 0o644) for service in LOCKER_SERVICES))


def remove():
    verify_removal()
    config_receipt = STATE_DIRECTORY / ('installed-plasma-' + LOCKER_CONFIG.name)
    if os.path.lexists(config_receipt):
        locker_config()
    if any(os.path.lexists(STATE_DIRECTORY / ('installed-plasma-' + service)) for service in LOCKER_SERVICES):
        if SYSTEMD.is_dir():
            run(['/usr/bin/systemctl', 'stop', LOCKER_SOCKET, LOCKER_WORKERS])
        run(['/usr/bin/systemctl', 'disable', LOCKER_SOCKET])
    if RUNTIME.exists() and SYSTEMD.is_dir():
        import sys
        sys.path.extend(('/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker'))
        from gi.repository import Gio, GLib
        from oh_no_parent_control.plasma_policy import PlasmaPolicy

        try:
            PlasmaPolicy(Gio.bus_get_sync(Gio.BusType.SYSTEM, None)).remove()
        except (RuntimeError, GLib.Error) as error:
            raise ValueError('Plasma system-bus policy could not be removed') from error
    for path, mode in integrations():
        receipt = STATE_DIRECTORY / ('installed-plasma-' + path.name)
        if os.path.lexists(receipt):
            owned(path, mode=mode)
    erase(FENCE)
