"""Configure and retire the shared Plasma desktop protection."""

from configparser import ConfigParser, Error as ConfigError
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess

from distro_pam import LOCKER_SERVICES, PAM, PLASMA_RECEIPT_PREFIX, VENDOR_PAM, run, verify_searchable_pam_directory
import lifecycle_migration as lifecycle
from lifecycle_migration import GROUP, STATE_DIRECTORY, erase, read, write


NATIVE_PAM = Path('/etc/oh-no-parent-control')
SHARE = Path('/usr/share/oh-no-parent-control')
LIBEXEC = Path('/usr/libexec')
PLASMA_SESSION = Path('/usr/share/wayland-sessions/plasma.desktop')
PLASMA_COMMAND = Path('/usr/bin/startplasma-wayland')
LOCKER_SOCKET = 'oh-no-parent-control-plasma-locker.socket'
LOCKER_ENDPOINT = Path('/run/oh-no-parent-control-plasma-locker.sock')
LOCKER_WORKERS = 'oh-no-parent-control-plasma-locker@*.service'
SYSTEMD = Path('/run/systemd/system')
RUNTIME = Path('/run/oh-no-parent-control-plasma')
PLASMA_ENV = Path('/etc/xdg/plasma-workspace/env')
EARLY_ENV = '00-oh-no-parent-control.sh'
FINAL_ENV = 'zz-oh-no-parent-control.sh'
SUSPENSION_CONTENTS = b'oh-no-parent-control:plasmalogin-admission-suspended:v1\n'
TMPFILES = '/usr/lib/tmpfiles.d/oh-no-parent-control-plasma.conf'
NATIVE_SHELL = '/usr/sbin/nologin'
STATION_SHELL = '/usr/libexec/oh-no-parent-control-nologin'


def receipt_for(path):
    return STATE_DIRECTORY / (PLASMA_RECEIPT_PREFIX + path.name)


def standard_pam_file(value):
    # SELinux supplies its system label independently of the file's contents.
    return (stat.S_IMODE(value[0].st_mode) == 0o644 and value[0].st_gid == GROUP and
            not value[2].keys() - {'security.selinux'})


def owned_hashes(path):
    saved = read(receipt_for(path), private=True, optional=True)
    hashes = saved[1].splitlines() if saved else []
    if saved and (not 1 <= len(hashes) <= 2 or any(not re.fullmatch(rb'[0-9a-f]{64}', value) for value in hashes)):
        raise ValueError(f'invalid Plasma integration ownership: {path.name}')
    return hashes


def owned(path, contents=None, *, mode=0o644, check=False, original=None):
    """Journal both possible hashes before replacement and erase the receipt last."""
    receipt = receipt_for(path)
    hashes = owned_hashes(path)
    installed = read(path, optional=True)
    old_hash = hashlib.sha256(installed[1]).hexdigest().encode() if installed else None
    if installed and ((old_hash not in hashes and installed[1] != original) or
                      stat.S_IMODE(installed[0].st_mode) != mode or
                      (path.parent in (PAM, NATIVE_PAM) and not standard_pam_file(installed))):
        raise ValueError(f'preserving unowned or modified Plasma integration: {path.name}')
    if contents is None:
        if not check and hashes:
            if original is None:
                erase(path)
            elif not installed or installed[1] != original:
                write(path, original, mode)
            erase(receipt)
        return bool(hashes)
    new_hash = hashlib.sha256(contents).hexdigest().encode()
    if check:
        if old_hash != new_hash:
            raise ValueError(f'Plasma integration not installed: {path.name}')
        return
    if old_hash != new_hash:
        # A vendor replacement is justified by its current package digest,
        # and must never acquire ownership from the wrapper receipt.
        pending = [old_hash, new_hash] if old_hash in hashes else [new_hash]
        write(receipt, b'\n'.join(pending) + b'\n')
        write(path, contents, mode)
    if hashes != [new_hash]:
        write(receipt, new_hash + b'\n')


def final_env(manager):
    return PLASMA_ENV / f'zz-oh-no-parent-control-{manager}.sh'


