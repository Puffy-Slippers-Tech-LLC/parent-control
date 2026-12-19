"""Configure the Ubuntu SDDM and Plasma integrations under package ownership."""

import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from distro_pam import (CHECK_MODULE, LOCKER_SERVICES, LOGIN_CHECK, TIME_CHECK, check_autologin_tail,
                        logical_lines, reaches, run, sddm_installed, time_policy, verify_session)
from lifecycle_migration import GROUP, STATE_DIRECTORY, erase, read, write


PAM = Path('/etc/pam.d')
VENDOR_PAM = Path('/usr/lib/pam.d')
NATIVE_PAM = Path('/etc/oh-no-parent-control')
SHARE = Path('/usr/share/oh-no-parent-control')
LIFECYCLE = Path('/usr/lib/oh-no-parent-control/lifecycle')
LIBEXEC = Path('/usr/libexec')
LAUNCHER = LIBEXEC / 'oh-no-parent-control-sddm-session'
CONFIG = Path('/etc/sddm.conf.d/90-oh-no-parent-control.conf')
THEMES = Path('/usr/share/sddm/themes')
NATIVE_SESSION = Path('/etc/sddm/wayland-session')
PLASMA_SESSION = Path('/usr/share/wayland-sessions/plasma.desktop')
LOCKER_SOCKET = 'oh-no-parent-control-plasma-locker.socket'
LOCKER_ENDPOINT = Path('/run/oh-no-parent-control-plasma-locker.sock')
LOCKER_WORKERS = 'oh-no-parent-control-plasma-locker@*.service'
SYSTEMD = Path('/run/systemd/system')
SERVICE_POLICY = Path('/usr/sbin/policy-rc.d')
RUNTIME = Path('/run/oh-no-parent-control-plasma')
FENCE = RUNTIME / 'sddm-session-ready'
PLASMA_ENV = Path('/etc/xdg/plasma-workspace/env')
ENV_SCRIPTS = ('00-oh-no-parent-control.sh', 'zz-oh-no-parent-control.sh')
TMPFILES = '/usr/lib/tmpfiles.d/oh-no-parent-control-plasma.conf'
GREETER_SESSION_TEST = 'session [success=1 default=ignore] pam_succeed_if.so quiet service != sddm-greeter'
COMMON_STACKS = {'common-auth': 'auth', 'common-account': 'account', 'common-session': 'session',
                 'common-session-noninteractive': 'session', 'common-password': 'password'}


def receipt_for(path):
    return STATE_DIRECTORY / ('installed-plasma-' + path.name)


def owned(path, contents=None, *, mode=0o644, check=False, original=None):
    """Journal both possible hashes before replacement and erase the receipt last."""
    receipt = receipt_for(path)
    saved = read(receipt, private=True, optional=True)
    hashes = saved[1].splitlines() if saved else []
    if saved and (not 1 <= len(hashes) <= 2 or any(not re.fullmatch(rb'[0-9a-f]{64}', value) for value in hashes)):
        raise ValueError(f'invalid Plasma integration ownership: {path.name}')
    installed = read(path, optional=True)
    old_hash = hashlib.sha256(installed[1]).hexdigest().encode() if installed else None
    if installed and ((old_hash not in hashes and installed[1] != original) or
                      stat.S_IMODE(installed[0].st_mode) != mode or
                      (path.parent in (PAM, NATIVE_PAM) and (installed[0].st_gid != GROUP or installed[2]))):
        raise ValueError(f'preserving unowned or modified Plasma integration: {path.name}')
    if contents is None:
        if not check and saved:
            if original is None:
                erase(path)
            elif not installed or installed[1] != original:
                write(path, original, mode)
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


def locker_original(path, backup, conffiles):
    """Accept a pristine distro file or the verified copy behind our wrapper."""
    recorded = owned(backup, check=True)
    if path not in conffiles:
        # A retired conffile must never shadow new vendor rules on removal.
        return None

    # dpkg records MD5 for conffiles. Our own receipts always use SHA-256.
    def pristine(file):
        return file and hashlib.md5(file[1], usedforsecurity=False).hexdigest() == conffiles[path]

    current = read(path, optional=True)
    if pristine(current):
        return current[1]
    if recorded:
        saved = read(backup, optional=True)
        if pristine(saved):
            return saved[1]
    # dpkg can keep our wrapper and leave the new native service alongside it.
    if os.path.lexists(receipt_for(path)):
        candidate = read(path.with_suffix('.dpkg-dist'), optional=True)
        if (pristine(candidate) and stat.S_IMODE(candidate[0].st_mode) == 0o644 and
                candidate[0].st_gid == GROUP and not candidate[2]):
            return candidate[1]
    raise ValueError(f'preserving modified or missing Plasma PAM conffile: {path.name}')


