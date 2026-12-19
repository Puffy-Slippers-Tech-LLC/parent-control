"""Supply Ubuntu's native SDDM and KScreenLocker configuration."""

import hashlib
from functools import partial
import os
from pathlib import Path
import re
import subprocess
import time

from distro_pam import (CHECK_MODULE, LOGIN_CHECK, PAM, TIME_CHECK, check_autologin_tail,
                        logical_lines, reaches, run, sddm_installed, time_policy, verify_session)
from lifecycle_migration import erase, read, write
import plasma


LIFECYCLE = Path('/usr/lib/oh-no-parent-control/lifecycle')
LAUNCHER = Path('/usr/libexec/oh-no-parent-control-sddm-session')
CONFIG = Path('/etc/sddm.conf.d/90-oh-no-parent-control.conf')
THEMES = Path('/usr/share/sddm/themes')
NATIVE_SESSION = Path('/etc/sddm/wayland-session')
SERVICE_POLICY = Path('/usr/sbin/policy-rc.d')
FENCE = plasma.RUNTIME / 'sddm-session-ready'
GREETER_SESSION_TEST = 'session [success=1 default=ignore] pam_succeed_if.so quiet service != sddm-greeter'
COMMON_STACKS = {'common-auth': 'auth', 'common-account': 'account', 'common-session': 'session',
                 'common-session-noninteractive': 'session', 'common-password': 'password'}


def pam_entries(name, kind):
    entries = []
    for line in logical_lines(read(PAM / name)[1].decode()):
        field, _, rest = line.partition(' ')
        # @include imports every management type. Check each common file's
        # contents before relying on its name to classify service includes.
        if name in COMMON_STACKS and field.removeprefix('-') != COMMON_STACKS[name]:
            raise ValueError(f'unexpected PAM rule in {name}')
        if field in (kind, '-' + kind) or (field == '@include' and COMMON_STACKS.get(rest, kind) == kind):
            entries.append(line)
    return entries


def verify_account(account):
    # A required failure can be remembered until after retained entry. Verify
    # the native decision as a unit, including the Unix success jump over deny.
    primary = [f'account requisite {CHECK_MODULE} reset',
               'account [success=1 new_authtok_reqd=done default=ignore] pam_unix.so',
               'account requisite pam_deny.so',
               'account required pam_permit.so']
    if account[:len(primary)] != primary:
        raise ValueError('unverified native SDDM account policy')
    # pam-auth-update can order the two equal-priority profiles either way.
    station = f'account required {CHECK_MODULE} kiosk'
    policy = time_policy('ubuntu')['account']
    additional = account[len(primary):]
    if additional[:len(policy) + 1] not in ([station, *policy], [*policy, station]):
        raise ValueError('unverified SDDM account checks')
    # Even optional and sufficient modules can request password renewal.
    # The native local-user shortcut only tests local account membership.
    if additional[len(policy) + 1:] not in ([], ['account sufficient pam_localuser.so']):
        raise ValueError('unverified native denial after the SDDM account decision')


def verify_pam():
    try:
        session = pam_entries('common-session', 'session')
        systemd = verify_session(session, registration=True)
        verify_session(pam_entries('common-session-noninteractive', 'session'))
        for service in ('sddm', 'sddm-autologin', 'sddm-greeter'):
            account = pam_entries(service, 'account')
            boundary = reaches(account, '@include common-account')
            if service == 'sddm' and (boundary or len(account) != 1):
                raise ValueError('SDDM account validation must use only common-account')
            if service == 'sddm-autologin':
                check_autologin_tail(account[boundary + 1:], service)
            outer = pam_entries(service, 'session')
            boundary = reaches(outer, '@include common-session')
            verify_session(outer[:boundary] + session + outer[boundary + 1:])
        reaches(pam_entries('sddm', 'auth'), '@include common-auth')
        reaches(pam_entries('sddm', 'password'), '@include common-password')

        auth = pam_entries('common-auth', 'auth')
        station = re.fullmatch(r'auth \[success=(\d+) ignore=ignore default=die\] '
                               rf'{re.escape(CHECK_MODULE)} sddm-station', auth[0])
        if station is None or auth[int(station[1]) + 1] != 'auth required pam_permit.so':
            raise ValueError('SDDM station authentication is not the first common PAM check')
        verify_account(pam_entries('common-account', 'account'))

        observation = f'session optional pam_exec.so quiet quiet_log type=open_session {TIME_CHECK} --observe-greeter'
        observer = reaches(session, observation, exempt=GREETER_SESSION_TEST)
        if not systemd < observer or session[observer - 1] != GREETER_SESSION_TEST:
            raise ValueError('SDDM greeter observation must follow PAM session registration')

        password = pam_entries('common-password', 'password')
        renewal = ['password [success=3 default=ignore] pam_succeed_if.so quiet service != sddm',
                   'password [success=2 default=ignore] pam_succeed_if.so quiet user = oh-no-parent-control',
                   'password [success=1 default=ignore] pam_succeed_if.so quiet user ingroup sudo',
                   f'password requisite {CHECK_MODULE} renew']
        start = reaches(password, renewal[0])
        if password[start:start + len(renewal)] != renewal:
            raise ValueError('SDDM password renewal checks are out of order')
    except (IndexError, ValueError) as error:
        raise ValueError(f'SDDM PAM integration could not be verified: {error}') from error