def admission_suspension(manager):
    return final_env(manager).with_suffix('.disabled')


def verify_admission_suspension(path):
    current = read(path, private=True, optional=True)
    if current is not None and current[1] != SUSPENSION_CONTENTS:
        raise ValueError(f'preserving unowned or modified Plasma admission suspension: {path.name}')
    return current is not None


def suspend_admission(path):
    # The single atomic write both records ownership and blocks entry.
    if not verify_admission_suspension(path):
        write(path, SUSPENSION_CONTENTS, 0o600)


def resume_admission(path):
    if verify_admission_suspension(path):
        erase(path)


def station_shell(*, enabled, check=False):
    """Publish the link before assigning it and retire it after restoring NSS."""
    link = lifecycle.ROOT / STATION_SHELL.lstrip('/')
    receipt = receipt_for(link)
    saved = read(receipt, private=True, optional=True)
    if not enabled and saved is None:
        return
    identity = lifecycle.uid()
    claim = f'{identity}\n'.encode()
    if saved is not None and saved[1] != claim:
        raise ValueError('changed kiosk shell ownership')
    try:
        pwd.getpwnam(lifecycle.USER)
    except KeyError:
        lifecycle.account(identity, absent=True)
        if enabled:
            raise ValueError('kiosk account does not exist')
        user = None
    else:
        user = lifecycle.account(identity, unique=True)
        if user.pw_shell not in (NATIVE_SHELL, STATION_SHELL):
            raise ValueError('changed kiosk login shell')

    with lifecycle.directory(link.parent) as parent:
        try:
            installed = os.stat(link.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            installed = None
        if installed is not None and (
                saved is None or not stat.S_ISLNK(installed.st_mode) or
                installed.st_uid != lifecycle.OWNER or installed.st_gid != GROUP or
                installed.st_nlink != 1 or os.readlink(link.name, dir_fd=parent) != NATIVE_SHELL):
            raise ValueError('preserving an unowned or changed kiosk shell link')
        if user is not None:
            native = (lifecycle.ROOT / NATIVE_SHELL.lstrip('/')).stat()
            if (not stat.S_ISREG(native.st_mode) or native.st_uid != lifecycle.OWNER or
                    native.st_mode & 0o022 or not native.st_mode & 0o111):
                raise ValueError('unsafe native kiosk login shell')
        if enabled:
            shells = read(lifecycle.ROOT / 'etc/shells', optional=True)
            if shells and any(line.partition(b'#')[0].strip() == os.fsencode(STATION_SHELL)
                              for line in shells[1].splitlines()):
                raise ValueError('kiosk login shell is listed in /etc/shells')
            if installed is not None and user.pw_shell == STATION_SHELL:
                return
            if check:
                raise ValueError('kiosk login shell was not configured')
        if check:
            return
        if user is not None:
            lifecycle.quarantined(identity)

        if enabled:
            if installed is None:
                if saved is None:
                    write(receipt, claim)
                os.symlink(NATIVE_SHELL, link.name, dir_fd=parent)
            os.fsync(parent)

        expected = STATION_SHELL if enabled else NATIVE_SHELL
        if user is not None and user.pw_shell != expected:
            lifecycle.run(['usermod', '--shell', expected, lifecycle.USER])
            if lifecycle.account(identity, unique=True).pw_shell != expected:
                raise ValueError('kiosk login shell change failed verification')
        if not enabled:
            if installed is not None:
                current = os.stat(link.name, dir_fd=parent, follow_symlinks=False)
                if (current.st_dev, current.st_ino) != (installed.st_dev, installed.st_ino):
                    raise ValueError('replaced kiosk shell link')
                os.unlink(link.name, dir_fd=parent)
            os.fsync(parent)
            erase(receipt)


def usable_session():
    entry = read(PLASMA_SESSION, optional=True)
    if not entry or not PLASMA_COMMAND.is_file() or not os.access(PLASMA_COMMAND, os.X_OK):
        return False
    desktop = ConfigParser(interpolation=None)
    desktop.optionxform = str
    try:
        desktop.read_string(entry[1].decode())
        command = desktop.get('Desktop Entry', 'Exec', fallback='')
    except (ConfigError, ValueError):
        return False
    return bool(command) and desktop.get('Desktop Entry', 'Hidden', fallback='false') != 'true'


def setup_needed(manager, pair_installed):
    """Whether a usable Plasma pair arrived after the last product configuration.

    Package triggers ask this when another package changes the native files.
    SDDM's theme can be configured before Plasma arrives. Only the final
    environment script and its receipt mark desktop activation. A missing
    owned script needs repair, not a new setup. Interrupted configuration
    keeps its migration guard until the package manager retries it.
    """
    marker = final_env(manager)
    return (not os.path.lexists(marker) and not os.path.lexists(receipt_for(marker))
            and not os.path.lexists(STATE_DIRECTORY / 'migration-in-progress')
            and usable_session() and pair_installed())


def locker_original(path, backup, source):
    """Accept a native file verified by the adapter, or its preserved copy."""
    recorded = owned(backup, check=True)
    if source is None:
        # A retired conffile must never shadow new vendor rules on removal.
        return None
    matches, update = source
    for candidate in (path, backup) if recorded else (path,):
        current = read(candidate, optional=True)
        if current and matches(current[1]):
            return current[1]
    if update is not None and os.path.lexists(receipt_for(path)):
        candidate = read(update, optional=True)
        if candidate and matches(candidate[1]) and standard_pam_file(candidate):
            return candidate[1]
    raise ValueError(f'preserving modified or missing Plasma PAM conffile: {path.name}')


def vendor_rules(service):
    """The rules PAM reads for this service when /etc/pam.d has no copy."""
    readable = stat.S_IRGRP | stat.S_IROTH
    for path in (VENDOR_PAM / service, PAM / 'other', VENDOR_PAM / 'other'):
        candidate = read(path, optional=True)
        if candidate is None:
            continue
        info, _, attributes = candidate
        if info.st_mode & readable != readable or 'system.posix_acl_access' in attributes:
            raise ValueError(f'native PAM rules are not readable to users: {path}')
        return path
    raise ValueError(f'native PAM rules are unavailable: {service}')


def verify_pam_search_path(directory, *, publishing=False):
    """Check the ancestors a locker must traverse as the authenticating user."""
    directory.relative_to(lifecycle.ROOT)
    for current in (directory, *directory.parents):
        if current == lifecycle.ROOT:
            break
        verify_searchable_pam_directory(current, publishing=publishing and current == directory)


def locker_files(native_sources, *, refresh=False, vendor_source=None):
    # Wrap every factor so a limited unlock can complete its native conversation.
    services = LOCKER_SERVICES
    if refresh:
        services = [name for name in services if os.path.lexists(receipt_for(PAM / name))]
        if not services:
            return
    verify_pam_search_path(PAM, publishing=True)
    template = read(SHARE / 'pam/oh-no-parent-control-plasma-locker')[1]
    sources = native_sources()
    for service in services:
        path = PAM / service
        backup = NATIVE_PAM / ('pam-' + service)
        original = locker_original(path, backup, sources.get(path))
        if original is not None:
            # Publish the readable substack before atomically replacing the service.
            verify_pam_search_path(NATIVE_PAM, publishing=True)
            yield backup, original, None
            native = backup
        else:
            native = (vendor_source or vendor_rules)(service)
            verify_pam_search_path(native.parent)
        yield path, template.replace(b'@NATIVE_SERVICE@', os.fsencode(native)), original
        if original is None and os.path.lexists(receipt_for(backup)):
            # Switch the wrapper first, then retire the superseded copy.
            yield backup, None, None


def prepare_lockers(native_sources, *, refresh=False, vendor_source=None):
    files = list(locker_files(native_sources, refresh=refresh, vendor_source=vendor_source))
    for path, _, original in files:
        owned(path, check=True, original=original)
    return files


def live_systemd(*, required=False):
    if SYSTEMD.is_dir():
        return True
    if required:
        raise ValueError('Plasma Login Manager requires a running systemd')
    return False


def verify_socket(start_deferred=None, *, require_live=False):
    online = live_systemd(required=require_live)
    run(['/usr/bin/systemctl', 'is-enabled', '--quiet', LOCKER_SOCKET])
    if not online:
        return
    try:
        run(['/usr/bin/systemctl', 'is-active', '--quiet', LOCKER_SOCKET])
    except subprocess.CalledProcessError:
        if not require_live and start_deferred is not None and start_deferred(LOCKER_SOCKET):
            return
        raise
    info = LOCKER_ENDPOINT.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o666:
        raise ValueError('Plasma locker socket endpoint is unavailable')


def verify_lockers(files, start_deferred, *, require_live=False):
    for path, contents, original in files:
        recorded = owned(path, contents, check=True, original=original)
        if contents is None and recorded:
            raise ValueError(f'Plasma integration was not retired: {path.name}')
    for name in ('oh-no-parent-control-plasma-locker-auth', 'oh-no-parent-control-plasma-locker-check'):
        if not read(LIBEXEC / name)[0].st_mode & 0o111:
            raise ValueError('Plasma locker executable is unavailable')
    verify_socket(start_deferred, require_live=require_live)


def reload_bus(*, require_live=False):
    if live_systemd(required=require_live):
        run(['/usr/bin/busctl', '--system', 'call', 'org.freedesktop.DBus',
             '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ReloadConfig'])


def create_runtime():
    run(['/usr/bin/systemd-tmpfiles', '--create', TMPFILES])


def verify(manager, native_sources, start_deferred=None, *, vendor_source=None):
    marker = final_env(manager)
    if not usable_session():
        if os.path.lexists(marker) or (manager == 'plasmalogin' and os.path.lexists(receipt_for(Path(STATION_SHELL)))):
            raise ValueError('Plasma integration is installed without a usable Plasma session')
        return
    verify_lockers(locker_files(native_sources, vendor_source=vendor_source), start_deferred,
                   require_live=manager == 'plasmalogin')
    owned(PLASMA_ENV / EARLY_ENV, read(SHARE / 'plasma-env' / EARLY_ENV)[1], check=True)
    owned(marker, read(SHARE / 'plasma-env' / FINAL_ENV)[1], check=True)
    if manager == 'plasmalogin':
        station_shell(enabled=True, check=True)


@contextmanager
def activation(manager, native_sources, start_socket, start_deferred=None, *, vendor_source=None,
               prepare_runtime=create_runtime):
    """Prepare shared hooks. The Plasma Login Manager adapter holds the lifecycle barriers."""
    marker = final_env(manager)
    owned(marker, check=True)
    suspension = admission_suspension(manager) if manager == 'plasmalogin' else None
    if suspension is not None:
        verify_admission_suspension(suspension)
    if not usable_session():
        if manager == 'plasmalogin':
            raise ValueError('Plasma Wayland session disappeared during activation')
        files = verify_removal(manager, native_sources, vendor_source=vendor_source)
        if files:
            remove(manager, files)
        prepare_runtime()
        yield
        reload_bus()
        return

    require_live = manager == 'plasmalogin'
    online = live_systemd(required=require_live)
    early = PLASMA_ENV / EARLY_ENV
    legacy = PLASMA_ENV / FINAL_ENV
    owned(early, check=True)
    if os.path.lexists(receipt_for(legacy)):
        owned(legacy, check=True)
    lockers = prepare_lockers(native_sources, vendor_source=vendor_source)
    early_contents = read(SHARE / 'plasma-env' / EARLY_ENV)[1]
    final_contents = read(SHARE / 'plasma-env' / FINAL_ENV)[1]

    # A failed reconfiguration must leave admission closed until a retry
    # has verified the protections again. Do this after ownership preflight.
    owned(marker)
    if os.path.lexists(receipt_for(legacy)):
        owned(legacy)
    prepare_runtime()
    PLASMA_ENV.mkdir(mode=0o755, parents=True, exist_ok=True)
    owned(early, early_contents)
    for path, contents, original in lockers:
        owned(path, contents, original=original)
    run(['/usr/bin/systemctl', 'enable', LOCKER_SOCKET])
    if online:
        start_socket(LOCKER_SOCKET)
    yield
    verify_lockers(lockers, start_deferred, require_live=require_live)
    owned(early, early_contents, check=True)
    reload_bus(require_live=require_live)
    if manager == 'plasmalogin':
        station_shell(enabled=True)
    owned(marker, final_contents)
    owned(marker, final_contents, check=True)
    if suspension is not None:
        resume_admission(suspension)


def refresh_lockers(native_sources):
    """Refresh existing wrappers through a native update without enrolling a desktop."""
    apply_lockers(prepare_lockers(native_sources, refresh=True))


def apply_lockers(files):
    """Apply a preflighted locker transaction in its readable-copy order."""
    for path, contents, original in files:
        owned(path, contents, original=original)
    for path, contents, original in files:
        owned(path, contents, check=True, original=original)


def removal_files(manager, native_sources, *, vendor_source=None):
    """Restore each native service before retiring its readable copy."""
    for path in (final_env(manager), PLASMA_ENV / EARLY_ENV, PLASMA_ENV / FINAL_ENV):
        if os.path.lexists(receipt_for(path)):
            yield path, None
    sources = None
    for service in LOCKER_SERVICES:
        path = PAM / service
        backup = NATIVE_PAM / ('pam-' + service)
        wrapper = os.path.lexists(receipt_for(path))
        copy = os.path.lexists(receipt_for(backup))
        if not wrapper and not copy:
            continue
        verify_pam_search_path(PAM, publishing=wrapper)
        if sources is None:
            sources = native_sources()
        source = sources.get(path)
        if wrapper:
            original = locker_original(path, backup, source)
            if original is None:
                native = (vendor_source or vendor_rules)(service)
                verify_pam_search_path(native.parent)
            yield path, original
        else:
            # Removal may already have restored the conffile or erased a
            # retired wrapper. Never drop the only copy behind a live hook.
            current = read(path, optional=True)
            if (not current and source is not None) or (current and os.fsencode(backup) in current[1]):
                raise ValueError(f'missing Plasma integration ownership: {service}')
            if not current:
                native = (vendor_source or vendor_rules)(service)
                verify_pam_search_path(native.parent)
        if copy:
            yield backup, None


def verify_removal(manager, native_sources, *, vendor_source=None):
    if manager == 'plasmalogin':
        owned(final_env(manager), check=True)
        verify_admission_suspension(admission_suspension(manager))
        station_shell(enabled=False, check=True)
    files = list(removal_files(manager, native_sources, vendor_source=vendor_source))
    for path, original in files:
        owned(path, check=True, original=original)
    return files


def runtime_policy():
    import sys
    sys.path.extend(('/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker'))
    from oh_no_parent_control import plasma_policy

    return plasma_policy


def remove_runtime():
    if not RUNTIME.exists() or not SYSTEMD.is_dir():
        return
    policy = runtime_policy()
    from gi.repository import Gio, GLib

    try:
        policy.PlasmaPolicy(Gio.bus_get_sync(Gio.BusType.SYSTEM, None)).remove()
    except (RuntimeError, GLib.Error) as error:
        raise ValueError('Plasma system-bus policy could not be removed') from error


def remove(manager, files):
    suspension = admission_suspension(manager) if manager == 'plasmalogin' else None
    if suspension is not None:
        verify_admission_suspension(suspension)
        if os.path.lexists(receipt_for(Path(STATION_SHELL))):
            station_shell(enabled=False)
    owned_marker = final_env(manager)
    if any(path == owned_marker for path, _ in files):
        erase(owned_marker)  # Retain ownership until the rest of cleanup succeeds.
    if any(path.parent == PAM for path, _ in files):
        if SYSTEMD.is_dir():
            run(['/usr/bin/systemctl', 'stop', LOCKER_SOCKET, LOCKER_WORKERS])
        run(['/usr/bin/systemctl', 'disable', LOCKER_SOCKET])
    remove_runtime()
    for path, original in files:
        owned(path, original=original)
    if suspension is not None:
        resume_admission(suspension)