def native_rules(service):
    """The rules PAM reads for this service when /etc/pam.d has no copy."""
    for path in (VENDOR_PAM / service, PAM / 'other', VENDOR_PAM / 'other'):
        if read(path, optional=True):
            return path
    raise ValueError(f'native PAM rules are unavailable: {service}')


def locker_integrations(*, refresh=False):
    # An unwrapped service reaching common-auth refuses limited unlock.
    # Wrap every factor so it can complete the protected conversation.
    services = LOCKER_SERVICES
    if refresh:
        # A dpkg trigger never enrolls a desktop or touches the SDDM setup.
        services = [name for name in services if os.path.lexists(receipt_for(PAM / name))]
        if not services:
            return
    elif not any(os.path.lexists(path) for path in (PLASMA_SESSION, VENDOR_PAM / 'kde', PAM / 'kde')):
        return
    template = read(SHARE / 'pam/oh-no-parent-control-plasma-locker')[1]
    conffiles = locker_conffiles()
    for service in services:
        path = PAM / service
        backup = NATIVE_PAM / ('pam-' + service)
        original = locker_original(path, backup, conffiles)
        if original is not None:
            # Publish the readable substack before atomically replacing the service.
            yield backup, original, None
        native = backup if original is not None else native_rules(service)
        yield path, template.replace(b'@NATIVE_SERVICE@', os.fsencode(native)), original
        if original is None and os.path.lexists(receipt_for(backup)):
            # Switch the wrapper first, then retire the superseded copy.
            yield backup, None, None
    if refresh:
        return
    for name in ENV_SCRIPTS:
        yield PLASMA_ENV / name, read(SHARE / 'plasma-env' / name)[1], None


def prepare_lockers(*, refresh=False):
    files = list(locker_integrations(refresh=refresh))
    for path, _, original in files:
        owned(path, check=True, original=original)
    return files


def refresh_lockers():
    for path, contents, original in prepare_lockers(refresh=True):
        owned(path, contents, original=original)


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
    active_lockers = list(locker_integrations())
    for path, contents, original in active_lockers:
        owned(path, contents, check=True, original=original)
    if active_lockers:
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
    active_lockers = prepare_lockers()
    owned(CONFIG, check=True)
    owned(LAUNCHER, mode=0o755, check=True)
    run(['/usr/bin/systemd-tmpfiles', '--create', TMPFILES])
    if active_lockers:
        PLASMA_ENV.mkdir(mode=0o755, parents=True, exist_ok=True)
        for path, contents, original in active_lockers:
            owned(path, contents, original=original)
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


def removal_files():
    """Restore each native service before retiring its readable copy."""
    for path in (CONFIG, LAUNCHER, *(PLASMA_ENV / name for name in ENV_SCRIPTS)):
        if os.path.lexists(receipt_for(path)):
            yield path, 0o755 if path == LAUNCHER else 0o644, None
    conffiles = None
    for service in LOCKER_SERVICES:
        path = PAM / service
        backup = NATIVE_PAM / ('pam-' + service)
        wrapper = os.path.lexists(receipt_for(path))
        copy = os.path.lexists(receipt_for(backup))
        if not wrapper and not copy:
            continue
        if conffiles is None:
            conffiles = locker_conffiles()
        if wrapper:
            yield path, 0o644, locker_original(path, backup, conffiles)
        else:
            # Removal may have already restored the conffile or erased a
            # retired wrapper. Never drop the only copy behind a live hook.
            current = read(path, optional=True)
            if (not current and path in conffiles) or (current and os.fsencode(backup) in current[1]):
                raise ValueError(f'missing Plasma integration ownership: {service}')
        if copy:
            yield backup, 0o644, None


def verify_removal():
    """Preflight every recorded file before the native package can erase it."""
    files = list(removal_files())
    for path, mode, original in files:
        owned(path, mode=mode, check=True, original=original)
    return files


def remove():
    files = verify_removal()
    if any(path.parent == PAM for path, _, _ in files):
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
    for path, mode, original in files:
        owned(path, mode=mode, original=original)
    erase(FENCE)