def locker_conffiles():
    """Only current dpkg conffiles from KScreenLocker, independent of its ABI."""
    fields = '--showformat=${source:Package}\\n${Conffiles}\\n'
    try:
        rows = run(['/usr/bin/dpkg-query', '--show', fields, '*kscreenlocker*']).stdout.splitlines()
    except subprocess.CalledProcessError as error:
        if error.returncode == 1:  # No matches, e.g. after removing Plasma.
            return {}
        raise
    result = {}
    locker = False
    for row in rows:
        if not row.startswith(' '):
            locker = row == 'kscreenlocker'
        elif locker:
            entry = row.split()
            if len(entry) == 2:  # Exclude obsolete conffiles.
                result[Path(entry[0])] = entry[1]
    return result


def locker_sources():
    def matches(checksum, contents):
        return hashlib.md5(contents, usedforsecurity=False).hexdigest() == checksum

    # dpkg can keep our wrapper and leave the new native rules alongside it.
    return {path: (partial(matches, checksum), path.with_suffix('.dpkg-dist'))
            for path, checksum in locker_conffiles().items()}


def refresh_lockers():
    plasma.refresh_lockers(locker_sources)


def verify_stock_session():
    if not os.access(NATIVE_SESSION, os.X_OK) or not read(NATIVE_SESSION)[0].st_mode & 0o111:
        raise ValueError('Ubuntu SDDM Wayland session command is unavailable')


def start_socket(unit):
    run(['/usr/bin/deb-systemd-invoke', 'start', unit])


def start_deferred(unit):
    if os.access(SERVICE_POLICY, os.X_OK):
        try:
            run([str(SERVICE_POLICY), unit, 'start'])
        except subprocess.CalledProcessError as policy:
            if policy.returncode == 101:
                return True
            raise
    return False


def sddm_config(*, installed):
    """Extend only the selected Breeze theme, leaving other greeters alone."""
    action = '--verify-sddm-configuration' if installed else '--preflight-sddm-configuration'
    name = run([str(LOGIN_CHECK), action]).stdout.strip()
    contents = read(plasma.SHARE / CONFIG.name)[1]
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


def verify_manager_files():
    plasma.owned(LAUNCHER, read(LIFECYCLE / 'sddm-session')[1], mode=0o755, check=True)
    plasma.owned(CONFIG, sddm_config(installed=True), check=True)


def verify():
    verify_pam()
    verify_stock_session()
    verify_manager_files()
    plasma.verify('sddm', locker_sources, start_deferred)


def activate():
    if not sddm_installed():
        remove()
        return
    verify_pam()
    verify_stock_session()
    if not CONFIG.parent.exists():
        CONFIG.parent.mkdir(mode=0o755)
    config = sddm_config(installed=False)
    plasma.owned(CONFIG, check=True)
    plasma.owned(LAUNCHER, mode=0o755, check=True)
    with plasma.activation('sddm', locker_sources, start_socket, start_deferred):
        installed = read(CONFIG, optional=True)
        plasma.owned(LAUNCHER, read(LIFECYCLE / 'sddm-session')[1], mode=0o755)
        if not installed or installed[1] != config:
            # If configuration or publication is interrupted, deny passwordless
            # station auth until a retry has fenced every earlier helper.
            write(FENCE, b'pending\n')
        plasma.owned(CONFIG, config)
        fence = read(FENCE, private=True, optional=True)
        if fence and fence[1] == b'pending\n':
            write(FENCE, f'{time.clock_gettime_ns(time.CLOCK_BOOTTIME)}\n'.encode())
        verify_manager_files()


def verify_removal():
    """Preflight every recorded file before the native package can erase it."""
    manager_files = [(path, mode) for path, mode in ((CONFIG, 0o644), (LAUNCHER, 0o755))
                     if os.path.lexists(plasma.receipt_for(path))]
    for path, mode in manager_files:
        plasma.owned(path, mode=mode, check=True)
    return manager_files, plasma.verify_removal('sddm', locker_sources)


def remove():
    manager_files, files = verify_removal()
    plasma.remove('sddm', files)
    for path, mode in manager_files:
        plasma.owned(path, mode=mode)
    # An absent fence admits helpers from this boot. Preserve the cutoff
    # if an interrupted removal leaves the station configuration in place.
    erase(FENCE)
